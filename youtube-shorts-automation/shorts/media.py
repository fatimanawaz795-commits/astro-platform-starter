from __future__ import annotations

import json
import re
import shutil
import subprocess
import textwrap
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
    idea: VideoIdea, directory: Path, scene_beats: list[str]
) -> dict[str, str | float | list[str]]:
    require_media_tools()
    if len(scene_beats) != 5:
        raise ValueError("Rendering requires exactly five generated scene descriptions.")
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

    scene_duration = duration / len(scene_beats)
    filter_parts = []
    command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    scene_colors = ("0x17233d", "0x38243f", "0x183a40", "0x47312e", "0x202c47")
    beat_files = []
    for index, scene_text in enumerate(scene_beats):
        beat_file = directory / f"scene-{index + 1:02}.txt"
        beat_file.write_text(
            "\n".join(textwrap.wrap(scene_text.strip(), width=28))[:600],
            encoding="utf-8",
        )
        beat_files.append(beat_file)
        command.extend(
            [
                "-f",
                "lavfi",
                "-i",
                f"color=c={scene_colors[index]}:s=1080x1920:r=30:d={scene_duration:.3f}",
            ]
        )
        filter_parts.append(
            f"[{index}:v]"
            f"drawbox=x='80+35*sin(t*0.8)':y=280:w=920:h=1220:"
            f"color={scene_colors[index]}@0.68:t=fill,"
            f"drawbox=x='120+200*sin(t*0.45)':y=340:w=220:h=18:"
            "color=0x42c8d8@0.8:t=fill,"
            f"drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:"
            f"textfile=scene-{index + 1:02}.txt:fontcolor=white:fontsize=44:"
            "x=150:y=(h-text_h)/2:line_spacing=14:"
            "box=1:boxcolor=black@0.22:boxborderw=26,"
            f"drawbox=x='180+80*sin(t*0.6)':y=1450:w=720:h=8:"
            f"color=0xffbd59@0.85:t=fill[v{index}]"
        )
    audio_index = len(scene_beats)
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
        "".join(f"[v{index}]" for index in range(len(scene_beats)))
        + f"concat=n={len(scene_beats)}:v=1:a=0,"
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
        "scene_beats": [str(item) for item in beat_files],
        "duration_seconds": round(duration, 2),
    }


def write_manifest(path: Path, entries: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"videos": entries}, indent=2, ensure_ascii=False), encoding="utf-8")


def safe_filename(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:48] or "short"
