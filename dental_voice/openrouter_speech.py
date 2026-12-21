"""OpenRouter speech adapters using documented JSON STT and raw PCM TTS APIs.

STT is utterance-based, not a realtime WebSocket. AgentSession wraps this STT
with its VAD stream adapter. TTS receives complete sentences and emits audio
incrementally; it does not claim token-by-token input streaming.
"""

import base64
import io
import wave

import httpx
from livekit import rtc
from livekit.agents import (
    APIConnectionError,
    APIConnectOptions,
    APIStatusError,
    APITimeoutError,
    stt,
    tts,
)
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS, NOT_GIVEN, NotGivenOr
from livekit.agents.utils import AudioBuffer

BASE_URL = "https://openrouter.ai/api/v1"


def _status_error(response: httpx.Response) -> APIStatusError:
    # Never include upstream bodies, which can echo input or credentials.
    return APIStatusError(
        "OpenRouter speech request failed",
        status_code=response.status_code,
        request_id=response.headers.get("x-generation-id"),
    )


def encode_wav(buffer: AudioBuffer) -> tuple[str, float]:
    frame = rtc.combine_audio_frames(buffer)
    duration = frame.samples_per_channel / frame.sample_rate
    if duration > 60:
        raise ValueError("Speech utterance exceeds 60 seconds")
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(frame.num_channels)
        wav.setsampwidth(2)
        wav.setframerate(frame.sample_rate)
        wav.writeframes(bytes(frame.data))
    return base64.b64encode(output.getvalue()).decode("ascii"), duration


class OpenRouterSTT(stt.STT):
    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        language: str = "en",
        client: httpx.AsyncClient | None = None,
    ):
        super().__init__(capabilities=stt.STTCapabilities(streaming=False, interim_results=False))
        self._model = model
        self._language = language
        self._client = client or httpx.AsyncClient(
            base_url=BASE_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=httpx.Timeout(30, connect=10),
            follow_redirects=False,
        )
        self._owns_client = client is None

    @property
    def model(self) -> str:
        return self._model

    @property
    def provider(self) -> str:
        return "openrouter"

    async def _recognize_impl(
        self,
        buffer: AudioBuffer,
        *,
        language: NotGivenOr[str] = NOT_GIVEN,
        conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS,
    ):
        encoded, duration = encode_wav(buffer)
        if duration == 0:
            return stt.SpeechEvent(type=stt.SpeechEventType.FINAL_TRANSCRIPT, alternatives=[])
        selected_language = language if isinstance(language, str) else self._language
        payload = {"model": self.model, "input_audio": {"data": encoded, "format": "wav"}}
        if selected_language and selected_language != "auto":
            payload["language"] = selected_language
        try:
            response = await self._client.post(
                f"{BASE_URL}/audio/transcriptions",
                json=payload,
                timeout=httpx.Timeout(conn_options.timeout, connect=min(10, conn_options.timeout)),
            )
            if not response.is_success:
                raise _status_error(response)
            if len(response.content) > 1024 * 1024:
                raise APIConnectionError("Oversized transcription response")
            try:
                result = response.json()
            except ValueError:
                raise APIConnectionError("Invalid transcription response") from None
            if not isinstance(result, dict) or not isinstance(result.get("text"), str):
                raise APIConnectionError("Invalid transcription response")
            text = result["text"].strip()
            return stt.SpeechEvent(
                type=stt.SpeechEventType.FINAL_TRANSCRIPT,
                request_id=response.headers.get("x-generation-id", ""),
                alternatives=[
                    stt.SpeechData(
                        language=selected_language if selected_language != "auto" else "",
                        text=text,
                        end_time=duration,
                    )
                ]
                if text
                else [],
            )
        except httpx.TimeoutException:
            raise APITimeoutError("OpenRouter transcription timed out") from None
        except httpx.RequestError:
            raise APIConnectionError("OpenRouter transcription connection failed") from None

    async def aclose(self):
        if self._owns_client:
            await self._client.aclose()


class OpenRouterTTS(tts.TTS):
    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        voice: str,
        sample_rate: int = 24000,
        instructions: str = "",
        client: httpx.AsyncClient | None = None,
    ):
        super().__init__(
            capabilities=tts.TTSCapabilities(streaming=False),
            sample_rate=sample_rate,
            num_channels=1,
        )
        self._model = model
        self.voice = voice
        self.instructions = instructions
        self._client = client or httpx.AsyncClient(
            base_url=BASE_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=httpx.Timeout(30, connect=10),
            follow_redirects=False,
        )
        self._owns_client = client is None

    @property
    def model(self) -> str:
        return self._model

    @property
    def provider(self) -> str:
        return "openrouter"

    def synthesize(self, text: str, *, conn_options=DEFAULT_API_CONNECT_OPTIONS):
        return OpenRouterSpeechStream(tts=self, input_text=text, conn_options=conn_options)

    async def aclose(self):
        if self._owns_client:
            await self._client.aclose()


class OpenRouterSpeechStream(tts.ChunkedStream):
    async def _run(self, output_emitter: tts.AudioEmitter):
        provider = self._tts
        payload = {
            "model": provider.model,
            "voice": provider.voice,
            "input": self.input_text,
            "response_format": "pcm",
        }
        if provider.instructions:
            payload["instructions"] = provider.instructions
        try:
            async with provider._client.stream(
                "POST",
                f"{BASE_URL}/audio/speech",
                json=payload,
                timeout=httpx.Timeout(
                    max(30, self._conn_options.timeout), connect=min(10, self._conn_options.timeout)
                ),
            ) as response:
                if not response.is_success:
                    raise _status_error(response)
                media_type = response.headers.get("content-type", "").split(";")[0].lower()
                if media_type not in {"audio/pcm", "audio/raw"}:
                    raise APIConnectionError("Expected raw PCM audio from OpenRouter")
                output_emitter.initialize(
                    request_id=response.headers.get("x-generation-id", "openrouter"),
                    sample_rate=provider.sample_rate,
                    num_channels=1,
                    mime_type="audio/pcm",
                )
                received = 0
                async for chunk in response.aiter_bytes():
                    received += len(chunk)
                    if received > provider.sample_rate * 2 * 120:
                        raise APIConnectionError("Speech response exceeds 120 seconds")
                    output_emitter.push(chunk)
                if received == 0 or received % 2:
                    raise APIConnectionError("Empty or incomplete PCM response")
            # ChunkedStream ends the emitter and flushes its final audio frame.
        except httpx.TimeoutException:
            raise APITimeoutError("OpenRouter speech timed out") from None
        except httpx.RequestError:
            raise APIConnectionError("OpenRouter speech connection failed") from None
