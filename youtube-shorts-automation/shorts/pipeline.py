from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .config import Settings
from .feedback import create_performance_feedback, load_performance, save_performance
from .generation import OllamaGenerator
from .media import render_short, safe_filename, write_manifest
from .models import VideoIdea, automation_marker
from .research import find_trends
from .scheduling import next_publish_times
from .visuals import generate_scenes
from .youtube import (
    analytics_rows,
    channel_statistics,
    create_client,
    credentials_from_environment,
    find_existing_marker,
    upload_video,
    verify_video_visibility,
)


def prepare(settings: Settings, count: int, run_id: str, output: Path) -> Path:
    if count < 1 or count > 10:
        raise ValueError("count must be between 1 and 10.")
    if not run_id.strip():
        raise ValueError("run_id must not be empty.")
    output.mkdir(parents=True, exist_ok=True)
    trends = find_trends(settings.api_key, settings.niche, settings.region, settings.language)
    generator = OllamaGenerator(settings)
    entries: list[dict[str, Any]] = []
    performance = load_performance(Path(__file__).resolve().parents[1] / "data" / "performance.json")
    for slot in range(1, count + 1):
        previous_ideas = [VideoIdea.from_json(entry["idea"]) for entry in entries]
        idea = generator.generate(trends, slot, previous_ideas, performance)
        folder = output / f"slot-{slot:02d}-{safe_filename(idea.title)}"
        scene_images = generate_scenes(
            idea.scene_prompts,
            folder / "scenes",
            settings.comfyui_url,
            settings.comfyui_checkpoint,
        )
        media = render_short(idea, folder, scene_images)
        entries.append(
            {
                "slot": slot,
                "marker": automation_marker(run_id, slot),
                "idea": idea.to_dict(),
                "media": {
                    key: str(Path(value).relative_to(output))
                    if key in {"video", "captions", "thumbnail"}
                    else [
                        str(Path(item).relative_to(output))
                        for item in value
                    ]
                    if key == "scene_images"
                    else value
                    for key, value in media.items()
                },
            }
        )
    manifest = output / "manifest.json"
    write_manifest(manifest, entries)
    write_preview_summary(entries)
    return manifest


