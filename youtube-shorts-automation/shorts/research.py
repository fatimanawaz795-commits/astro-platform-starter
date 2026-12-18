from __future__ import annotations

from datetime import datetime, timedelta, timezone

from googleapiclient.discovery import build

from .models import Trend


def find_trends(api_key: str, niche: str, region: str, language: str) -> list[Trend]:
    youtube = build("youtube", "v3", developerKey=api_key, cache_discovery=False)
    published_after = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    response = (
        youtube.search()
        .list(
            part="snippet",
            q=niche,
            type="video",
            order="viewCount",
            publishedAfter=published_after,
            maxResults=15,
            regionCode=region,
            relevanceLanguage=language,
            safeSearch="strict",
        )
        .execute(num_retries=3)
    )
    ids = [entry["id"]["videoId"] for entry in response.get("items", []) if entry.get("id", {}).get("videoId")]
    if not ids:
        return []
    stats_response = (
        youtube.videos()
        .list(part="statistics", id=",".join(ids))
        .execute(num_retries=3)
    )
    stats = {item["id"]: int(item.get("statistics", {}).get("viewCount", 0)) for item in stats_response.get("items", [])}
    trends = []
    for item in response.get("items", []):
        video_id = item.get("id", {}).get("videoId")
        snippet = item.get("snippet", {})
        if not video_id or not snippet.get("title"):
            continue
        trends.append(
            Trend(
                title=snippet["title"][:180],
                channel=snippet.get("channelTitle", "Unknown channel")[:100],
                views=stats.get(video_id, 0),
                url=f"https://www.youtube.com/watch?v={video_id}",
            )
        )
    return sorted(trends, key=lambda trend: trend.views, reverse=True)
