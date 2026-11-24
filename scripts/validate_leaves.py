"""Validate the phase-two leaf JSONL contract and stable IDs."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.leaf_schema import validate_leaf_record


DEFAULT_JSONL = ROOT / "artifacts" / "phase2" / "leaves.jsonl"
DEFAULT_REPORT = ROOT / "artifacts" / "phase2" / "validation_report.json"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jsonl", type=Path, nargs="?", default=DEFAULT_JSONL)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    args = parser.parse_args()
    jsonl_path = args.jsonl if args.jsonl.is_absolute() else ROOT / args.jsonl
    report_path = args.report if args.report.is_absolute() else ROOT / args.report
    if not jsonl_path.exists():
        raise SystemExit(f"JSONL not found: {jsonl_path}")

    errors: list[str] = []
    records: list[dict[str, object]] = []
    leaf_ids: set[str] = set()
    locators: set[str] = set()
    with jsonl_path.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            if not line.strip():
                errors.append(f"line {line_number}: blank line")
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                errors.append(f"line {line_number}: invalid JSON: {exc}")
                continue
            if not isinstance(record, dict):
                errors.append(f"line {line_number}: record must be a JSON object")
                continue
            records.append(record)
            errors.extend(validate_leaf_record(record, line_number=line_number))
            leaf_id = record.get("leaf_id")
            if isinstance(leaf_id, str):
                if leaf_id in leaf_ids:
                    errors.append(f"line {line_number}: duplicate leaf_id {leaf_id}")
                leaf_ids.add(leaf_id)
            locator = record.get("locator")
            if isinstance(locator, str):
                if locator in locators:
                    errors.append(f"line {line_number}: duplicate locator {locator}")
                locators.add(locator)

    if errors:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(
                {"jsonl": str(jsonl_path), "status": "invalid", "errors": errors},
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        print("\n".join(errors), file=sys.stderr)
        return 1

    result = {
        "jsonl": str(jsonl_path),
        "line_count": len(records),
        "unique_leaf_id_count": len(leaf_ids),
        "unique_locator_count": len(locators),
        "counts_by_leaf_type": dict(Counter(record["leaf_type"] for record in records)),
        "counts_by_valid": dict(Counter(record["valid"] for record in records)),
        "status": "valid",
        "report": str(report_path),
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

