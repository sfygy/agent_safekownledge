"""Run the isolated evaluation import, checks, and Top-5 retrieval report."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SMOKE = ROOT / "artifacts" / "gate1_eval_smoke"
DEFAULT_JSONL = SMOKE / "smoke_leaves.jsonl"
DEFAULT_MANIFEST = SMOKE / "smoke_manifest.json"
DEFAULT_QUESTIONS = SMOKE / "smoke_questions.jsonl"
DEFAULT_OUT = ROOT / "artifacts" / "eval" / "latest"
DEFAULT_ISOLATION_REPORT = ROOT / "artifacts" / "eval" / "g1_2_isolation_report.json"


def _resolve(path: Path) -> Path:
    return path if path.is_absolute() else ROOT / path


def _run(
    cmd: list[str],
    env: dict[str, str],
    *,
    allow_incomplete: bool = False,
) -> subprocess.CompletedProcess[str]:
    print("+", " ".join(cmd))
    completed = subprocess.run(cmd, check=False, env=env, cwd=ROOT, text=True)
    if completed.returncode and not allow_incomplete:
        raise subprocess.CalledProcessError(completed.returncode, cmd)
    return completed


def _validate_isolation_report(path: Path, *, allow_incomplete: bool) -> None:
    if not path.is_file():
        raise SystemExit(f"隔离报告不存在: {path}")
    report = json.loads(path.read_text(encoding="utf-8"))
    checks = report.get("checks")
    if not isinstance(checks, dict):
        raise SystemExit("隔离报告缺少 checks")

    failed: list[str] = []
    for name, check in checks.items():
        if not isinstance(check, dict):
            failed.append(str(name))
            continue
        if "ok" not in check and "skipped" not in check:
            continue
        if check.get("skipped") and allow_incomplete:
            continue
        if not check.get("ok"):
            failed.append(str(name))
    if failed:
        raise SystemExit(f"隔离检查未通过: {', '.join(failed)}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jsonl", type=Path, default=DEFAULT_JSONL, help="审核通过的叶子 JSONL")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST, help="与 JSONL 对应的 manifest JSON")
    parser.add_argument("--questions", type=Path, default=DEFAULT_QUESTIONS, help="问题 JSONL 或 Excel")
    parser.add_argument("--dataset-id", default="gate1_smoke_v1", help="评测批次标识")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="评测输出目录")
    parser.add_argument(
        "--baseline-jsonl",
        type=Path,
        default=ROOT / "artifacts" / "phase2" / "leaves.jsonl",
        help="用于 leaf_id 重叠告警的 baseline JSONL",
    )
    parser.add_argument(
        "--isolation-report",
        type=Path,
        default=DEFAULT_ISOLATION_REPORT,
        help="隔离检查报告路径",
    )
    parser.add_argument(
        "--skip-load",
        action="store_true",
        help="跳过 Kingbase/Milvus 导入，复用已导入的评测数据",
    )
    parser.add_argument("--skip-eval", action="store_true", help="跳过真实检索评测")
    parser.add_argument("--skip-isolation", action="store_true", help="跳过隔离检查")
    parser.add_argument(
        "--skip-production-snapshot",
        action="store_true",
        help="隔离验收不连生产库 I1，报告会标记为 incomplete",
    )
    args = parser.parse_args()

    jsonl_path = _resolve(args.jsonl)
    manifest_path = _resolve(args.manifest)
    questions_path = _resolve(args.questions)
    out_path = _resolve(args.out)
    baseline_path = _resolve(args.baseline_jsonl)
    isolation_report = _resolve(args.isolation_report)

    if not os.getenv("OPENGAUSS_PASSWORD", "").strip() and not args.skip_load:
        raise SystemExit(
            "未设 OPENGAUSS_PASSWORD。请设置密码运行完整烟测，或显式使用 --skip-load 复用已导入的评测库。"
        )

    env = os.environ.copy()
    env.setdefault("OPENGAUSS_DB", "lng_kb_eval")
    env.setdefault("MILVUS_COLLECTION", "clause_chunks_eval")
    py = sys.executable

    if not args.skip_load:
        _run(
            [
                py,
                str(ROOT / "scripts" / "load_kb_leaves.py"),
                "--jsonl",
                str(jsonl_path),
                "--manifest",
                str(manifest_path),
            ],
            env,
        )
        _run(
            [
                py,
                str(ROOT / "scripts" / "load_milvus_vectors.py"),
                "--jsonl",
                str(jsonl_path),
            ],
            env,
        )

    if not args.skip_isolation:
        verify_cmd = [
            py,
            str(ROOT / "scripts" / "verify_g1_2_isolation.py"),
            "--jsonl",
            str(jsonl_path),
            "--report-json",
            str(isolation_report),
        ]
        if args.skip_production_snapshot:
            verify_cmd.append("--skip-production-snapshot")
        completed = _run(
            verify_cmd,
            env,
            allow_incomplete=args.skip_production_snapshot,
        )
        allowed_codes = {0, 2} if args.skip_production_snapshot else {0}
        if completed.returncode not in allowed_codes:
            raise subprocess.CalledProcessError(completed.returncode, verify_cmd)
        _validate_isolation_report(
            isolation_report,
            allow_incomplete=args.skip_production_snapshot,
        )

    if not args.skip_eval:
        _run(
            [
                py,
                str(ROOT / "scripts" / "run_retrieval_eval_mvp.py"),
                "--jsonl",
                str(jsonl_path),
                "--manifest",
                str(manifest_path),
                "--questions",
                str(questions_path),
                "--dataset-id",
                args.dataset_id,
                "--baseline-jsonl",
                str(baseline_path),
                "--out",
                str(out_path),
            ],
            env,
        )

    print("G1.2 smoke pipeline 完成。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
