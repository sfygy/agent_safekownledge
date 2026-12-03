"""Gate D2: HTTP SSE against a running FastAPI instance (真实 /message:stream)."""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.test_l1_gate_d2_sse_http import (  # noqa: E402
    QUESTION,
    _artifact_schema,
    _event_order_summary,
    _frame_kind,
    _headers,
    _parse_sse,
    _payload,
    _progress_percent,
    _real_retrieval_available,
    _task_id_from_frame,
    _terminal_state,
    save_gate_d2_capture,
)

DEFAULT_BASE = "http://127.0.0.1:8000"
_LIVE_CAPTURE = ROOT / "artifacts" / "l1" / "gate_d2_sse_capture_live.json"


def verify_sse_body(text: str) -> dict[str, object]:
    frames = _parse_sse(text)
    artifact_schemas = [s for s in (_artifact_schema(f) for f in frames) if s]
    progress = [p for p in (_progress_percent(f) for f in frames) if p is not None]
    checks: list[str] = []
    errors: list[str] = []

    if not frames or _frame_kind(frames[0]) != "task":
        errors.append("missing opening task frame")
    else:
        task = frames[0]["task"]
        if not isinstance(task, dict) or task.get("status", {}).get("state") != "TASK_STATE_WORKING":
            errors.append("first task state is not WORKING")
        else:
            checks.append("task WORKING")

    task_id = _task_id_from_frame(frames[0]) if frames else None
    if task_id is None:
        errors.append("missing task id on opening frame")
    else:
        for index, frame in enumerate(frames[1:], start=1):
            frame_id = _task_id_from_frame(frame)
            if frame_id is not None and frame_id != task_id:
                errors.append(f"task id mismatch at frame {index}")

    if "lng.local.task_path/v0" not in artifact_schemas:
        errors.append("missing task_path artifact")
    else:
        checks.append("task_path")

    if artifact_schemas.count("lng.local.task_progress/v0") < 2:
        errors.append("fewer than 2 progress artifacts")
    else:
        checks.append("progress>=2")

    if "lng.station.worker.output/v1" not in artifact_schemas:
        errors.append("missing worker artifact")
    else:
        checks.append("worker output")

    if "lng.local.task_path/v0" in artifact_schemas and "lng.station.worker.output/v1" in artifact_schemas:
        if artifact_schemas.index("lng.local.task_path/v0") >= artifact_schemas.index(
            "lng.station.worker.output/v1"
        ):
            errors.append("task_path not before worker in SSE order")

    if len(progress) >= 2 and any(a > b for a, b in zip(progress, progress[1:])):
        errors.append("progress percent not monotonic")

    if _frame_kind(frames[-1]) != "statusUpdate":
        errors.append("last frame is not statusUpdate")
    elif _terminal_state(frames[-1]) != "TASK_STATE_COMPLETED":
        errors.append("terminal statusUpdate is not TASK_STATE_COMPLETED")
    else:
        checks.append("statusUpdate COMPLETED")

    worker_indices = [i for i, frame in enumerate(frames) if _artifact_schema(frame) == "lng.station.worker.output/v1"]
    if worker_indices and worker_indices[-1] >= len(frames) - 1:
        errors.append("worker artifact must appear before final statusUpdate")

    return {
        "ok": not errors,
        "checks": checks,
        "errors": errors,
        "task_id": task_id,
        "frame_count": len(frames),
        "event_order": _event_order_summary(frames),
        "artifact_schemas": artifact_schemas,
        "progress_percents": progress,
        "question": QUESTION,
    }


def main() -> int:
    reason = _real_retrieval_available()
    if reason:
        print(json.dumps({"error": "retrieval_unavailable", "detail": reason}, ensure_ascii=False))
        return 2

    base = os.getenv("GATE_D2_BASE_URL", DEFAULT_BASE).rstrip("/")
    url = f"{base}/message:stream"
    body = json.dumps(_payload(), ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(url, data=body, method="POST", headers=_headers())

    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            text = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        print(json.dumps({"error": "http_error", "url": url, "status": exc.code, "detail": detail}, ensure_ascii=False))
        return 1
    except urllib.error.URLError as exc:
        print(
            json.dumps(
                {
                    "error": "connect_failed",
                    "url": url,
                    "detail": str(exc.reason),
                    "hint": "请先启动 uvicorn app.main:app --host 127.0.0.1 --port 8000",
                },
                ensure_ascii=False,
            )
        )
        return 1

    frames = _parse_sse(text)
    report = verify_sse_body(text)
    report["base_url"] = base
    report["raw_sse_bytes"] = len(text.encode("utf-8"))
    _LIVE_CAPTURE.parent.mkdir(parents=True, exist_ok=True)
    _LIVE_CAPTURE.write_text(
        json.dumps(
            {
                "transport": "http_live",
                "base_url": base,
                "question": QUESTION,
                "task_id": report.get("task_id"),
                "frame_count": report.get("frame_count"),
                "event_order": report.get("event_order"),
                "raw_sse": text,
                "frames": frames,
                "verification": {k: report[k] for k in ("ok", "checks", "errors")},
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    save_gate_d2_capture(raw_sse=text, frames=frames, transport="http_live", base_url=base)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())