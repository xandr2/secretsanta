"""Application configuration management.

This module handles loading configuration from environment variables
for Google OAuth, database, and other application settings.
"""

import secrets
import sys
from typing import Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables.

    Attributes:
        database_url: Database connection URL
        google_client_id: Google OAuth client ID
        google_client_secret: Google OAuth client secret
        secret_key: Secret key for session encryption
        telegram_bot_token: Telegram bot token (optional)
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        # Unrelated variables in .env must not stop the app from starting.
        extra="ignore",
    )

    database_url: str = "sqlite+aiosqlite:///./data/santa.db"
    google_client_id: Optional[str] = None
    google_client_secret: Optional[str] = None
    google_redirect_uri: Optional[str] = None  # Optional: override auto-detected redirect URI
    # Random fallback; set SECRET_KEY so sessions survive restarts.
    secret_key: str = Field(default_factory=lambda: secrets.token_hex(32))
    telegram_bot_token: Optional[str] = None
    telegram_bot_username: Optional[str] = None
    # Cookie settings for session middleware
    cookie_secure: bool = False  # Set to True for HTTPS in production
    cookie_same_site: str = "lax"  # Options: "lax", "strict", "none"
    cookie_domain: Optional[str] = None  # Optional: set cookie domain (e.g., ".xandr2.com")
    log_level: str = "info"  # Log level for uvicorn: "critical", "error", "warning", "info", "debug", "trace"

    @field_validator("secret_key")
    @classmethod
    def require_nonblank_secret(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("SECRET_KEY must not be blank")
        return value


# Global settings instance
settings = Settings()

if "secret_key" not in settings.model_fields_set:
    print(
        "Warning: SECRET_KEY is not set. Using a random key, so all users are "
        "logged out whenever the app restarts.",
        file=sys.stderr,
    )
