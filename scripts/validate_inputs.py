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


INPUT_DIR = ROOT / "00输入"
PROCESS_DIR = ROOT / "处理文件"
ARTIFACT_DIR = ROOT / "artifacts" / "phase1"


REQUIRED_FILES = {
    "security_agent_design": INPUT_DIR / "安全经验知识库智能体设计.md",
    "langgraph_design": INPUT_DIR / "LangGraph主图设计.md",
    "platform_architecture": INPUT_DIR / "智能LNG接收站智能化平台技术架构_V1.4.pptx",
    "question_examples": INPUT_DIR / "LNG接收站问答问题类型示例.xlsx",
    "knowledge_template": INPUT_DIR / "LNG接收站知识库资料整理模板.xlsx",
    "weagent_plugin_design": INPUT_DIR / "WeAgent自定义插件编写说明.md",
    "source_pdf": PROCESS_DIR / "国家管网集团站场设备设施泄漏管理细则.pdf",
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
    missing = [name for name, path in REQUIRED_FILES.items() if not path.exists()]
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
            "kingbase_url": settings.kingbase_url,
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
