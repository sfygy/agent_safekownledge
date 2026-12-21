"""Gate D2 HTTP SSE probe for a server with the real knowledge executor."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.a2a.client import A2AClient, StreamResult, channel_message, iter_sse_frames  # noqa: E402

QUESTION = "什么是逸散性泄漏？"
DEFAULT_BASE = "http://127.0.0.1:8000"
# Answered Q&A rounds stay open for the next question in the same session.
CLOSING_STATE = "TASK_STATE_INPUT_REQUIRED"


def verify_sse_body(text: str) -> dict[str, Any]:
    received = StreamResult(None, None)
    errors = []
    artifacts = []
    progress = []
    try:
        for index, frame in enumerate(iter_sse_frames([text])):
            received.apply_frame(frame)
            if "artifactUpdate" in frame:
                artifacts.append(index)
            elif "statusUpdate" in frame:
                status = frame["statusUpdate"]["status"]
                message = status.get("message")
                if status["state"] == "TASK_STATE_WORKING" and message:
                    data = message["parts"][0]["data"]
                    blocks = data.get("blocks") if isinstance(data.get("blocks"), list) else []
                    inner = next(
                        (
                            block
                            for block in blocks
                            if isinstance(block, dict)
                            and block.get("type") == "inner"
                            and str(block.get("content") or "").strip()
                        ),
                        None,
                    )
                    text = str(data.get("text") or "").strip()
                    if data.get("schema") == "lng.station.channel.output/v1" and inner and text:
                        progress.append(index)
                    else:
                        errors.append(
                            "expected channel.output progress with text and nonempty inner block"
                        )
    except (ValueError, KeyError, TypeError) as exc:
        errors.append(str(exc))

    frames = received.frames
    opening = frames[0].get("task", {}) if frames else {}
    if opening.get("status", {}).get("state") != "TASK_STATE_WORKING":
        errors.append("missing opening WORKING Task with a Task ID and Context ID")
    if len(progress) < 2:
        errors.append("fewer than two WORKING status messages with channel.output inner blocks")
    if not artifacts or not progress or progress[0] >= artifacts[0]:
        errors.append("expected process text before a complete channel.output/v1 Artifact")
    closing = frames[-1].get("statusUpdate", {}) if frames else {}
    if closing.get("status", {}).get("state") != CLOSING_STATE:
        errors.append(f"missing closing {CLOSING_STATE} statusUpdate")
    return {
        "ok": not errors,
        "errors": errors,
        "task_id": received.task_id,
        "frame_count": len(frames),
        "progress_messages": len(progress),
        "task": received.task,
        "frames": frames,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=os.getenv("GATE_D2_BASE_URL") or DEFAULT_BASE, help="A2A 服务基址")
    parser.add_argument("--capture", type=Path, help="将原始 SSE 和解析帧写到指定文件")
    args = parser.parse_args(argv)
    base = args.base_url.rstrip("/")
    token = os.getenv("A2A_BEARER_TOKEN", "")
    try:
        with httpx.Client(base_url=base, timeout=180, trust_env=False) as http:
            client = A2AClient(token=token, http=http)
            message = channel_message(f"gate-d2-{uuid4()}", QUESTION, user_id="gate-d2")
            with client.open_stream(message) as response:
                response.raise_for_status()
                content_type = response.headers.get("content-type", "").partition(";")[0].strip().lower()
                if content_type != "text/event-stream":
                    raise ValueError("message:stream did not return text/event-stream")
                body = response.read().decode("utf-8")
            if token and token in body:
                raise ValueError("SSE response contained the Bearer token")
            report = verify_sse_body(body)
            task, frames = report.pop("task"), report.pop("frames")
            if report["ok"]:
                snapshot = client.get_task(report["task_id"], history_length=0).raise_for_status().json()
                if task != snapshot:
                    report["errors"].append("Get Task differs from the SSE state or Artifacts")
                    report["ok"] = False
            report.update(base_url=base, question=QUESTION, raw_sse_bytes=len(body.encode("utf-8")))
            if args.capture:
                args.capture.parent.mkdir(parents=True, exist_ok=True)
                args.capture.write_text(
                    json.dumps({**report, "raw_sse": body, "frames": frames}, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
    except (httpx.HTTPError, OSError, ValueError) as exc:
        report = {"ok": False, "errors": [str(exc)]}
    output = json.dumps(report, ensure_ascii=False, indent=2)
    print(output.replace(token, "[REDACTED]") if token else output)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
