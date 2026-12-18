from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from shorts.config import get_settings
from shorts.feedback import create_performance_feedback
from shorts.media import make_caption_file
from shorts.models import VideoIdea, automation_marker, parse_model_json
from shorts.scheduling import next_publish_times
from shorts.youtube import upload_video, verify_video_visibility


class ModelTests(unittest.TestCase):
    def test_marker_is_stable_per_run_and_slot(self) -> None:
        first = automation_marker("12345", 2)
        self.assertEqual(first, automation_marker("12345", 2))
        self.assertNotEqual(first, automation_marker("12345", 3))

    def test_marker_rejects_bad_slot(self) -> None:
        with self.assertRaises(ValueError):
            automation_marker("12345", 0)

    def test_model_json_accepts_fenced_json_and_normalizes_hashtags(self) -> None:
        parsed = parse_model_json('```json\n{"title":"Test","hashtags":["#Gardening!"]}\n```')
        self.assertEqual(parsed["title"], "Test")
        idea = VideoIdea.from_json(
            {
                "title": "A useful tip",
                "hook": "Try this",
                "script": " ".join(["word"] * 120),
                "description": "A description",
                "tags": ["garden"],
                "hashtags": ["#Garden!"],
                "scene_prompts": [f"cinematic scene {index}" for index in range(5)],
            }
        )
        self.assertEqual(idea.hashtags, ("#Garden",))

    def test_model_rejects_long_title(self) -> None:
        with self.assertRaisesRegex(ValueError, "100-character"):
            VideoIdea.from_json(
                {
                    "title": "x" * 101,
                    "hook": "Hook",
                    "script": " ".join(["word"] * 120),
                    "description": "Description",
                    "tags": [],
                    "hashtags": [],
                    "scene_prompts": [f"cinematic scene {index}" for index in range(5)],
                }
            )


class SchedulingTests(unittest.TestCase):
    def test_next_slots_obey_lead_time_and_wrap_to_next_day(self) -> None:
        now = datetime(2026, 12, 17, 22, 45, tzinfo=timezone.utc)
        result = next_publish_times(("13:00", "17:00", "21:00"), 3, 30, now)
        self.assertEqual(
            result,
            [
                datetime(2026, 12, 18, 13, 0, tzinfo=timezone.utc),
                datetime(2026, 12, 18, 17, 0, tzinfo=timezone.utc),
                datetime(2026, 12, 18, 21, 0, tzinfo=timezone.utc),
            ],
        )

    def test_next_slot_skips_insufficient_lead(self) -> None:
        now = datetime(2026, 12, 17, 12, 45, tzinfo=timezone.utc)
        result = next_publish_times(("13:00", "17:00", "21:00"), 1, 30, now)
        self.assertEqual(result[0], datetime(2026, 12, 17, 17, 0, tzinfo=timezone.utc))

    def test_settings_validate_timezone_slots_and_lead(self) -> None:
        with patch.dict(
            "os.environ",
            {
                "CHANNEL_NICHE": "gardening",
                "YOUTUBE_API_KEY": "test-key",
                "PUBLISH_TIMES_UTC": "13:00,17:00,21:00",
                "PUBLISH_LEAD_MINUTES": "30",
            },
            clear=True,
        ):
            settings = get_settings()
        self.assertEqual(settings.publish_times, ("13:00", "17:00", "21:00"))
        with patch.dict(
            "os.environ",
            {
                "CHANNEL_NICHE": "gardening",
                "YOUTUBE_API_KEY": "test-key",
                "PUBLISH_TIMES_UTC": "25:00,17:00,21:00",
            },
            clear=True,
        ):
            with self.assertRaisesRegex(ValueError, "valid UTC time"):
                get_settings()


class CaptionTests(unittest.TestCase):
    def test_caption_chunks_are_sequential_and_end_at_duration(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "captions.srt"
            make_caption_file(" ".join(f"word{i}" for i in range(15)), 30, path)
            content = path.read_text(encoding="utf-8")
            self.assertIn("00:00:00,000 --> 00:00:14,000", content)
            self.assertIn("00:00:14,000 --> 00:00:28,000", content)
            self.assertIn("00:00:28,000 --> 00:00:30,000", content)
            self.assertEqual(content.count("-->"), 3)

    def test_performance_feedback_orders_by_retention(self) -> None:
        result = create_performance_feedback(
            [
                {"video": "a", "views": 100, "averageViewPercentage": 35.5},
                {"video": "b", "views": 10, "averageViewPercentage": 70.0},
            ],
            {"a": "First", "b": "Second"},
        )
        self.assertEqual(result["videos"][0]["title"], "Second")
        self.assertEqual(result["videos"][0]["average_view_percentage"], 70.0)


class UploadTests(unittest.TestCase):
    def test_private_upload_has_no_publish_time_and_can_be_verified(self) -> None:
        idea = VideoIdea(
            title="A private test",
            hook="Test hook",
            script=" ".join(["word"] * 120),
            description="Test description",
            tags=("test",),
            hashtags=("#test",),
            disclosure="AI-generated narration and graphics.",
            scene_prompts=tuple(f"cinematic scene {index}" for index in range(5)),
        )
        youtube = Mock()
        request = youtube.videos.return_value.insert.return_value
        request.next_chunk.return_value = (None, {"id": "abc123"})
        youtube.videos.return_value.list.return_value.execute.return_value = {
            "items": [
                {
                    "snippet": {"title": idea.title},
                    "status": {"privacyStatus": "private"},
                }
            ]
        }
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "short.mp4"
            thumbnail = Path(directory) / "thumbnail.jpg"
            video.write_bytes(b"mp4 test fixture")
            thumbnail.write_bytes(b"jpeg test fixture")
            with patch("shorts.youtube.MediaFileUpload"):
                video_id = upload_video(
                    youtube,
                    video_path=video,
                    thumbnail_path=thumbnail,
                    idea=idea,
                    marker="ysa-test-private",
                    publish_at=None,
                    privacy_status="private",
                )
        body = youtube.videos.return_value.insert.call_args.kwargs["body"]
        self.assertEqual(video_id, "abc123")
        self.assertEqual(body["status"], {"privacyStatus": "private"})
        self.assertEqual(verify_video_visibility(youtube, video_id)["privacy_status"], "private")


if __name__ == "__main__":
    unittest.main()
