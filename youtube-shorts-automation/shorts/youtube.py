from __future__ import annotations

import json
import os
import stat
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

from .config import Settings
from .models import VideoIdea

SCOPES = (
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
)


def credentials_from_environment(settings: Settings) -> Any:
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request

    serialized = os.getenv("YOUTUBE_TOKEN_JSON", "").strip()
    if serialized:
        info = json.loads(serialized)
        credentials = Credentials.from_authorized_user_info(info, scopes=_requested_scopes(settings))
    elif settings.token_file.is_file():
        credentials = Credentials.from_authorized_user_file(
            str(settings.token_file), _requested_scopes(settings)
        )
    else:
        raise RuntimeError(
            "YouTube OAuth token is missing. Run `python -m shorts.cli auth` locally, then configure "
            "YOUTUBE_TOKEN_JSON as an Actions secret."
        )
    if credentials.expired and credentials.refresh_token:
        credentials.refresh(Request())
    if not credentials.valid:
        raise RuntimeError("YouTube OAuth credentials are invalid or expired; re-authorize the channel.")
    return credentials


def authorize_locally(settings: Settings) -> None:
    from google_auth_oauthlib.flow import InstalledAppFlow

    if not settings.client_secrets_file.is_file():
        raise FileNotFoundError(f"OAuth client file not found: {settings.client_secrets_file}")
    flow = InstalledAppFlow.from_client_secrets_file(
        str(settings.client_secrets_file), _requested_scopes(settings)
    )
    credentials = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    settings.token_file.parent.mkdir(parents=True, exist_ok=True)
    settings.token_file.write_text(credentials.to_json(), encoding="utf-8")
    settings.token_file.chmod(stat.S_IRUSR | stat.S_IWUSR)
    print(f"OAuth token saved with owner-only permissions at {settings.token_file}.")


def _requested_scopes(settings: Settings) -> tuple[str, ...]:
    scopes = list(SCOPES)
    if settings.upload_caption_track:
        scopes.append("https://www.googleapis.com/auth/youtube.force-ssl")
    return tuple(scopes)


def create_client(settings: Settings) -> Any:
    credentials = credentials_from_environment(settings)
    return build("youtube", "v3", credentials=credentials, cache_discovery=False)


def find_existing_marker(youtube: Any, marker: str) -> str | None:
    channel = youtube.channels().list(part="contentDetails", mine=True).execute(num_retries=3)
    items = channel.get("items", [])
    if not items:
        raise RuntimeError("OAuth user has no YouTube channel.")
    playlist_id = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    page_token = None
    for _ in range(4):
        response = (
            youtube.playlistItems()
            .list(
                part="snippet",
                playlistId=playlist_id,
                maxResults=50,
                pageToken=page_token,
            )
            .execute(num_retries=3)
        )
        for item in response.get("items", []):
            description = item.get("snippet", {}).get("description", "")
            if marker in description:
                return item.get("snippet", {}).get("resourceId", {}).get("videoId")
        page_token = response.get("nextPageToken")
        if not page_token:
            break
    return None


