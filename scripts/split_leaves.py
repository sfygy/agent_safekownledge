"""Split the leakage-management PDF into design-compliant JSONL leaves."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.leaf_schema import validate_leaf_record
from app.leaf_splitter import leaf_field_order, split_pdf


DEFAULT_PDF = ROOT / "处理文件lng_kb" / "国家管网集团站场设备设施泄漏管理细则.pdf"
# LNG-121: keep the pre-move data path usable in an older checkout.
LEGACY_PDF = ROOT / "处理文件" / DEFAULT_PDF.name
if not DEFAULT_PDF.is_file() and LEGACY_PDF.is_file():
    DEFAULT_PDF = LEGACY_PDF
DEFAULT_OUTPUT_DIR = ROOT / "artifacts" / "phase2"


def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")))
            stream.write("\n")


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf", type=Path, default=DEFAULT_PDF)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    pdf_path = args.pdf if args.pdf.is_absolute() else ROOT / args.pdf
    output_dir = args.output_dir if args.output_dir.is_absolute() else ROOT / args.output_dir
    if not pdf_path.exists():
        raise SystemExit(f"PDF not found: {pdf_path}")

    leaves, review_rows, manifest = split_pdf(pdf_path)
    ordered_leaves = [leaf_field_order(leaf) for leaf in leaves]
    validation_errors = [
        error
        for line_number, leaf in enumerate(ordered_leaves, start=1)
        for error in validate_leaf_record(leaf, line_number=line_number)
    ]
    if validation_errors:
        raise SystemExit("\n".join(validation_errors))

    output_dir.mkdir(parents=True, exist_ok=True)
    leaves_path = output_dir / "leaves.jsonl"
    review_path = output_dir / "leaf_review.jsonl"
    manifest_path = output_dir / "leaf_manifest.json"
    validation_path = output_dir / "validation_report.json"
    _write_jsonl(leaves_path, ordered_leaves)
    _write_jsonl(review_path, review_rows)
    manifest["outputs"] = {
        "leaves_jsonl": str(leaves_path),
        "review_jsonl": str(review_path),
        "manifest_json": str(manifest_path),
        "validation_report": str(validation_path),
    }
    _write_json(manifest_path, manifest)

    print(json.dumps({"leaves": str(leaves_path), "review": str(review_path), "manifest": str(manifest_path), "counts": manifest["counts"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

