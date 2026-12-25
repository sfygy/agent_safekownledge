"""Validate project inputs and write a safe phase-one manifest."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import fitz
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import load_settings


DESIGN_DIR = ROOT / "docs" / "architecture"
TEMPLATE_DIR = ROOT / "docs" / "00_输入" / "上游资料"
SOURCE_PDF = ROOT / "处理文件lng_kb" / "国家管网集团站场设备设施泄漏管理细则.pdf"
# A checkout of the docs-only change still carries the original data path.
LEGACY_SOURCE_PDF = ROOT / "处理文件" / SOURCE_PDF.name
if not SOURCE_PDF.is_file() and LEGACY_SOURCE_PDF.is_file():
    SOURCE_PDF = LEGACY_SOURCE_PDF
ARTIFACT_DIR = ROOT / "artifacts" / "phase1"


REQUIRED_FILES = {
    "security_agent_design": DESIGN_DIR / "安全经验知识库智能体设计.md",
    "langgraph_design": TEMPLATE_DIR / "LangGraph主图设计.md",
    # V1.4 已失效，仅核验历史输入包完整性。
    "platform_architecture": TEMPLATE_DIR / "智能LNG接收站智能化平台技术架构_V1.4.pptx",
    "question_examples": TEMPLATE_DIR / "LNG接收站问答问题类型示例.xlsx",
    "knowledge_template": TEMPLATE_DIR / "LNG接收站知识库资料整理模板.xlsx",
    "weagent_plugin_design": DESIGN_DIR / "WeAgent自定义插件编写说明.md",
    "source_pdf": SOURCE_PDF,
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def inspect_pdf(path: Path) -> dict[str, object]:
    document = fitz.open(path)
    text = "\n".join(page.get_text() for page in document)
    article_markers = re.findall(r"第[一二三四五六七八九十百]+条", text)
    return {
        "pages": document.page_count,
        "text_characters": len(text),
        "article_markers": len(article_markers),
        "has_text_layer": bool(text.strip()),
    }


def inspect_workbook(path: Path) -> dict[str, object]:
    workbook = load_workbook(path, read_only=True, data_only=True)
    sheets = []
    for worksheet in workbook.worksheets:
        sheets.append(
            {
                "name": worksheet.title,
                "rows": worksheet.max_row,
                "columns": worksheet.max_column,
            }
        )
    return {"sheets": sheets}


def main() -> int:
    missing = [name for name, path in REQUIRED_FILES.items() if not path.is_file()]
    if missing:
        raise SystemExit(f"Missing required inputs: {', '.join(missing)}")

    settings = load_settings(ROOT)
    files = {}
    for name, path in REQUIRED_FILES.items():
        item: dict[str, object] = {
            "path": str(path.relative_to(ROOT)),
            "bytes": path.stat().st_size,
            "sha256": sha256(path),
        }
        if path.suffix.lower() == ".pdf":
            item["pdf"] = inspect_pdf(path)
        if path.suffix.lower() == ".xlsx":
            item["workbook"] = inspect_workbook(path)
        files[name] = item

    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "phase": "phase1",
        "settings": {
            "app_env": settings.app_env,
            "llm_base_url": settings.llm_base_url,
            "llm_model": settings.llm_model,
            "llm_api_key_configured": bool(settings.llm_api_key),
            "bge_model_path": settings.bge_model_path,
            "bge_model_exists": settings.embedding_configured,
            "opengauss_url": settings.opengauss_url,
            "milvus_uri": settings.milvus_uri,
        },
        "files": files,
    }

    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    output = ARTIFACT_DIR / "input_manifest.json"
    output.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(output)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
