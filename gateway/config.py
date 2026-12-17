"""Ortam değişkeni tabanlı ayarlar (önek: DG_)."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DG_", env_file=".env", extra="ignore")

    env: str = "dev"
    public_url: str = "http://127.0.0.1:8600"
    data_dir: str = "./data"
    admin_password_hash: str = ""
    session_secret: str = ""
    ping_interval_s: float = 20.0
    liveness_timeout_s: float = 45.0
    hello_timeout_s: float = 10.0
    command_timeout_s: float = 20.0
    allow_live_orders: bool = False


def get_settings() -> Settings:
    return Settings()
