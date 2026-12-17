# Local-first YouTube Shorts automation

This project researches recent YouTube videos in a configured niche, creates original 30-60 second fictional stories with a local Ollama model, generates five vertical scenes per video with local ComfyUI/Stable Diffusion, adds offline narration and captions with FFmpeg, and schedules three uploads per daily run through the official YouTube Data API. A separate GitHub Actions publishing job waits for an environment reviewer after drafts are rendered. No paid AI model, stock media, music catalog, video API, or hosting service is required.

The project is isolated in this directory; the Astro/Netlify site itself is not changed. The only root-level addition is `.github/workflows/youtube-shorts.yml`, required because GitHub Actions only discovers workflows at the repository root.

## What is automated

- Recent niche research: YouTube Data API `search.list`, sorted by recent view count.
- Original scripting and SEO: Ollama running locally; fictional scripts, titles, descriptions, tags, hashtags, and five visual prompts are generated and validated.
- Narration and visuals: offline `espeak-ng`, local ComfyUI image generation from a locally installed Stable Diffusion XL checkpoint, and FFmpeg for vertical scene motion, captions, and a thumbnail. A subtle ambient bed is synthesized from original tones; no third-party footage or music is used.
- Optional custom thumbnail upload where the channel/API permits it. The thumbnail is created from the generated video.
- Upload and scheduling: `videos.insert` sets each video private with a future `publishAt` time.
- Duplicate prevention: each run/slot has a deterministic marker. Before uploading, the publisher checks the channel's recent uploads playlist for that marker. Re-running the same workflow run skips uploads already present.
- Performance reporting: YouTube Analytics API reports views, average view duration/percentage, watch minutes, likes, and comments when available; channel totals include subscribers and total views.
- Feedback loop: recent top-performing metrics are saved in GitHub Actions cache and supplied as bounded, untrusted context for future script ideas. It nudges topic/format choices; it does not guarantee growth.
- Recovery and reporting: transient upload errors are retried; item failures and analytics permission failures are written to the run report/summary.
- Reports are published in the Actions run summary and downloadable as a 30-day `shorts-publish-report` artifact.

No system can guarantee views, monetization, or perfect factuality. Review scripts and rendered drafts before approving publication. The local model and generated narration are synthetic; check YouTube's current altered/synthetic-content rules and use YouTube Studio's disclosure controls when the content qualifies. Generated captions are burned into the video; uploading a separate caption track is optional.

## Free components and practical limits

Python, Ollama, ComfyUI, FFmpeg, espeak-ng, and the Google API client libraries are free/open-source. Stable Diffusion XL weights are available without a subscription, but review their license and usage restrictions before publication. Local image generation requires substantial disk space and a supported GPU; the default portrait render uses 576×1024 images. YouTube Data API and YouTube Analytics API have free quotas, not unlimited usage. Google Cloud API enablement and OAuth consent are required. YouTube may restrict unverified API projects from public uploads until an API compliance audit is completed; the application cannot bypass that restriction. OAuth verification/testing-mode expiration can require periodic reauthorization. These are platform authorization/eligibility limits, not paid-service requirements.

GitHub Actions uses a **self-hosted local runner** for Ollama/FFmpeg and a GitHub-hosted runner for publishing. This keeps generation local and avoids paid AI inference. The publishing runner is separate so the OAuth secret is not present on the machine processing model output. A computer must be online at the scheduled time; if it is offline, the scheduled preparation job waits/fails and can be re-run. GitHub-hosted minutes and artifact limits vary by account; this workflow uses no GitHub-hosted runner minutes for generation.

## Prerequisites

On the machine that runs the preparation job:

- Python 3.10+
- GitHub Actions self-hosted runner registered only to this repository, with labels `self-hosted`, `linux`, `x64`, `shorts-local`
- Ollama and a locally pulled model (default: `llama3.2:3b`)
- ComfyUI with a locally installed SDXL checkpoint (default: `sd_xl_base_1.0.safetensors`); a GPU with at least 8 GB VRAM is recommended
- `ffmpeg`, `ffprobe`, `espeak-ng`, and DejaVu Sans fonts
- A stable internet connection to call YouTube's public API

For Debian/Ubuntu, a typical local install is:

```sh
sudo apt-get update
sudo apt-get install -y ffmpeg espeak-ng fonts-dejavu-core python3 python3-venv
```

Install Ollama from its official project instructions, then:

```sh
ollama pull llama3.2:3b
ollama serve
```

Keep the Ollama service running on the self-hosted runner. The app contacts `http://127.0.0.1:11434` by default.

Install ComfyUI from its official repository using the PyTorch build appropriate for your GPU. Download the Stable Diffusion XL Base 1.0 checkpoint from its official model page, accept/review its license, and place the file at `ComfyUI/models/checkpoints/sd_xl_base_1.0.safetensors`. Start ComfyUI on `127.0.0.1:8188`. The workflow checks both the ComfyUI endpoint and configured checkpoint before generation. Set `COMFYUI_BASE_URL` or `COMFYUI_CHECKPOINT` if your local setup differs. The model weights are large and each daily run renders 15 scene images; generation time depends on GPU performance.

## Configure YouTube authorization (one time)

