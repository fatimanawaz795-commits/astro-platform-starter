from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def load_performance(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or not isinstance(value.get("videos"), list):
        raise ValueError(f"Performance feedback file has an invalid shape: {path}")
    result = []
    for item in value["videos"][:5]:
        if not isinstance(item, dict):
            raise ValueError(f"Performance feedback contains a non-object item: {path}")
        title = item.get("title")
        if not isinstance(title, str):
            raise ValueError(f"Performance feedback item is missing a title: {path}")
        result.append(
            {
                "title": title[:120],
                "views": _number(item.get("views")),
                "average_view_percentage": _number(item.get("average_view_percentage")),
                "watch_minutes": _number(item.get("watch_minutes")),
                "likes": _number(item.get("likes")),
                "comments": _number(item.get("comments")),
            }
        )
    return result


def create_performance_feedback(
    rows: list[dict[str, Any]], titles_by_video_id: dict[str, str]
) -> dict[str, Any]:
    videos = []
    for row in rows:
        video_id = str(row.get("video", ""))
        title = titles_by_video_id.get(video_id)
        if not title:
            continue
        videos.append(
            {
                "title": title[:120],
                "views": _number(row.get("views")),
                "average_view_percentage": _number(row.get("averageViewPercentage")),
                "watch_minutes": _number(row.get("estimatedMinutesWatched")),
                "likes": _number(row.get("likes")),
                "comments": _number(row.get("comments")),
            }
        )
    videos.sort(
        key=lambda item: (
            item["average_view_percentage"],
            item["views"],
        ),
        reverse=True,
    )
    return {"videos": videos[:5]}


def save_performance(path: Path, feedback: dict[str, Any]) -> None:
    if not feedback.get("videos"):
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(feedback, indent=2, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def _number(value: Any) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return value
