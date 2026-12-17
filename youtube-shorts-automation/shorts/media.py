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


def render_short(idea: VideoIdea, directory: Path) -> dict[str, str | float]:
    require_media_tools()
    directory.mkdir(parents=True, exist_ok=True)
    audio = directory / "narration.wav"
    video = directory / "short.mp4"
    captions = directory / "captions.srt"
    thumbnail = directory / "thumbnail.jpg"

    _run(["espeak-ng", "-w", str(audio), "--stdin"], input_text=idea.script)
    duration = _duration(audio)
    if not (10 <= duration <= 59):
        raise ValueError(
            f"Narration length is {duration:.1f}s; expected 10-59s. Shorten or expand the script."
        )
    make_caption_file(idea.script, duration, captions)
    (directory / "hook.txt").write_text(idea.hook.replace("\n", " "), encoding="utf-8")
    (directory / "title.txt").write_text(idea.title.replace("\n", " "), encoding="utf-8")

    video_filter = (
        "drawbox=x=48:y=280:w=984:h=1360:color=0x17233d@0.92:t=fill,"
        "drawbox=x=380+260*sin(t):y=330:w=90:h=90:color=0x42c8d8@0.36:t=fill,"
        "drawbox=x=520-220*sin(t*0.7):y=1510:w=120:h=24:color=0xffbd59@0.8:t=fill,"
        "drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:"
        "textfile=hook.txt:fontcolor=white:fontsize=58:x=(w-text_w)/2:y=440:"
        "line_spacing=12:box=1:boxcolor=0x263957@0.7:boxborderw=20,"
        "subtitles=captions.srt:force_style='FontName=DejaVu Sans,FontSize=22,"
        "PrimaryColour=&H00FFFFFF&,OutlineColour=&H00000000&,BorderStyle=3,"
        "Outline=2,Shadow=1,Alignment=2,MarginV=260'"
    )
    _run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c=0x10182c:s=1080x1920:r=30:d={duration:.3f}",
            "-i",
            str(audio),
            "-vf",
            video_filter,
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
        ],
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
        "duration_seconds": round(duration, 2),
    }


def write_manifest(path: Path, entries: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"videos": entries}, indent=2, ensure_ascii=False), encoding="utf-8")


def safe_filename(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:48] or "short"
