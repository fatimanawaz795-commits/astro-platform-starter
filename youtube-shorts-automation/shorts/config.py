from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def load_dotenv(path: Path | None = None) -> None:
    """Load simple KEY=VALUE entries without replacing the process environment."""
    env_file = path or PROJECT_ROOT / ".env"
    if not env_file.is_file():
        return
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if value[:1] in {"'", '"'} and value[-1:] == value[:1]:
            value = value[1:-1]
        if key:
            os.environ.setdefault(key, value)


@dataclass(frozen=True)
class Settings:
    niche: str
    region: str
    language: str
    api_key: str
    ollama_url: str
    ollama_model: str
    comfyui_url: str
    comfyui_checkpoint: str
    token_file: Path
    client_secrets_file: Path
    publish_times: tuple[str, ...]
    publish_lead_minutes: int
    upload_caption_track: bool


def get_settings(*, require_research: bool = True) -> Settings:
    load_dotenv()
    niche = os.getenv("CHANNEL_NICHE", "").strip()
    api_key = os.getenv("YOUTUBE_API_KEY", "").strip()
    if not niche:
        raise ValueError("CHANNEL_NICHE is required. Set it in .env or the environment.")
    if require_research and not api_key:
        raise ValueError("YOUTUBE_API_KEY is required for free YouTube trend research.")

    times = tuple(
        item.strip()
        for item in os.getenv("PUBLISH_TIMES_UTC", "13:00,17:00,21:00").split(",")
        if item.strip()
    )
    if len(times) < 3:
        raise ValueError("PUBLISH_TIMES_UTC must contain at least three comma-separated UTC times.")
    for item in times:
        try:
            hour, minute = (int(part) for part in item.split(":"))
        except ValueError as exc:
            raise ValueError(f"Invalid publication time {item!r}; use HH:MM in UTC.") from exc
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError(f"Invalid publication time {item!r}; use a valid UTC time.")

    try:
        lead_minutes = int(os.getenv("PUBLISH_LEAD_MINUTES", "30"))
    except ValueError as exc:
        raise ValueError("PUBLISH_LEAD_MINUTES must be a positive integer.") from exc
    if lead_minutes < 15:
        raise ValueError("PUBLISH_LEAD_MINUTES must be at least 15 for YouTube scheduled publishing.")

    return Settings(
        niche=niche,
        region=os.getenv("YOUTUBE_REGION", "US").upper(),
        language=os.getenv("YOUTUBE_LANGUAGE", "en").lower(),
        api_key=api_key,
        ollama_url=os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/"),
        ollama_model=os.getenv("OLLAMA_MODEL", "llama3.2:3b"),
        comfyui_url=os.getenv("COMFYUI_BASE_URL", "http://127.0.0.1:8188").rstrip("/"),
        comfyui_checkpoint=os.getenv("COMFYUI_CHECKPOINT", "sd_xl_base_1.0.safetensors"),
        token_file=Path(os.getenv("YOUTUBE_TOKEN_FILE", PROJECT_ROOT / "token.json")),
        client_secrets_file=Path(
            os.getenv("YOUTUBE_CLIENT_SECRETS_FILE", PROJECT_ROOT / "client_secret.json")
        ),
        publish_times=times,
        publish_lead_minutes=lead_minutes,
        upload_caption_track=os.getenv("UPLOAD_CAPTION_TRACK", "false").lower() == "true",
    )
