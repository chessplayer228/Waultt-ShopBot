"""Configuration loader with zero external dependencies."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def load_dotenv(env_path: str | Path = ".env") -> None:
    """Load key=value pairs from a .env file into os.environ if not already set."""
    path = Path(env_path)
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass(frozen=True)
class Config:
    """Application runtime configuration."""

    bot_token: str
    admin_id: int
    kaspi_details: str
    db_path: str

    @classmethod
    def from_env(cls, env_path: str | Path = ".env") -> "Config":
        """Build Config from environment variables (with optional .env loading)."""
        load_dotenv(env_path)
        token = os.environ.get("BOT_TOKEN", "").strip()
        if not token or token == "YOUR_BOT_TOKEN_HERE":
            raise ValueError("BOT_TOKEN is not configured in .env or environment.")

        raw_admin = os.environ.get("ADMIN_ID", "0").strip()
        try:
            admin_id = int(raw_admin)
        except ValueError as exc:
            raise ValueError(f"Invalid ADMIN_ID value: {raw_admin!r}") from exc

        kaspi_details = os.environ.get(
            "KASPI_DETAILS",
            "Реквизиты Kaspi.kz не заданы (укажите KASPI_DETAILS в .env)",
        ).strip()
        db_path = os.environ.get("DB_PATH", "shop.db").strip() or "shop.db"
        return cls(
            bot_token=token,
            admin_id=admin_id,
            kaspi_details=kaspi_details,
            db_path=db_path,
        )
