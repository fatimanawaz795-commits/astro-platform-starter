from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from .config import PROJECT_ROOT, get_settings
from .pipeline import prepare, publish, render_report, upload_private_test
from .youtube import authorize_locally


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="shorts", description="Local-first YouTube Shorts pipeline")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("auth", help="Authorize the existing YouTube channel on this machine")

    prepare_cmd = commands.add_parser("prepare", help="Research, write, narrate, and render videos")
    prepare_cmd.add_argument("--count", type=int, default=3)
    prepare_cmd.add_argument("--run-id", default=os.getenv("GITHUB_RUN_ID", "local"))
    prepare_cmd.add_argument("--output", type=Path, default=PROJECT_ROOT / "outbox")

    publish_cmd = commands.add_parser("publish", help="Schedule videos after explicit approval")
    publish_cmd.add_argument("--manifest", type=Path, default=PROJECT_ROOT / "outbox" / "manifest.json")
    publish_cmd.add_argument("--report", type=Path, default=PROJECT_ROOT / "outbox" / "publish-report.json")
    publish_cmd.add_argument(
        "--approve",
        action="store_true",
        help="Required acknowledgement: the rendered artifact was reviewed and publishing is approved.",
    )

    test_upload_cmd = commands.add_parser(
        "upload-private-test",
        help="Upload one prepared Short as private and verify its privacy via YouTube API",
    )
    test_upload_cmd.add_argument(
        "--manifest", type=Path, default=PROJECT_ROOT / "outbox" / "manifest.json"
    )
    test_upload_cmd.add_argument("--slot", type=int, default=1)
    test_upload_cmd.add_argument(
        "--confirm-private",
        action="store_true",
        help="Confirm this test upload remains private and will not be scheduled publicly.",
    )

    report_cmd = commands.add_parser("report", help="Print recent analytics for the latest uploaded videos")
    report_cmd.add_argument("--manifest", type=Path, default=PROJECT_ROOT / "outbox" / "publish-report.json")
    return parser


def main() -> int:
    args = _parser().parse_args()
    if args.command == "auth":
        settings = get_settings(require_research=False)
        authorize_locally(settings)
        return 0
    if args.command == "prepare":
        settings = get_settings()
        manifest = prepare(settings, args.count, str(args.run_id), args.output.resolve())
        print(f"Prepared {args.count} video(s). Inspect them and the manifest at {manifest}.")
        return 0
    if args.command == "publish":
        if not args.approve:
            raise SystemExit("Refusing to publish: pass --approve only after reviewing the prepared videos.")
        settings = get_settings(require_research=False)
        result = publish(settings, args.manifest.resolve())
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        markdown = render_report(result)
        print(markdown, end="")
        summary = os.getenv("GITHUB_STEP_SUMMARY")
        if summary:
            with Path(summary).open("a", encoding="utf-8") as output:
                output.write(markdown)
        if result["failures"]:
            return 1
        return 0
    if args.command == "upload-private-test":
        if not args.confirm_private:
            raise SystemExit(
                "Refusing to upload: pass --confirm-private to upload a single video as private."
            )
        settings = get_settings(require_research=False)
        result = upload_private_test(settings, args.manifest.resolve(), args.slot)
        print(
            f"Verified by YouTube API: {result['title']} "
            f"(https://youtu.be/{result['video_id']}) is {result['privacy_status']}."
        )
        return 0
    if args.command == "report":
        if not args.manifest.is_file():
            raise SystemExit(f"Report not found: {args.manifest}")
        report = json.loads(args.manifest.read_text(encoding="utf-8"))
        print(render_report(report), end="")
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