def upload_video(
    youtube: Any,
    *,
    video_path: Path,
    thumbnail_path: Path,
    idea: VideoIdea,
    marker: str,
    publish_at: datetime | None,
    language: str = "en",
    privacy_status: str = "private",
    upload_caption_track: bool = False,
    captions_path: Path | None = None,
) -> str:
    if privacy_status not in {"private", "unlisted"}:
        raise ValueError("privacy_status must be 'private' or 'unlisted'.")
    if publish_at is not None and privacy_status != "private":
        raise ValueError("YouTube scheduled publishing requires private visibility.")
    if not video_path.is_file():
        raise FileNotFoundError(f"Rendered video file not found: {video_path}")
    if not thumbnail_path.is_file():
        raise FileNotFoundError(f"Thumbnail file not found: {thumbnail_path}")
    if upload_caption_track and (captions_path is None or not captions_path.is_file()):
        raise FileNotFoundError("Caption-track upload was enabled, but the SRT file is missing.")
    description_parts = [idea.description]
    if idea.hashtags:
        description_parts.append(" ".join(idea.hashtags))
    if idea.disclosure:
        description_parts.append(idea.disclosure)
    description_parts.append(f"Automation ID: {marker}")
    body = {
        "snippet": {
            "title": idea.title,
            "description": "\n\n".join(description_parts)[:5000],
            "tags": list(idea.tags),
            "categoryId": "27",
            "defaultLanguage": language,
        },
        "status": {
            "privacyStatus": privacy_status,
        },
    }
    if publish_at is not None:
        body["status"]["publishAt"] = (
            publish_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        )
    request = youtube.videos().insert(
        part="snippet,status",
        body=body,
        media_body=MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True, chunksize=8 * 1024 * 1024),
    )
    response = None
    attempts = 0
    while response is None:
        try:
            _, response = request.next_chunk()
        except HttpError as exc:
            if exc.resp.status not in {500, 502, 503, 504} or attempts >= 5:
                raise
            time.sleep(min(2**attempts, 30))
            attempts += 1
    video_id = response.get("id")
    if not video_id:
        raise RuntimeError("YouTube upload completed without returning a video ID.")

    try:
        youtube.thumbnails().set(
            videoId=video_id,
            media_body=MediaFileUpload(str(thumbnail_path), mimetype="image/jpeg"),
        ).execute(num_retries=3)
    except HttpError as exc:
        print(f"Warning: thumbnail upload failed for {video_id}: {exc}")

    if upload_caption_track and captions_path:
        try:
            youtube.captions().insert(
                part="snippet",
                body={
                    "snippet": {
                        "videoId": video_id,
                        "language": "en",
                        "name": "English",
                        "isDraft": False,
                    }
                },
                media_body=MediaFileUpload(str(captions_path), mimetype="application/x-subrip"),
            ).execute(num_retries=3)
        except HttpError as exc:
            raise RuntimeError(
                f"Video {video_id} uploaded, but caption track upload failed: {exc}"
            ) from exc
    return video_id


def analytics_rows(
    credentials: Any, video_ids: list[str], start_date: str, end_date: str
) -> list[dict[str, Any]]:
    from googleapiclient.discovery import build as build_api

    analytics = build_api("youtubeAnalytics", "v2", credentials=credentials, cache_discovery=False)
    report = (
        analytics.reports()
        .query(
            ids="channel==MINE",
            startDate=start_date,
            endDate=end_date,
            metrics="views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,likes,comments",
            dimensions="video",
            filters="video==" + ",".join(video_ids),
            sort="-views",
        )
        .execute(num_retries=3)
    )
    columns = [column["name"] for column in report.get("columnHeaders", [])]
    return [dict(zip(columns, row)) for row in report.get("rows", [])]


def channel_statistics(youtube: Any) -> dict[str, Any]:
    response = youtube.channels().list(part="statistics", mine=True).execute(num_retries=3)
    items = response.get("items", [])
    if not items:
        raise RuntimeError("YouTube did not return statistics for the authorized channel.")
    statistics = items[0].get("statistics", {})
    return {
        "subscribers": statistics.get("subscriberCount"),
        "total_views": statistics.get("viewCount"),
        "video_count": statistics.get("videoCount"),
        "subscribers_hidden": statistics.get("hiddenSubscriberCount", False),
    }


def verify_video_visibility(youtube: Any, video_id: str) -> dict[str, str]:
    response = youtube.videos().list(part="snippet,status", id=video_id).execute(num_retries=3)
    items = response.get("items", [])
    if not items:
        raise RuntimeError(f"YouTube API could not find uploaded video {video_id}.")
    item = items[0]
    return {
        "video_id": video_id,
        "title": item.get("snippet", {}).get("title", ""),
        "privacy_status": item.get("status", {}).get("privacyStatus", ""),
    }
