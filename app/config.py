"""All configuration comes from environment variables (see .env.example)."""
import os
from zoneinfo import ZoneInfo


def _int(name: str, default: int = 0) -> int:
    raw = os.getenv(name, "").strip()
    return int(raw) if raw else default


DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./data/dtr.db")
MEDIA_DIR = os.getenv("MEDIA_DIR", "./data/media")
MAX_UPLOAD_MB = _int("MAX_UPLOAD_MB", 10)

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN", "")
DISCORD_CLIENT_ID = os.getenv("DISCORD_CLIENT_ID", "")
DISCORD_CLIENT_SECRET = os.getenv("DISCORD_CLIENT_SECRET", "")
GUILD_ID = _int("GUILD_ID")
OWNER_DISCORD_ID = os.getenv("OWNER_DISCORD_ID", "").strip()

PUBLIC_URL = os.getenv("PUBLIC_URL", "http://localhost:8000").rstrip("/")
SESSION_SECRET = os.getenv("SESSION_SECRET", "")
SESSION_HOURS = _int("SESSION_HOURS", 12)

TIMEZONE = ZoneInfo(os.getenv("APP_TIMEZONE", "Europe/Berlin"))

# How long a member can /undo their own entry.
UNDO_MINUTES = _int("UNDO_MINUTES", 10)
