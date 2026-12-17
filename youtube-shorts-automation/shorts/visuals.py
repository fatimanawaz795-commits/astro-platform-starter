from __future__ import annotations

import json
import random
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any


def _request_json(url: str, payload: dict[str, Any] | None = None, timeout: int = 30) -> Any:
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"} if data else {},
        method="POST" if data else "GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        details = exc.read().decode("utf-8", errors="replace")[-2000:]
        raise RuntimeError(f"ComfyUI returned HTTP {exc.code}: {details}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(f"Could not reach ComfyUI at {url}: {exc}") from exc


def _workflow(prompt: str, checkpoint: str, seed: int) -> dict[str, Any]:
    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": checkpoint}},
        "2": {
            "class_type": "CLIPTextEncode",
            "inputs": {
                "text": (
                    "cinematic vertical film still, original fictional scene, "
                    "photorealistic dramatic storytelling, expressive lighting, "
                    "high detail, coherent visual continuity, no text, no watermark. "
                    + prompt
                ),
                "clip": ["1", 1],
            },
        },
        "3": {
            "class_type": "CLIPTextEncode",
            "inputs": {
                "text": "text, captions, watermark, logo, celebrity, public figure, extra fingers, deformed face",
                "clip": ["1", 1],
            },
        },
        "4": {
            "class_type": "EmptyLatentImage",
            "inputs": {"width": 576, "height": 1024, "batch_size": 1},
        },
        "5": {
            "class_type": "KSampler",
            "inputs": {
                "seed": seed,
                "steps": 24,
                "cfg": 6.5,
                "sampler_name": "dpmpp_2m",
                "scheduler": "karras",
                "denoise": 1,
                "model": ["1", 0],
                "positive": ["2", 0],
                "negative": ["3", 0],
                "latent_image": ["4", 0],
            },
        },
        "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
        "7": {
            "class_type": "SaveImage",
            "inputs": {"filename_prefix": "shorts_automation", "images": ["6", 0]},
        },
    }


def generate_scenes(
    prompts: tuple[str, ...],
    output: Path,
    base_url: str,
    checkpoint: str,
    *,
    timeout_seconds: int = 1200,
) -> list[Path]:
    if len(prompts) != 5:
        raise ValueError("Exactly five scene prompts are required.")
    output.mkdir(parents=True, exist_ok=True)
    client_id = str(uuid.uuid4())
    generated: list[Path] = []
    for index, scene_prompt in enumerate(prompts, 1):
        response = _request_json(
            f"{base_url}/prompt",
            {
                "client_id": client_id,
                "prompt": _workflow(scene_prompt, checkpoint, random.SystemRandom().randrange(2**32)),
            },
        )
        prompt_id = response.get("prompt_id")
        if not isinstance(prompt_id, str) or not prompt_id:
            raise RuntimeError(f"ComfyUI did not accept scene {index}: {response}")
        deadline = time.monotonic() + timeout_seconds
        image_info: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            history = _request_json(f"{base_url}/history/{urllib.parse.quote(prompt_id)}")
            run = history.get(prompt_id, {})
            status = run.get("status", {})
            if status.get("status_str") == "error":
                raise RuntimeError(f"ComfyUI failed to generate scene {index}: {status.get('messages')}")
            for node_output in run.get("outputs", {}).values():
                images = node_output.get("images", [])
                if images:
                    image_info = images[0]
                    break
            if image_info:
                break
            time.sleep(2)
        if image_info is None:
            raise TimeoutError(
                f"ComfyUI did not finish scene {index} within {timeout_seconds} seconds."
            )
        query = urllib.parse.urlencode(
            {
                "filename": image_info["filename"],
                "subfolder": image_info.get("subfolder", ""),
                "type": image_info.get("type", "output"),
            }
        )
        image_request = urllib.request.Request(f"{base_url}/view?{query}")
        try:
            with urllib.request.urlopen(image_request, timeout=60) as response:
                image_bytes = response.read()
        except (urllib.error.URLError, TimeoutError) as exc:
            raise RuntimeError(f"Could not download generated scene {index} from ComfyUI.") from exc
        if not image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            raise RuntimeError(f"ComfyUI returned a non-PNG response for scene {index}.")
        path = output / f"scene-{index:02}.png"
        path.write_bytes(image_bytes)
        generated.append(path)
    return generated
