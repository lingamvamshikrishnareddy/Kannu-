"""Settings, read from the environment (prefix PEHRIO_) or a .env file."""

from functools import lru_cache
from pathlib import Path

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PEHRIO_", env_file=".env", extra="ignore")

    environment: str = "development"  # development | production
    public_url: str = "http://localhost:5173"
    database_url: str = "sqlite:///./data/pehrio.db"
    data_dir: Path = Path("./data")
    # 32 url-safe base64 bytes. Generate: python -m app.cli generate-key
    secret_key: str = ""

    session_days: int = 14
    allow_signup: bool = True
    trust_proxy: bool = False  # read the client IP from X-Forwarded-For

    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = "Pehrio <no-reply@localhost>"
    smtp_tls: bool = True

    agent_source_dir: Path | None = None
    static_dir: Path | None = None  # built web app, served by the API when set

    @field_validator("public_url")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.rstrip("/")

    @model_validator(mode="after")
    def _check(self):
        if self.environment == "production":
            if not self.secret_key:
                raise ValueError("PEHRIO_SECRET_KEY is required in production")
            if not self.public_url.startswith("https://") and "localhost" not in self.public_url:
                raise ValueError("PEHRIO_PUBLIC_URL must use https in production")
        return self

    @property
    def cookie_secure(self) -> bool:
        return self.public_url.startswith("https://")

    @property
    def media_dir(self) -> Path:
        return self.data_dir / "media"


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    s.media_dir.mkdir(parents=True, exist_ok=True)
    return s
