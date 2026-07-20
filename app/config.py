from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_prefix="TRIVIA_", extra="ignore"
    )

    app_secret: str = Field(min_length=32)
    redis_url: str = "redis://localhost:6379/0"
    state_backend: str = "redis"
    allowed_origins: str = "http://localhost:8000"
    cookie_secure: bool = False
    round_seconds: int = Field(default=12, ge=5, le=60)
    deadline_grace_ms: int = Field(default=650, ge=0, le=2_000)
    frame_count: int = Field(default=8, ge=3, le=16)
    frame_interval_ms: int = Field(default=333, ge=80, le=500)
    round_ttl_seconds: int = Field(default=45, ge=20, le=300)
    font_path: str | None = None
    glyph_gap_probability: float = Field(default=0.14, ge=0.0, le=0.30)
    decoy_stroke_probability: float = Field(default=0.32, ge=0.0, le=0.65)
    occlusion_probability: float = Field(default=0.10, ge=0.0, le=0.25)
    temporal_split_probability: float = Field(default=0.52, ge=0.0, le=0.75)
    glyph_synthesis_strength: float = Field(default=0.14, ge=0.0, le=0.22)

    @field_validator("state_backend")
    @classmethod
    def validate_backend(cls, value: str) -> str:
        if value not in {"redis", "memory"}:
            raise ValueError("must be 'redis' or 'memory'")
        return value

    @property
    def origin_set(self) -> set[str]:
        return {
            item.strip().rstrip("/")
            for item in self.allowed_origins.split(",")
            if item.strip()
        }


@lru_cache
def get_settings() -> Settings:
    return Settings()
