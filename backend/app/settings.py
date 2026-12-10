"""Environment settings. Secrets come only from the environment (Render, .env locally)."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: Literal["development", "test", "production"] = "development"
    database_url: str = "postgresql+psycopg://estara:estara@localhost:5432/estara"
    session_secret: SecretStr = SecretStr("dev-only-secret-change-me-0123456789abcdef")
    token_hours: int = 12
    # Comma-separated browser origins allowed to call the API (the static site's address).
    cors_origins: str = "http://localhost:3000"
    public_base_url: str = ""  # the API's public https address (Vapi calls it)

    # Demo
    demo_mode: bool = True
    company_name: str = "Estara Realty"
    agent_name: str = "Priya"
    seed_admin_email: str = "owner@estara-demo.com"
    seed_admin_password: SecretStr | None = None
    demo_password: SecretStr = SecretStr("EstaraDemo2026!")
    internal_secret: SecretStr | None = None  # pg_cron / scheduler endpoints
    dataset_dir: str = ""  # defaults to <repo>/dataset/ESTARA_DEMO_DATA

    # Vapi
    vapi_api_key: SecretStr | None = None  # private key, server only
    vapi_public_key: str = ""  # public key, given to the browser
    vapi_assistant_id: str = ""
    vapi_webhook_secret: SecretStr | None = None
    vapi_credential_id: str = ""  # Bearer credential in Vapi holding vapi_webhook_secret
    vapi_base_url: str = "https://api.vapi.ai"
    human_transfer_number: str = ""  # E.164; empty = no live transfer (callback instead)
    live_voice_enabled: bool = True
    max_call_seconds: int = Field(default=300, ge=60, le=3600)
    voice_calls_per_day: int = 40
    voice_calls_per_ip_hour: int = 4

    # Encrypts secrets saved from the dashboard (the Vapi key). 32+ characters; if unset, a key
    # is derived from SESSION_SECRET (changing that secret then requires re-entering the key).
    secrets_encryption_key: SecretStr | None = None
    # Call recording stays off unless the business has consent and a legal basis for it.
    recording_enabled: bool = False
    # Delete stored call transcripts after this many days (0 = keep).
    transcript_retention_days: int = Field(default=0, ge=0)
    # Optional: POSTed a JSON notice for visit requests, handoffs and unanswered questions.
    notify_webhook_url: str = ""
    # Default distance for "near a hospital/school" when the buyer gives none.
    proximity_default_km: float = Field(default=5.0, gt=0, le=50)
    # Tool calls accepted per call per minute (protects the database from a looping model).
    vapi_tool_calls_per_minute: int = Field(default=60, ge=5, le=1000)

    upload_max_mb: int = 10

    @field_validator("database_url")
    @classmethod
    def _driver(cls, v: str) -> str:
        v = v.strip().strip("'\"")
        if v.startswith("psql "):
            v = v[5:].strip().strip("'\"")
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v[len(prefix) :]
        return v

    @field_validator("public_base_url")
    @classmethod
    def _public_url(cls, v: str) -> str:
        # On Render the service's own https address is provided as RENDER_EXTERNAL_URL.
        return (v or os.environ.get("RENDER_EXTERNAL_URL", "")).strip().rstrip("/")

    @field_validator("session_secret")
    @classmethod
    def _secret(cls, v: SecretStr) -> SecretStr:
        if len(v.get_secret_value()) < 32:
            raise ValueError("SESSION_SECRET must be at least 32 characters")
        return v

    @property
    def origins(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]

    @property
    def vapi_ready(self) -> bool:
        return bool(self.vapi_api_key and self.vapi_assistant_id and self.public_base_url)


@lru_cache
def get_settings() -> Settings:
    return Settings()
