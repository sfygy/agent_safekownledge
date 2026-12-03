"""Gate G1.2 smoke: import minimal fixtures into eval stores (optional steps)."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SMOKE = ROOT / "artifacts" / "gate1_eval_smoke"


def _run(cmd: list[str], env: dict[str, str]) -> None:
    print("+", " ".join(cmd))
    subprocess.run(cmd, check=True, env=env, cwd=ROOT)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--skip-load",
        action="store_true",
        help="跳过 Kingbase/Milvus 导入（无密码或未建库时）",
    )
    parser.add_argument(
        "--skip-eval",
        action="store_true",
        help="跳过 run_retrieval_eval_mvp",
    )
    parser.add_argument(
        "--skip-isolation",
        action="store_true",
        help="跳过 verify_g1_2_isolation",
    )
    parser.add_argument(
        "--skip-production-snapshot",
        action="store_true",
        help="隔离验收不连生产库 I1",
    )
    args = parser.parse_args()

    if not os.getenv("KINGBASE_PASSWORD", "").strip():
        if not args.skip_load:
            print("未设 KINGBASE_PASSWORD，自动 --skip-load；请手动完成评测库导入后重跑。")
            args.skip_load = True

    env = os.environ.copy()
    env.setdefault("KINGBASE_DB", "lng_kb_eval")
    env.setdefault("MILVUS_COLLECTION", "clause_chunks_eval")

    py = sys.executable
    if not args.skip_load:
        _run(
            [
                py,
                str(ROOT / "scripts" / "load_kb_leaves.py"),
                "--jsonl",
                str(SMOKE / "smoke_leaves.jsonl"),
                "--manifest",
                str(SMOKE / "smoke_manifest.json"),
            ],
            env,
        )
        _run(
            [
                py,
                str(ROOT / "scripts" / "load_milvus_vectors.py"),
                "--jsonl",
                str(SMOKE / "smoke_leaves.jsonl"),
            ],
            env,
        )

    if not args.skip_isolation and not args.skip_load:
        _run(
            [
                py,
                str(ROOT / "scripts" / "verify_g1_2_isolation.py"),
                "--jsonl",
                str(SMOKE / "smoke_leaves.jsonl"),
                *(
                    ["--skip-production-snapshot"]
                    if args.skip_production_snapshot
                    else []
                ),
                "--report-json",
                str(ROOT / "artifacts" / "eval" / "g1_2_isolation_report.json"),
            ],
            env,
        )

    if not args.skip_eval:
        _run(
            [
                py,
                str(ROOT / "scripts" / "run_retrieval_eval_mvp.py"),
                "--jsonl",
                str(SMOKE / "smoke_leaves.jsonl"),
                "--manifest",
                str(SMOKE / "smoke_manifest.json"),
                "--questions",
                str(SMOKE / "smoke_questions.jsonl"),
                "--dataset-id",
                "gate1_smoke_v1",
                "--out",
                str(ROOT / "artifacts" / "eval" / "latest"),
            ],
            env,
        )
    print("G1.2 smoke pipeline 完成。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())