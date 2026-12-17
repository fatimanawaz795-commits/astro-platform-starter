from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

from .models import VideoIdea


def _run(command: list[str], *, cwd: Path | None = None, input_text: str | None = None) -> str:
    try:
        completed = subprocess.run(
            command,
            cwd=cwd,
            input=input_text,
            text=True,
            check=True,
            capture_output=True,
        )
    except FileNotFoundError as exc:
        raise RuntimeError(f"Required executable {command[0]!r} is not installed or not on PATH.") from exc
    except subprocess.CalledProcessError as exc:
        tail = (exc.stderr or exc.stdout)[-2000:]
        raise RuntimeError(f"Command failed ({command[0]}): {tail}") from exc
    return completed.stdout.strip()


def require_media_tools() -> None:
    missing = [program for program in ("ffmpeg", "ffprobe", "espeak-ng") if not shutil.which(program)]
    if missing:
        raise RuntimeError(f"Missing media tools: {', '.join(missing)}. See README setup instructions.")


def _timestamp(seconds: float) -> str:
    milliseconds = max(0, round(seconds * 1000))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    secs, millis = divmod(remainder, 1000)
    return f"{hours:02}:{minutes:02}:{secs:02},{millis:03}"


def make_caption_file(script: str, duration: float, path: Path) -> None:
    words = script.split()
    chunks = [" ".join(words[index : index + 7]) for index in range(0, len(words), 7)]
    total_words = sum(len(chunk.split()) for chunk in chunks)
    elapsed = 0.0
    entries = []
    for index, chunk in enumerate(chunks, 1):
        start = elapsed
        elapsed += duration * len(chunk.split()) / total_words
        end = min(elapsed, duration)
        entries.extend([str(index), f"{_timestamp(start)} --> {_timestamp(end)}", chunk, ""])
    path.write_text("\n".join(entries), encoding="utf-8")


def _duration(path: Path) -> float:
    output = _run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ]
    )
    return float(output)


def render_short(
    idea: VideoIdea, directory: Path, scene_images: list[Path]
) -> dict[str, str | float | list[str]]:
    require_media_tools()
    if len(scene_images) != 5 or any(not item.is_file() for item in scene_images):
        raise ValueError("Rendering requires exactly five existing AI-generated scene images.")
    directory.mkdir(parents=True, exist_ok=True)
    audio = directory / "narration.wav"
    video = directory / "short.mp4"
    captions = directory / "captions.srt"
    thumbnail = directory / "thumbnail.jpg"

    _run(["espeak-ng", "-w", str(audio), "--stdin"], input_text=idea.script)
    duration = _duration(audio)
    if not (30 <= duration <= 59):
        raise ValueError(
            f"Narration length is {duration:.1f}s; expected 30-59s. Adjust the script or narration speed."
        )
    make_caption_file(idea.script, duration, captions)
    (directory / "hook.txt").write_text(idea.hook.replace("\n", " "), encoding="utf-8")
    (directory / "title.txt").write_text(idea.title.replace("\n", " "), encoding="utf-8")

    scene_duration = duration / len(scene_images)
    filter_parts = []
    command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    for index, image in enumerate(scene_images):
        command.extend(
            [
                "-loop",
                "1",
                "-framerate",
                "30",
                "-t",
                f"{scene_duration:.3f}",
                "-i",
                str(image.resolve()),
            ]
        )
        filter_parts.append(
            f"[{index}:v]scale=1080:1920:force_original_aspect_ratio=increase,"
            f"crop=1080:1920,zoompan=z='min(zoom+0.0007,1.10)':"
            "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s=1080x1920:fps=30,"
            f"trim=duration={scene_duration:.3f},setpts=PTS-STARTPTS[v{index}]"
        )
    audio_index = len(scene_images)
    command.extend(["-i", str(audio.resolve())])
    frequencies = (110, 164, 220)
    for frequency in frequencies:
        command.extend(
            [
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency={frequency}:sample_rate=44100:duration={duration:.3f}",
            ]
        )
    filter_parts.append(
        "".join(f"[v{index}]" for index in range(len(scene_images)))
        + f"concat=n={len(scene_images)}:v=1:a=0,"
        "drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:"
        "textfile=hook.txt:fontcolor=white:fontsize=54:x=(w-text_w)/2:y=150:"
        "line_spacing=12:box=1:boxcolor=black@0.58:boxborderw=24:"
        "enable='between(t,0,5)',"
        "subtitles=captions.srt:force_style='FontName=DejaVu Sans,FontSize=22,"
        "PrimaryColour=&H00FFFFFF&,OutlineColour=&H00000000&,BorderStyle=3,"
        "Outline=2,Shadow=1,Alignment=2,MarginV=260'[v]"
    )
    audio_filters = [f"[{audio_index}:a]volume=1[narration]"]
    music_labels = []
    for index, volume in enumerate((0.045, 0.025, 0.015), 1):
        label = f"music{index}"
        music_labels.append(f"[{label}]")
        audio_filters.append(f"[{audio_index + index}:a]volume={volume}[{label}]")
    audio_filters.append(
        "[narration]"
        + "".join(music_labels)
        + f"amix=inputs={len(frequencies) + 1}:duration=first:normalize=0,"
        "alimiter=limit=0.95[a]"
    )
    filter_parts.extend(audio_filters)
    video_filter = ";".join(filter_parts)
    command.extend(
        [
            "-filter_complex",
            video_filter,
            "-map",
            "[v]",
            "-map",
            "[a]",
            "-t",
            f"{duration:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(video),
        ]
    )
    _run(
        command,
        cwd=directory,
    )
    _run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            "1",
            "-i",
            str(video),
            "-frames:v",
            "1",
            "-vf",
            "scale=1280:720:force_original_aspect_ratio=decrease,"
            "pad=1280:720:(ow-iw)/2:(oh-ih)/2:color=0x10182c",
            "-q:v",
            "3",
            str(thumbnail),
        ]
    )
    return {
        "video": str(video),
        "captions": str(captions),
        "thumbnail": str(thumbnail),
        "scene_images": [str(item) for item in scene_images],
        "duration_seconds": round(duration, 2),
    }


def write_manifest(path: Path, entries: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"videos": entries}, indent=2, ensure_ascii=False), encoding="utf-8")


def safe_filename(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:48] or "short"
