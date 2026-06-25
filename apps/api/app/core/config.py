"""
Core application configuration.

All timeouts, limits, and feature flags are defined here
so every Role can reference them without hardcoding values.
"""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application-wide settings loaded from environment / .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ------------------------------------------------------------------
    # Page Evidence (Role B) – fetch & safety
    # ------------------------------------------------------------------
    FETCH_TIMEOUT_SECONDS: int = 10
    """Maximum time (seconds) to wait for a page to respond."""

    MAX_REDIRECTS: int = 5
    """Maximum number of HTTP redirects to follow."""

    MAX_RESPONSE_SIZE_BYTES: int = 5 * 1024 * 1024  # 5 MB
    """Largest acceptable response body before truncation / rejection."""

    # ------------------------------------------------------------------
    # Page Evidence (Role B) – allowed schemes & blocked hosts
    # ------------------------------------------------------------------
    ALLOWED_SCHEMES: list[str] = ["http", "https"]
    """Only these URL schemes are allowed."""

    BLOCKED_HOSTS: list[str] = [
        "localhost",
        "127.0.0.1",
        "0.0.0.0",
        "::1",
        "169.254.169.254",  # AWS / cloud metadata endpoint
        "metadata.google.internal",  # GCP metadata endpoint
    ]
    """Hostnames / IPs that are always blocked (SSRF protection)."""

    BLOCKED_NETWORKS: list[str] = [
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "169.254.0.0/16",
        "fc00::/7",  # IPv6 unique local
        "fe80::/10",  # IPv6 link-local
    ]
    """IP networks that are always blocked (SSRF protection)."""

    # ------------------------------------------------------------------
    # Page Evidence (Role B) – user-agent
    # ------------------------------------------------------------------
    USER_AGENT: str = (
        "GEO-Copilot/1.0 (+https://github.com/ai-geo-copilot/geo-copilot; "
        "research crawler)"
    )

    # ------------------------------------------------------------------
    # Page Evidence (Role B) – robots.txt
    # ------------------------------------------------------------------
    ROBOTS_CRAWLER_NAMES: list[str] = [
        "GPTBot",
        "CCBot",       # Claude / Anthropic
        "Googlebot",
        "Bingbot",
        "BardBot",
    ]

    # ------------------------------------------------------------------
    # LLM (Role D) – DeepSeek
    # ------------------------------------------------------------------
    DEEPSEEK_API_KEY: str = ""
    DEEPSEEK_BASE_URL: str = "https://api.deepseek.com/v1"
    DEEPSEEK_MODEL: str = "deepseek-chat"

    # ------------------------------------------------------------------
    # Database
    # ------------------------------------------------------------------
    DATABASE_URL: str = (
        "postgresql+asyncpg://postgres:postgres@localhost:5432/geo_copilot"
    )
    DATABASE_URL_SYNC: str = (
        "postgresql+psycopg://postgres:postgres@localhost:5432/geo_copilot"
    )

    # ------------------------------------------------------------------
    # API
    # ------------------------------------------------------------------
    API_PREFIX: str = "/api"
    PROJECT_NAME: str = "GEO Copilot"


# Singleton
settings = Settings()
