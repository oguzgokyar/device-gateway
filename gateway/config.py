"""Ortam değişkeni tabanlı ayarlar (önek: DG_)."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DG_", env_file=".env", extra="ignore")

    env: str = "dev"
    public_url: str = "http://127.0.0.1:8600"
    data_dir: str = "./data"
    admin_auth_enabled: bool = False
    admin_password_hash: str = ""
    session_secret: str = ""
    ping_interval_s: float = 20.0
    liveness_timeout_s: float = 45.0
    hello_timeout_s: float = 10.0
    command_timeout_s: float = 20.0
    allow_live_orders: bool = False
    app_commit: str = "dev"
    github_repo: str = "oguzgokyar/device-gateway"
    github_token: str = ""


def get_settings() -> Settings:
    return Settings()


def resolve_app_commit(cfg: Settings) -> str:
    """Önce self-update `version.json`, yoksa Coolify `SOURCE_COMMIT` veya `DG_APP_COMMIT` (7 karakter)."""
    import os
    from gateway.updater import read_version_commit

    from_bundle = read_version_commit()
    if from_bundle:
        return from_bundle
    raw = (os.environ.get("SOURCE_COMMIT") or cfg.app_commit or "dev").strip()
    if raw in ("", "unknown"):
        return "dev"
    return raw[:7]


def resolve_public_url(db: object, cfg: Settings) -> str:
    """Kanonik genel URL: önce DB ayarından (`public_url`), yoksa ortam değişkeninden okur."""
    saved = db.get_setting("public_url", "").strip() if hasattr(db, "get_setting") else ""
    return (saved or cfg.public_url).rstrip("/")
