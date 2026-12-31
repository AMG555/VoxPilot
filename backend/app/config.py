from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for VoxPilot backend."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    host: str = Field(default="0.0.0.0", validation_alias="VOXPILOT_HOST")
    port: int = Field(default=8000, validation_alias="VOXPILOT_PORT")
    data_dir: Path = Field(default=Path("./data"), validation_alias="VOXPILOT_DATA_DIR")
    access_token: str = Field(default="", validation_alias="VOXPILOT_ACCESS_TOKEN")
    cors_origins: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173",
        validation_alias="VOXPILOT_CORS_ORIGINS",
    )

    # LLM Brain (text-only; speech stays $0/min local)
    llm_provider: Literal["chat_completions", "anthropic"] = Field(
        default="chat_completions", validation_alias="LLM_PROVIDER"
    )
    llm_base_url: str = Field(
        default="http://localhost:11434/v1", validation_alias="LLM_BASE_URL"
    )
    llm_api_key: str = Field(default="ollama", validation_alias="LLM_API_KEY")
    llm_model: str = Field(default="qwen3:8b", validation_alias="LLM_MODEL")
    llm_temperature: float = Field(default=0.7, validation_alias="LLM_TEMPERATURE")
    llm_max_tokens: int = Field(default=1024, validation_alias="LLM_MAX_TOKENS")
    llm_input_cost_per_1m: float = Field(
        default=0.0, validation_alias="LLM_INPUT_COST_PER_1M"
    )
    llm_output_cost_per_1m: float = Field(
        default=0.0, validation_alias="LLM_OUTPUT_COST_PER_1M"
    )

    # Web Search
    searxng_url: str = Field(default="", validation_alias="SEARXNG_URL")
    brave_search_api_key: str = Field(default="", validation_alias="BRAVE_SEARCH_API_KEY")
    tavily_api_key: str = Field(default="", validation_alias="TAVILY_API_KEY")
    web_search_enabled: bool = Field(default=True, validation_alias="WEB_SEARCH_ENABLED")

    # Speech Engines
    stt_engine: str = Field(default="auto", validation_alias="STT_ENGINE")
    stt_model: str = Field(default="small", validation_alias="STT_MODEL")
    stt_device: str = Field(default="auto", validation_alias="STT_DEVICE")
    tts_engine: str = Field(default="auto", validation_alias="TTS_ENGINE")
    default_voice_id: str = Field(
        default="kokoro-af_heart", validation_alias="DEFAULT_VOICE_ID"
    )
    vad_threshold: float = Field(default=0.55, validation_alias="VAD_THRESHOLD")
    vad_barge_threshold: float = Field(
        default=0.75, validation_alias="VAD_BARGE_THRESHOLD"
    )
    vad_silence_ms: int = Field(default=320, validation_alias="VAD_SILENCE_MS")

    # V2 runtime seeds (SQLite app_settings wins after first start)
    secret_key: str = Field(default="", validation_alias="VOXPILOT_SECRET_KEY")
    language_directive: str = Field(default="auto", validation_alias="VOXPILOT_LANGUAGE_DIRECTIVE")
    voice_fallback_mode: Literal["language_fallback", "strict"] = Field(
        default="language_fallback", validation_alias="VOICE_FALLBACK_MODE"
    )
    edge_tts_enabled: bool = Field(default=False, validation_alias="EDGE_TTS_ENABLED")
    # 0 keeps each voice bundle's num_step; 4-64 overrides it for every OmniVoice voice.
    omnivoice_num_step: int = Field(default=0, validation_alias="OMNIVOICE_NUM_STEP")

    @property
    def models_dir(self) -> Path:
        return self.data_dir / "models"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "voxpilot.db"

    @property
    def voices_dir(self) -> Path:
        return self.data_dir / "voices"

    @property
    def cors_origin_list(self) -> list[str]:
        origins = [item.strip() for item in self.cors_origins.split(",") if item.strip()]
        return origins or ["*"]
