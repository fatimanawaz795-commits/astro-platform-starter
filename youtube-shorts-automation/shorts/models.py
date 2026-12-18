from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class Trend:
    title: str
    channel: str
    views: int
    url: str


@dataclass(frozen=True)
class VideoIdea:
    title: str
    hook: str
    script: str
    description: str
    tags: tuple[str, ...]
    hashtags: tuple[str, ...]
    disclosure: str
    scene_prompts: tuple[str, ...]

    @classmethod
    def from_json(cls, value: Any) -> "VideoIdea":
        if not isinstance(value, dict):
            raise ValueError("Ollama response must be a JSON object.")
        required = ("title", "hook", "script", "description", "tags", "hashtags", "scene_prompts")
        missing = [key for key in required if key not in value]
        if missing:
            raise ValueError(f"Ollama response is missing fields: {', '.join(missing)}")
        strings = {key: value[key].strip() for key in required[:4] if isinstance(value[key], str)}
        if len(strings) != 4 or any(not item for item in strings.values()):
            raise ValueError("title, hook, script, and description must be non-empty strings.")
        if len(strings["title"]) > 100:
            raise ValueError("Generated title exceeds YouTube's 100-character limit.")
        if len(strings["script"].split()) < 70:
            raise ValueError("Generated story is too short; regenerate with a 70-word minimum.")
        if len(strings["script"].split()) > 120:
            raise ValueError("Generated story is too long; regenerate under 120 words.")
        tags = _string_list(value["tags"], "tags")
        hashtags = _string_list(value["hashtags"], "hashtags")
        scene_prompts = _string_list(value["scene_prompts"], "scene_prompts")
        if len(scene_prompts) != 5 or len({prompt.casefold() for prompt in scene_prompts}) != 5:
            raise ValueError("scene_prompts must contain exactly five distinct scene descriptions.")
        if len(tags) > 15 or len(hashtags) > 5:
            raise ValueError("Generated metadata exceeds the configured tag/hashtag limits.")
        if sum(len(tag) for tag in tags) > 500:
            raise ValueError("Generated tags exceed YouTube's 500-character combined limit.")
        if any(len(tag) > 100 for tag in tags):
            raise ValueError("A generated tag exceeds YouTube's per-tag character limit.")
        if len(strings["description"]) > 1000:
            raise ValueError("Generated description exceeds the configured 1000-character limit.")
        normalized_hashtags = tuple(
            "#" + re.sub(r"[^A-Za-z0-9_]", "", tag.lstrip("#")) for tag in hashtags
        )
        return cls(
            **strings,
            tags=tags,
            hashtags=tuple(tag for tag in normalized_hashtags if tag != "#"),
            disclosure=str(value.get("disclosure", "")).strip()
            or "This fictional story and its visuals were generated with AI.",
            scene_prompts=scene_prompts,
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _string_list(value: Any, field: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"{field} must be a list of strings.")
    return tuple(item.strip() for item in value if item.strip())


def automation_marker(run_id: str, slot: int) -> str:
    safe_run_id = re.sub(r"[^A-Za-z0-9_-]", "", run_id)
    if not safe_run_id or slot < 1:
        raise ValueError("run_id must be non-empty and slot must be positive.")
    return "ysa-" + hashlib.sha256(f"{safe_run_id}:{slot}".encode()).hexdigest()[:20]


def parse_model_json(text: str) -> dict[str, Any]:
    import json

    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end < start:
        raise ValueError("Ollama did not return a JSON object.")
    parsed = json.loads(cleaned[start : end + 1])
    if not isinstance(parsed, dict):
        raise ValueError("Ollama response must be a JSON object.")
    return parsed
