"""Factory for LiveKit-compatible models; no provider keys reach the browser."""

from livekit.plugins import cartesia, deepgram, google, openai, silero

from dental_voice.openrouter_speech import OpenRouterSTT, OpenRouterTTS
from dental_voice.settings import Settings
from dental_voice.vertex_auth import vertex_credentials


def create_realtime_llm(settings: Settings):
    """Native speech input/output; no separate STT, TTS or local VAD."""
    if settings.google_genai_use_vertexai:
        return google.realtime.RealtimeModel(
            model=settings.realtime_model,
            vertexai=True,
            project=settings.google_cloud_project,
            location=settings.google_cloud_location,
            credentials=vertex_credentials(settings),
            voice=settings.realtime_voice,
        )
    return google.realtime.RealtimeModel(
        model=settings.realtime_model,
        api_key=settings.google_api_key.get_secret_value(),
        voice=settings.realtime_voice,
        vertexai=False,
    )


def create_llm(settings: Settings):
    if settings.llm_provider == "openrouter":
        return openai.LLM.with_openrouter(
            model=settings.llm_model,
            api_key=settings.openrouter_api_key.get_secret_value(),
        )
    return openai.LLM(
        model=settings.llm_model,
        base_url=settings.local_llm_base_url,
        api_key=settings.local_llm_api_key.get_secret_value() or "local",
    )


def create_speech(settings: Settings):
    if settings.stt_provider == "openrouter":
        recognition = OpenRouterSTT(
            api_key=settings.openrouter_api_key.get_secret_value(),
            model=settings.openrouter_stt_model,
            language=settings.stt_language,
        )
    else:
        recognition = deepgram.STT(
            model=settings.stt_model,
            language=settings.stt_language,
            api_key=settings.deepgram_api_key.get_secret_value(),
        )
    if settings.tts_provider == "openrouter":
        synthesis = OpenRouterTTS(
            api_key=settings.openrouter_api_key.get_secret_value(),
            model=settings.openrouter_tts_model,
            voice=settings.openrouter_tts_voice,
            sample_rate=settings.openrouter_tts_sample_rate,
            instructions=settings.openrouter_tts_instructions,
        )
    else:
        synthesis = cartesia.TTS(
            model=settings.tts_model,
            voice=settings.cartesia_voice_id,
            language=settings.tts_language,
            api_key=settings.cartesia_api_key.get_secret_value(),
        )
    return {"stt": recognition, "tts": synthesis, "vad": silero.VAD.load()}
