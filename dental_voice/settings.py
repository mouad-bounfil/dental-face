from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from dotenv import load_dotenv
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from dental_voice.presenter_prompt import (
    PRESENTER_GENDERS,
    PresenterChoice,
    PresenterGender,
)

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    livekit_url: str = ""
    livekit_api_key: str = ""
    livekit_api_secret: SecretStr = SecretStr("")
    agent_name: str = "dental-voice-agent"
    presenter_allowed_origins: list[str] = Field(default_factory=list)
    railway_public_domain: str = ""
    voice_mode: Literal["pipeline", "realtime"] = "realtime"
    google_api_key: SecretStr = SecretStr("")
    google_genai_use_vertexai: bool = False
    google_service_account_json_b64: SecretStr = SecretStr("")
    google_cloud_project: str = ""
    google_cloud_location: str = "europe-southwest1"
    realtime_model: str = "gemini-live-2.5-flash-native-audio"
    realtime_voice: str = "Aoede"
    realtime_voice_female: str = ""
    realtime_voice_male: str = ""
    llm_provider: Literal["openrouter", "local"] = "openrouter"
    llm_model: str = ""
    openrouter_api_key: SecretStr = SecretStr("")
    local_llm_base_url: str = "http://127.0.0.1:8001/v1"
    local_llm_api_key: SecretStr = SecretStr("")
    stt_provider: Literal["openrouter", "deepgram"] = "openrouter"
    tts_provider: Literal["openrouter", "cartesia"] = "openrouter"
    openrouter_stt_model: str = "openai/whisper-1"
    openrouter_tts_model: str = "google/gemini-3.8-flash-lite-tts"
    openrouter_tts_voice: str = "Kore"
    openrouter_tts_sample_rate: int = Field(default=24000, ge=8000, le=48000)
    openrouter_tts_instructions: str = "Warm, clear and conversational."
    deepgram_api_key: SecretStr = SecretStr("")
    stt_model: str = "nova-3"
    stt_language: str = "en"
    cartesia_api_key: SecretStr = SecretStr("")
    cartesia_voice_id: str = ""
    tts_model: str = "sonic-3"
    tts_language: str = "en"
    avatar_enabled: bool = False
    anam_api_key: SecretStr = SecretStr("")
    anam_avatar_id: str = ""
    presenter_gender: Literal["female", "male"] = "female"
    token_ttl_seconds: int = Field(default=600, ge=60, le=3600)
    max_session_seconds: int = Field(default=300, ge=60, le=3600)
    max_active_rooms: int = Field(default=1, ge=1, le=100)

    @field_validator("presenter_allowed_origins")
    @classmethod
    def valid_presenter_origins(cls, origins):
        for origin in origins:
            parsed = urlsplit(origin)
            if (
                parsed.scheme != "https" or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.path or parsed.query or parsed.fragment
            ):
                raise ValueError("Presenter origins must be HTTPS origins without paths or trailing slashes")
            _ = parsed.port
        return origins

    @field_validator("railway_public_domain")
    @classmethod
    def valid_railway_domain(cls, domain):
        if domain and any(c not in "abcdefghijklmnopqrstuvwxyz0123456789.-" for c in domain.lower()):
            raise ValueError("RAILWAY_PUBLIC_DOMAIN must be a hostname without scheme or path")
        return domain.lower()

    def gender_for(self, presenter: PresenterChoice | None) -> PresenterGender:
        return PRESENTER_GENDERS[presenter] if presenter is not None else self.presenter_gender

    def realtime_voice_setting(self, presenter: PresenterChoice | None = None) -> str:
        field = f"realtime_voice_{self.gender_for(presenter)}"
        return field if getattr(self, field) else "realtime_voice"

    def avatar_setting(self, presenter: PresenterChoice | None = None) -> str:
        return "anam_avatar_id"

    def missing_runtime_settings(self, presenter: PresenterChoice | None = None) -> list[str]:
        required = [
            "livekit_url",
            "livekit_api_key",
            "livekit_api_secret",
        ]
        if self.voice_mode == "realtime":
            required.extend(["realtime_model", self.realtime_voice_setting(presenter)])
            if self.google_genai_use_vertexai:
                required.extend(
                    [
                        "google_service_account_json_b64",
                        "google_cloud_project",
                        "google_cloud_location",
                    ]
                )
            else:
                required.append("google_api_key")
        else:
            required.append("llm_model")
            if self.stt_provider == "deepgram":
                required.append("deepgram_api_key")
            else:
                required.append("openrouter_stt_model")
            if self.tts_provider == "cartesia":
                required.extend(["cartesia_api_key", "cartesia_voice_id"])
            else:
                required.extend(["openrouter_tts_model", "openrouter_tts_voice"])
            if "openrouter" in (self.llm_provider, self.stt_provider, self.tts_provider):
                required.append("openrouter_api_key")
        if self.avatar_enabled:
            required.extend(["anam_api_key", self.avatar_setting(presenter)])
        return [
            name
            for name in required
            if not (
                getattr(self, name).get_secret_value()
                if isinstance(getattr(self, name), SecretStr)
                else getattr(self, name)
            )
        ]


@lru_cache
def get_settings() -> Settings:
    # This local project deliberately gives its own .env precedence over inherited
    # shell keys. SDKs also read os.environ, so load the same values for them.
    load_dotenv(ENV_FILE, override=True)
    return Settings(_env_file=ENV_FILE)
