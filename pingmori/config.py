from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PINGMORI_", env_file=".env", extra="ignore")
    database_url: str = "sqlite:///./pingmori.db"
    admin_token: str = Field(default="local-dev-only-token", min_length=16)
    worker_interval: int = Field(default=5, ge=1, le=60)
    worker_stale_seconds: int = Field(default=30, ge=1)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_to: str = ""
    smtp_starttls: bool = True


@lru_cache
def settings() -> Settings:
    return Settings()