def write_preview_summary(entries: list[dict[str, Any]]) -> None:
    summary_path = os.getenv("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return
    with Path(summary_path).open("a", encoding="utf-8") as summary:
        summary.write("## Prepared videos — review artifacts before approving publication\n\n")
        summary.write("| Slot | Draft title | Script preview |\n| --- | --- | --- |\n")
        for entry in entries:
            idea = entry["idea"]
            title = _markdown_cell(idea["title"])
            script = _markdown_cell(idea["script"])
            summary.write(f"| {entry['slot']} | {title} | {script} |\n")
        summary.write(
            "\nDownload the `shorts-outbox` artifact to inspect rendered MP4s, subtitles, and thumbnails. "
            "Publishing is a separate job and waits for environment approval.\n"
        )


def _markdown_cell(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("|", "&#124;")
        .replace("\n", " ")
    )


def publish(settings: Settings, manifest_path: Path) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = manifest.get("videos")
    if not isinstance(entries, list) or not entries:
        raise ValueError("Manifest must contain a non-empty 'videos' list.")
    youtube = create_client(settings)
    # Schedules are calculated once for the batch; missed/late slots move forward to future days.
    publish_times = next_publish_times(
        settings.publish_times, len(entries), settings.publish_lead_minutes
    )
    report: dict[str, Any] = {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "uploaded": [],
        "skipped_duplicates": [],
        "failures": [],
        "analytics": [],
        "analytics_warning": "",
    }
    try:
        report["channel_statistics"] = channel_statistics(youtube)
    except Exception as exc:
        report["analytics_warning"] = str(exc)

    for index, entry in enumerate(entries):
        marker = entry.get("marker")
        try:
            if not isinstance(marker, str) or not marker.startswith("ysa-"):
                raise ValueError(f"Manifest slot {index + 1} has an invalid duplicate marker.")
            existing = find_existing_marker(youtube, marker)
            if existing:
                previous_idea = VideoIdea.from_json(entry.get("idea"))
                report["skipped_duplicates"].append(
                    {
                        "marker": marker,
                        "video_id": existing,
                        "title": previous_idea.title,
                    }
                )
                continue
            idea = VideoIdea.from_json(entry.get("idea"))
            media = entry.get("media", {})
            media_paths = {
                key: Path(media[key])
                if Path(media[key]).is_absolute()
                else (manifest_path.parent / media[key]).resolve()
                for key in ("video", "captions", "thumbnail")
            }
            video_id = upload_video(
                youtube,
                video_path=media_paths["video"],
                thumbnail_path=media_paths["thumbnail"],
                captions_path=media_paths["captions"],
                idea=idea,
                marker=marker,
                publish_at=publish_times[index],
                language=settings.language,
                upload_caption_track=settings.upload_caption_track,
            )
            report["uploaded"].append(
                {
                    "marker": marker,
                    "video_id": video_id,
                    "title": idea.title,
                    "publish_at": publish_times[index].isoformat(),
                }
            )
        except Exception as exc:
            report["failures"].append({"slot": index + 1, "marker": marker, "error": str(exc)})

    video_ids = [item["video_id"] for item in report["uploaded"] + report["skipped_duplicates"]]
    if video_ids:
        start = (datetime.now(timezone.utc).date() - timedelta(days=7)).isoformat()
        end = datetime.now(timezone.utc).date().isoformat()
        try:
            credentials = credentials_from_environment(settings)
            report["analytics"] = analytics_rows(credentials, video_ids, start, end)
            titles_by_id = {
                item["video_id"]: item.get("title", "Previously published video")
                for item in report["uploaded"] + report["skipped_duplicates"]
            }
            feedback = create_performance_feedback(report["analytics"], titles_by_id)
            save_performance(
                Path(__file__).resolve().parents[1] / "data" / "performance.json",
                feedback,
            )
        except Exception as exc:
            report["analytics_warning"] = "; ".join(
                item for item in (report["analytics_warning"], str(exc)) if item
            )
    report["finished_at"] = datetime.now(timezone.utc).isoformat()
    return report


def upload_private_test(settings: Settings, manifest_path: Path, slot: int) -> dict[str, str]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = manifest.get("videos")
    if not isinstance(entries, list) or not entries:
        raise ValueError("Manifest must contain a non-empty 'videos' list.")
    if slot < 1 or slot > len(entries):
        raise ValueError(f"slot must be between 1 and {len(entries)}.")
    entry = entries[slot - 1]
    marker = entry.get("marker")
    if not isinstance(marker, str) or not marker.startswith("ysa-"):
        raise ValueError(f"Manifest slot {slot} has an invalid duplicate marker.")
    test_marker = f"{marker}-private-test"
    youtube = create_client(settings)
    existing = find_existing_marker(youtube, test_marker)
    if existing:
        verification = verify_video_visibility(youtube, existing)
        if verification["privacy_status"] != "private":
            raise RuntimeError(
                f"Previous private verification video {existing} is {verification['privacy_status']!r}, "
                "not private; stopping."
            )
        return verification

    idea = VideoIdea.from_json(entry.get("idea"))
    media = entry.get("media", {})
    media_paths = {
        key: Path(media[key])
        if Path(media[key]).is_absolute()
        else (manifest_path.parent / media[key]).resolve()
        for key in ("video", "captions", "thumbnail")
    }
    video_id = upload_video(
        youtube,
        video_path=media_paths["video"],
        thumbnail_path=media_paths["thumbnail"],
        captions_path=media_paths["captions"],
        idea=idea,
        marker=test_marker,
        publish_at=None,
        language=settings.language,
        privacy_status="private",
        upload_caption_track=settings.upload_caption_track,
    )
    verification = verify_video_visibility(youtube, video_id)
    if verification["privacy_status"] != "private":
        raise RuntimeError(
            f"YouTube API reports video {video_id} privacy as "
            f"{verification['privacy_status']!r}, expected 'private'."
        )
    return verification


def render_report(report: dict[str, Any]) -> str:
    lines = ["# YouTube Shorts run report", ""]
    channel_stats = report.get("channel_statistics")
    if channel_stats:
        subscribers = (
            "hidden"
            if channel_stats.get("subscribers_hidden")
            else channel_stats.get("subscribers", "unavailable")
        )
        lines.append(
            f"Channel totals: **{subscribers} subscribers**, "
            f"**{channel_stats.get('total_views', 'unavailable')} views**, "
            f"**{channel_stats.get('video_count', 'unavailable')} videos**."
        )
    for item in report.get("uploaded", []):
        lines.append(
            f"- Scheduled **{_markdown_cell(item['title'])}**: "
            f"https://youtu.be/{item['video_id']} at {item['publish_at']}."
        )
    for item in report.get("skipped_duplicates", []):
        lines.append(f"- Skipped duplicate marker `{item['marker']}` (video `{item['video_id']}`).")
    for item in report.get("failures", []):
        lines.append(f"- **Failed slot {item['slot']}** (`{item.get('marker')}`): {item['error']}")
    if report.get("analytics"):
        lines.extend(["", "## Recent performance", "", "| Video | Views | Avg. view % | Watch minutes | Likes | Comments |", "| --- | ---: | ---: | ---: | ---: | ---: |"])
        for row in report["analytics"]:
            lines.append(
                f"| {row.get('video', '')} | {row.get('views', 0)} | "
                f"{row.get('averageViewPercentage', 0)} | {row.get('estimatedMinutesWatched', 0)} | "
                f"{row.get('likes', 0)} | {row.get('comments', 0)} |"
            )
    if report.get("analytics_warning"):
        lines.extend(["", f"> Analytics unavailable: {report['analytics_warning']}"])
    if not report.get("uploaded") and not report.get("skipped_duplicates") and not report.get("failures"):
        lines.append("- No videos were processed.")
    return "\n".join(lines) + "\n"