1. In Google Cloud Console, create a project, enable **YouTube Data API v3** and **YouTube Analytics API**, and configure the OAuth consent screen.
2. Create an OAuth client ID for a **Desktop app** and download its client JSON as `youtube-shorts-automation/client_secret.json`. Keep it out of Git.
3. Configure an API key for the enabled YouTube Data API. Restrict it to the YouTube Data API where Google Cloud permits. This key is only used for public trend research, not channel access.
4. In this directory, create a virtual environment and install dependencies:

   ```sh
   python3 -m venv .venv
   . .venv/bin/activate
   python -m pip install -r requirements.txt
   cp .env.example .env
   ```

5. Edit `.env` and set `CHANNEL_NICHE`, `YOUTUBE_API_KEY`, and optional region, language, model, and UTC publishing times.
6. Authorize the **existing channel** interactively:

   ```sh
   python -m shorts.cli auth
   ```

   Sign in to the correct channel account and approve the upload, channel-read, and analytics scopes. If `UPLOAD_CAPTION_TRACK=true`, the additional captions scope is requested. This writes `token.json` with owner-only permissions. Do not print or commit it.
7. Copy the complete contents of `token.json` into the repository's **`youtube-publishing` environment secret** named `YOUTUBE_TOKEN_JSON`. Store the trend API key as repository secret `YOUTUBE_API_KEY`. Neither credential is required to be committed to source.

OAuth consent-screen testing mode can expire refresh tokens after a short period. Complete Google's applicable verification/production steps or reauthorize when required. Never share credentials with an external service or place them in workflow logs.

## Configure GitHub Actions

1. Push this project and `.github/workflows/youtube-shorts.yml` to the repository's default branch. The schedule runs at 06:00 UTC daily; dispatch is also available manually. The workflow never runs on pull requests.
2. Add repository variables: `CHANNEL_NICHE` (required); `YOUTUBE_REGION` (optional, defaults to `US`); `YOUTUBE_LANGUAGE` (optional, defaults to `en`); `OLLAMA_MODEL` (optional); `COMFYUI_CHECKPOINT` (optional, defaults to `sd_xl_base_1.0.safetensors`); `PUBLISH_TIMES_UTC` (optional, defaults to `13:00,17:00,21:00`); `UPLOAD_CAPTION_TRACK` (optional, defaults to `false`).
3. Add repository secret `YOUTUBE_API_KEY` and environment secret `YOUTUBE_TOKEN_JSON` as described above.
4. Register the local runner with this repository only and the labels listed under Prerequisites. Protect the runner machine and do not attach it to unrelated/public repositories or workflows that execute untrusted pull-request code. The prep job has no YouTube OAuth token.
5. In **Settings → Environments**, create `youtube-publishing`, add a required reviewer, and keep `YOUTUBE_TOKEN_JSON` at this environment scope. Each publisher job will wait for a human to inspect the `shorts-outbox` artifact (MP4s, scripts, captions, thumbnails) and approve. Do not approve until the output is reviewed. If required reviewers are unavailable, do not enable unattended uploads; use the local approval command below instead.
6. By default, scheduled runs only prepare drafts and the publish job is skipped. For a one-off test, manually dispatch the workflow with `publish_after_review` enabled; the environment reviewer must still approve after the videos are generated. After you have tested the end-to-end output, set repository variable `AUTO_PUBLISH_ENABLED=true` to let scheduled runs request reviewer approval automatically. Leave it unset to fail closed. Environment protection remains an independent publishing gate.
7. The public workflow has read-only repository permissions and no pull-request trigger. Schedule execution still requires the runner online and Actions enabled. For additional protection, branch-protect workflow changes and restrict who can approve the environment.

Because this repository is public, GitHub does not expose Actions secrets to anonymous visitors. The self-hosted runner is nevertheless a sensitive machine: restrict its registration to this repository and do not execute untrusted workflow revisions.

## Run locally

```sh
cd youtube-shorts-automation
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
# Fill .env, install/start Ollama and media tools, then:
python -m shorts.cli auth
python -m shorts.cli prepare --count 3 --run-id local
```

Inspect every MP4 and the `outbox/manifest.json`. Test one video through the official API as private and verify its visibility before scheduling a batch:

```sh
python -m shorts.cli upload-private-test --manifest outbox/manifest.json --slot 1 --confirm-private
```

The test upload is **private with no publish time**, so it cannot become public on a schedule. Once the API confirms `privacyStatus=private` and you have reviewed it in YouTube Studio, schedule the approved batch:

```sh
python -m shorts.cli publish --manifest outbox/manifest.json --approve
```

The `--approve` flag is an explicit local acknowledgement; the GitHub workflow additionally requires its protected environment reviewer. Videos are scheduled in the next available configured UTC slots with at least 30 minutes' lead time. If the account does not support scheduled publishing or API uploads, the run reports the API error instead of silently publishing publicly.

Set `UPLOAD_CAPTION_TRACK=true` to also send SRT files to YouTube as caption tracks. Burned-in captions are always present. Track uploads consume additional API quota. If enabled, set this in the local `.env` before running `auth`, then store the newly authorized token as `YOUTUBE_TOKEN_JSON`. Make the correct made-for-kids determination for your channel/video in YouTube Studio; the publisher intentionally does not make that audience declaration for you. Make the correct made-for-kids determination for your channel/video in YouTube Studio; the publisher intentionally does not make that audience declaration for you.

## Tests

Run the free, dependency-light unit tests with:

```sh
python -m unittest discover -s tests -v
```

The tests cover output validation, duplicate markers, scheduling boundaries, private upload request behavior, and caption timing. End-to-end upload tests require a real authorized channel and are intentionally not run automatically to avoid publishing test videos. A full preparation run needs an Ollama model, a working ComfyUI/checkpoint, API key, and the media executables.
