from functools import lru_cache
from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./dev.db"
    redis_url: str = "redis://localhost:6379/0"
    jwt_secret: str
    access_token_minutes: int = 15
    refresh_session_days: int = 30
    cookie_secure: bool = True
    login_rate_limit_per_minute: int = 5
    scan_base_url: str = "https://scan.example.invalid"
    worker_token: str = ""
    cors_origins: Annotated[list[str], NoDecode] = []
    dev_scan_helpers: bool = False

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
