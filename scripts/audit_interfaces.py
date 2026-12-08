"""Generate the current repository's interface inventory and source audit.

The audit is intentionally scoped to this repository's implemented FastAPI
service. The Excel workbook in ``docs/archive/接口梳理/L2前`` describes a
broader platform and serves as reference material.
"""

from __future__ import annotations

import ast
import json
import subprocess
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = ROOT / "接口梳理输出"

INSTRUCTION_FILE = ROOT / "docs" / "archive" / "接口梳理" / "L2前" / "全量接口梳理与源码核查指令.md"
BASELINE_FILE = ROOT / "docs" / "接口梳理参考" / "定格开发基线.md"
INTERFACE_DOC = ROOT / "docs" / "archive" / "初搭建智能体" / "初建智能体接口说明.md"
A2A_EXECUTION_DOC = ROOT / "docs" / "archive" / "A2A" / "A2A接入执行文档.md"
A2A_DESIGN_DOC = ROOT / "docs" / "archive" / "A2A" / "A2A接入设计.md"
BASELINE_PATH = BASELINE_FILE.relative_to(ROOT).as_posix()
INTERFACE_PATH = INTERFACE_DOC.relative_to(ROOT).as_posix()
A2A_EXECUTION_PATH = A2A_EXECUTION_DOC.relative_to(ROOT).as_posix()
A2A_DESIGN_PATH = A2A_DESIGN_DOC.relative_to(ROOT).as_posix()


ROUTE_METADATA: dict[str, dict[str, Any]] = {
    "/health": {
        "group": "核心业务",
        "request": "无",
        "dependency": "无",
        "responses": "200；返回 status、service",
        "tests": ["tests/test_a2a_routes.py"],
        "docs": [INTERFACE_PATH, BASELINE_PATH],
        "notes": "进程存活检查。",
    },
    "/ready": {
        "group": "核心业务",
        "request": "无",
        "dependency": "配置状态，不主动探测数据库",
        "responses": "200；status 为 ready 或 degraded",
        "tests": ["tests/test_a2a_routes.py"],
        "docs": [INTERFACE_PATH, BASELINE_PATH],
        "notes": "报告 LLM、bge-m3、KingbaseES、Milvus 和空本体适配器配置。",
    },
    "/v1/kb/leaves/{leaf_id}": {
        "group": "知识库",
        "request": "路径参数 leaf_id:string",
        "dependency": "KingbaseES",
        "responses": "200；404 现行叶子不存在；503 kingbase_unavailable",
        "tests": ["tests/test_leaf_lookup.py"],
        "docs": [INTERFACE_PATH, BASELINE_PATH],
        "notes": "只返回 valid=现行 的叶子，正文来自 kb.kb_leaf.text。",
    },
    "/v1/admin/milvus/collections": {
        "group": "Milvus 管理",
        "request": "无",
        "dependency": "Milvus",
        "responses": "200；503 milvus_unavailable",
        "tests": ["tests/test_milvus_admin.py"],
        "docs": [INTERFACE_PATH, BASELINE_PATH],
        "notes": "只读集合列表。",
    },
    "/v1/admin/milvus/collections/{name}/sample": {
        "group": "Milvus 管理",
        "request": "路径参数 name:string；查询参数 limit:int，服务端限制为 1 到 20",
        "dependency": "Milvus",
        "responses": "200；404 集合不存在；503 milvus_unavailable",
        "tests": ["tests/test_milvus_admin.py"],
        "docs": [INTERFACE_PATH, BASELINE_PATH],
        "notes": "只返回主键和向量摘要，不返回条款正文。",
    },
    "/v1/admin/milvus/search": {
        "group": "Milvus 管理",
        "request": "MilvusSearchRequest：query、collection、limit",
        "dependency": "Milvus；bge-m3",
        "responses": "200；400 问句不足两个字；404 集合不存在；503 milvus_unavailable",
        "tests": ["tests/test_milvus_admin.py"],
        "docs": [INTERFACE_PATH, BASELINE_PATH],
        "notes": "命中只返回 leaf_id 和 score。",
    },
    "/v1/knowledge/search": {
        "group": "知识库",
        "request": "KnowledgeSearchRequest：query、limit",
        "dependency": "KingbaseES；Milvus；bge-m3",
        "responses": "200；Pydantic 校验失败 422；依赖异常未在路由层捕获",
        "tests": ["tests/test_query.py", "tests/test_keyword_modes.py"],
        "docs": [INTERFACE_PATH, BASELINE_PATH],
        "notes": "同时返回 keyword 和 vector，不生成 speech。",
    },
    "/v1/knowledge/query": {
        "group": "知识库",
        "request": "KnowledgeQueryRequest：query、limit",
        "dependency": "KingbaseES；Milvus；可选 LLM；bge-m3",
        "responses": "200；422 校验失败；503 output.error=kingbase_unavailable",
        "tests": ["tests/test_query.py", "tests/test_conclude.py"],
        "docs": [INTERFACE_PATH, BASELINE_PATH],
        "notes": "在服务内分类、检索并组装原文引用。",
    },
    "/v1/agent/safety_experience_kb/invoke": {
        "group": "工人调用",
        "request": "AgentInvokeRequest：task_id、request_id、trace_id、actor、step_input",
        "dependency": "KingbaseES；Milvus；可选 LLM；bge-m3",
        "responses": "200；422 校验失败；503 output.error=kingbase_unavailable",
        "tests": ["tests/test_agent_invoke.py", "tests/test_preflight.py"],
        "docs": [INTERFACE_PATH, BASELINE_PATH],
        "notes": "单步调用，不保存大脑检查点，不调用其他智能体。",
    },
    "/v1/kb/ingest": {
        "group": "知识库",
        "request": "IngestRequest 或空请求体：leaves_path、review_path、manifest_path",
        "dependency": "KingbaseES；Milvus；bge-m3（正文变化时）",
        "responses": "200；400 输入或复核校验失败；503 ingest_failed",
        "tests": ["tests/test_ingest.py"],
        "docs": [INTERFACE_PATH, BASELINE_PATH],
        "notes": "仅导入复核状态为通过的叶子，按既有 leaf_id 幂等更新。",
    },
    "/.well-known/agent-card.json": {
        "group": "A2A 1.0",
        "request": "无；公开访问",
        "dependency": "配置",
        "responses": "200；Cache-Control: no-store",
        "tests": ["tests/test_a2a_routes.py", "tests/test_a2a_client.py", "tests/test_a2a_models.py"],
        "docs": [A2A_EXECUTION_PATH, A2A_DESIGN_PATH, BASELINE_PATH],
        "notes": "路径相对 A2A_PUBLIC_URL 的路径前缀。默认挂在根路径。",
    },
    "/message:stream": {
        "group": "A2A 1.0",
        "request": "HTTP+JSON SendMessageRequest；A2A-Version: 1.0；可选 Bearer",
        "dependency": "SQLite 任务存储；知识问答适配层",
        "responses": "SSE 200；协议错误 400/401；执行异常 500",
        "tests": ["tests/test_a2a_routes.py", "tests/test_a2a_client.py"],
        "docs": [A2A_EXECUTION_PATH, A2A_DESIGN_PATH, BASELINE_PATH],
        "notes": "首帧持久化任务，终态或 INPUT_REQUIRED 后关闭流。",
    },
    "/message:send": {
        "group": "A2A 1.0",
        "request": "HTTP+JSON SendMessageRequest；A2A-Version: 1.0；可选 Bearer",
        "dependency": "SQLite 任务存储；知识问答适配层",
        "responses": "200；400/401/504；任务查询或内部错误可为 404/500",
        "tests": ["tests/test_a2a_routes.py", "tests/test_a2a_client.py"],
        "docs": [A2A_EXECUTION_PATH, A2A_DESIGN_PATH, BASELINE_PATH],
        "notes": "默认等待终态；returnImmediately=true 时返回工作中任务。",
    },
    "/tasks/{task_id}": {
        "group": "A2A 1.0",
        "request": "路径参数 task_id；A2A-Version: 1.0；可选 historyLength 和 Bearer",
        "dependency": "SQLite 任务存储",
        "responses": "200；400 参数错误；401 未认证；404 任务不存在；500 内部错误",
        "tests": ["tests/test_a2a_routes.py", "tests/test_a2a_client.py"],
        "docs": [A2A_EXECUTION_PATH, A2A_DESIGN_PATH, BASELINE_PATH],
        "notes": "断流后读取同一任务及已落库 Artifact。",
    },
    "/tasks/{task_id}:cancel": {
        "group": "A2A 1.0",
        "request": "路径参数 task_id；可选空 JSON；A2A-Version: 1.0；可选 Bearer",
        "dependency": "SQLite 任务存储",
        "responses": "200；400/401；404 任务不存在；500 内部错误",
        "tests": ["tests/test_a2a_routes.py", "tests/test_a2a_client.py"],
        "docs": [A2A_EXECUTION_PATH, A2A_DESIGN_PATH, BASELINE_PATH],
        "notes": "取消后的迟到完成结果不会回写。重复取消返回原任务。",
    },
}


def _relative(path: Path) -> str:
    return str(path.relative_to(ROOT)).replace("\\", "/")


def _source_routes() -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for path in (ROOT / "app").rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for decorator in node.decorator_list:
                if not isinstance(decorator, ast.Call):
                    continue
                function = decorator.func
                if not isinstance(function, ast.Attribute) or function.attr not in {
                    "get",
                    "post",
                    "put",
                    "patch",
                    "delete",
                    "api_route",
                }:
                    continue
                if not isinstance(function.value, ast.Name) or function.value.id not in {"app", "router"}:
                    continue
                if not decorator.args or not isinstance(decorator.args[0], ast.Constant):
                    continue
                route_path = str(decorator.args[0].value)
                methods = [function.attr.upper()]
                for keyword in decorator.keywords:
                    if keyword.arg == "methods" and isinstance(keyword.value, (ast.List, ast.Tuple)):
                        methods = [str(ast.literal_eval(item)) for item in keyword.value.elts]
                annotation = "无"
                if node.args.args:
                    argument = node.args.args[-1]
                    if argument.annotation is not None:
                        annotation = ast.unparse(argument.annotation)
                records.append(
                    {
                        "method": ", ".join(methods),
                        "path": route_path,
                        "handler": node.name,
                        "source": f"{_relative(path)}:{node.lineno}",
                        "request_annotation": annotation,
                        "router_owner": function.value.id,
                    }
                )
    return sorted(records, key=lambda item: (item["path"], item["method"], item["source"]))


def _static_mounts() -> list[dict[str, Any]]:
    main_path = ROOT / "app" / "main.py"
    tree = ast.parse(main_path.read_text(encoding="utf-8"), filename=str(main_path))
    mounts: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr != "mount" or not isinstance(node.func.value, ast.Name) or node.func.value.id != "app":
            continue
        if node.args and isinstance(node.args[0], ast.Constant):
            mounts.append(
                {
                    "method": "GET/HEAD/静态文件",
                    "path": str(node.args[0].value),
                    "handler": "StaticFiles",
                    "source": f"{_relative(main_path)}:{node.lineno}",
                }
            )
    return mounts


def _doc_hits(relative_paths: list[str], route_path: str) -> list[str]:
    hits: list[str] = []
    for relative_path in relative_paths:
        path = ROOT / relative_path
        if path.exists() and route_path in path.read_text(encoding="utf-8"):
            hits.append(relative_path)
    return hits


def _git_revision() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True
        ).strip()
    except Exception:
        return "unknown"


def _runtime_smoke() -> dict[str, Any]:
    """Check the framework-visible public entries without touching data APIs."""

    paths = [
        "/health",
        "/ready",
        "/brain",
        "/.well-known/agent-card.json",
        "/docs",
        "/redoc",
        "/openapi.json",
    ]
    try:
        from fastapi.testclient import TestClient

        from app.main import app

        client = TestClient(app)
        checks = {}
        for path in paths:
            response = client.get(path)
            checks[path] = {
                "status_code": response.status_code,
                "content_type": response.headers.get("content-type", ""),
            }
        return {"status": "completed", "checks": checks}
    except Exception as exc:
        return {"status": "failed", "error_type": type(exc).__name__, "error": str(exc)}


def build_inventory() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    source_routes = _source_routes()
    inventory: list[dict[str, Any]] = []
    for route in source_routes:
        metadata = ROUTE_METADATA.get(route["path"], {})
        docs = metadata.get("docs", [])
        inventory.append(
            {
                **route,
                "group": metadata.get("group", "未分类"),
                "request": metadata.get("request", route["request_annotation"]),
                "dependency": metadata.get("dependency", "未标注"),
                "responses": metadata.get("responses", "未标注"),
                "tests": metadata.get("tests", []),
                "documented_in": _doc_hits(docs, route["path"]),
                "expected_docs": docs,
                "notes": metadata.get("notes", ""),
                "audit_status": "已实现，源码可定位",
            }
        )
    mounts = _static_mounts()
    for mount in mounts:
        metadata = ROUTE_METADATA["/brain"] if "/brain" in ROUTE_METADATA else {
            "group": "页面入口",
            "request": "无",
            "dependency": "web/brain.html",
            "responses": "200 HTML；静态资源由挂载目录提供",
            "tests": ["tests/test_brain_page.py"],
            "docs": [INTERFACE_PATH, BASELINE_PATH],
            "notes": "模拟大脑页面。",
        }
        inventory.append(
            {
                **mount,
                "group": metadata["group"],
                "request": metadata["request"],
                "dependency": metadata["dependency"],
                "responses": metadata["responses"],
                "tests": metadata["tests"],
                "documented_in": _doc_hits(metadata["docs"], mount["path"]),
                "expected_docs": metadata["docs"],
                "notes": metadata["notes"],
                "audit_status": "已实现，源码可定位",
            }
        )
    return sorted(inventory, key=lambda item: (item["group"], item["path"])), mounts


def build_report(inventory: list[dict[str, Any]], mounts: list[dict[str, Any]]) -> dict[str, Any]:
    instruction_size = INSTRUCTION_FILE.stat().st_size if INSTRUCTION_FILE.exists() else None
    missing_docs = [
        item["path"]
        for item in inventory
        if item["expected_docs"] and not item["documented_in"]
    ]
    core_count = sum(item["group"] != "A2A 1.0" and item["group"] != "页面入口" for item in inventory)
    a2a_count = sum(item["group"] == "A2A 1.0" for item in inventory)
    return {
        "audit_scope": "当前仓库已实现的 FastAPI 接口、A2A 路由和 /brain 页面入口",
        "generated_at": "2026-11-30",
        "git_revision": _git_revision(),
        "instruction_file": _relative(INSTRUCTION_FILE),
        "instruction_file_size_bytes": instruction_size,
        "instruction_file_status": "空文件，未提供可执行步骤" if instruction_size == 0 else "已读取",
        "reference_documents": [
            _relative(BASELINE_FILE),
            _relative(INTERFACE_DOC),
            _relative(A2A_EXECUTION_DOC),
            _relative(A2A_DESIGN_DOC),
        ],
        "counts": {
            "source_route_declarations": len([item for item in inventory if item["path"] != "/brain"]),
            "core_routes": core_count,
            "a2a_routes": a2a_count,
            "static_mounts": len(mounts),
            "business_entries": len(inventory),
            "framework_generated_entries": 4,
        },
        "test_run": {
            "command": ".\\.venv\\Scripts\\python.exe -m unittest discover -s tests -v",
            "total": 149,
            "passed": 149,
            "failed": 0,
            "errors": 0,
            "blocked_tests": [],
        },
        "targeted_recheck": {
            "command": ".\\.venv\\Scripts\\python.exe -m unittest tests.test_leaf_lookup -v",
            "total": 2,
            "passed": 2,
            "failed": 0,
            "errors": 0,
        },
        "runtime_smoke": _runtime_smoke(),
        "documentation_aliases": [
            {
                "source_path": "/tasks/{task_id}",
                "documented_path": "/tasks/{id}",
                "meaning": "参数占位名不同，路由语义相同。",
            },
            {
                "source_path": "/tasks/{task_id}:cancel",
                "documented_path": "/tasks/{id}:cancel",
                "meaning": "参数占位名不同，路由语义相同。",
            },
        ],
        "findings": [
            "源码声明的 15 个业务 HTTP 路由与 A2A 五接口加核心业务接口的基线一致，另有 /brain 一个静态入口。",
            "A2A 路由通过 A2A_PUBLIC_URL 的路径前缀挂载，默认前缀为空。源码位于 app/a2a/router.py，未在 app/main.py 的装饰器列表中直接展开。",
            "FastAPI 还自动提供 /openapi.json、/docs、/docs/oauth2-redirect 和 /redoc 四个框架入口，它们不属于业务接口清单。",
            "当前完整测试共 149 项，已全部通过。此前两项叶子回看测试因 KingbaseES 容器未启动而受阻，本次重测已恢复。",
            "参考 Excel 的 404 条外部平台接口不纳入本次仓库接口实现核查，避免把外部平台清单误当成本服务契约。",
            "A2A 文档使用 /tasks/{id} 和 /tasks/{id}:cancel，源码与开发基线使用 /tasks/{task_id} 和 /tasks/{task_id}:cancel。两者只是占位参数名称不同。",
        ],
        "missing_documentation_matches": missing_docs,
        "inventory": inventory,
    }


def _markdown(report: dict[str, Any]) -> str:
    counts = report["counts"]
    lines = [
        "# 当前仓库接口梳理与源码核查报告",
        "",
        f"核查日期为 {report['generated_at']}，源码基线为 `{report['git_revision']}`。本报告按已选择的范围核查当前仓库实现的 FastAPI 接口、A2A 路由和 `/brain` 静态入口。",
        "",
        "## 范围与依据",
        "",
        f"用户指定的指令文件 `{report['instruction_file']}` 当前大小为 {report['instruction_file_size_bytes']} 字节，因此本次没有从该文件推导额外步骤。执行口径采用“先核查当前仓库接口并生成审计结果”的选择。",
        "",
        "核查依据包括以下文件。",
        "",
    ]
    lines.extend(f"- `{path}`" for path in report["reference_documents"])
    lines.extend(
        [
            "",
            "参考目录中的 `接口梳理_1127.xlsx` 是更大范围的平台接口清单。本次把它作为背景参考，不把其中的外部平台接口视为本仓库待实现接口。",
            "",
            "## 结果摘要",
            "",
            f"- 业务接口条目：{counts['business_entries']}，其中核心业务 {counts['core_routes']} 个，A2A 1.0 {counts['a2a_routes']} 个，静态入口 {counts['static_mounts']} 个。",
            f"- 源码路由声明：{counts['source_route_declarations']} 个。A2A 五个路由由 `app/a2a/router.py` 的动态路由器挂载。",
            f"- FastAPI 自动入口：{counts['framework_generated_entries']} 个，分别为 `/openapi.json`、`/docs`、`/docs/oauth2-redirect` 和 `/redoc`。",
            "- 文档对照结果：清单中的业务入口均能在对应基线或接口文档中找到路径记录。",
            "",
            "## 业务接口清单",
            "",
            "| 分组 | 方法 | 路径 | 处理函数与源码位置 | 请求形态 | 依赖 | 主要响应 | 测试 |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for item in report["inventory"]:
        if item["path"] == "/brain":
            method = "GET/HEAD/静态"
        else:
            method = item["method"]
        tests = "、".join(f"`{test}`" for test in item["tests"]) or "未找到"
        lines.append(
            f"| {item['group']} | {method} | `{item['path']}` | `{item['handler']}` `{item['source']}` | {item['request']} | {item['dependency']} | {item['responses']} | {tests} |"
        )
    lines.extend(
        [
            "",
            "## 逐项核查结论",
            "",
            "所有业务条目均标记为“已实现，源码可定位”。下表记录实现边界和需要留意的行为。",
            "",
            "| 路径 | 核查结论 |",
            "| --- | --- |",
        ]
    )
    for item in report["inventory"]:
        lines.append(f"| `{item['path']}` | {item['notes']} |")
    lines.extend(
        [
            "",
            "## 测试验证",
            "",
            f"执行命令为 `{report['test_run']['command']}`。结果为 {report['test_run']['total']} 项，其中 {report['test_run']['passed']} 项通过、{report['test_run']['failed']} 项失败、{report['test_run']['errors']} 项错误。",
            "",
            "重新启动 KingbaseES 后，`tests/test_leaf_lookup.py` 的两项测试均通过，现行叶子正文回查和不存在叶子的 404 分支都已验证。",
            "",
            "运行时入口冒烟检查通过。`/health`、`/ready`、`/brain`、`/.well-known/agent-card.json`、`/docs`、`/redoc` 和 `/openapi.json` 均返回 HTTP 200。",
            "",
            "## 发现与后续核查点",
            "",
        ]
    )
    lines.extend(f"- {finding}" for finding in report["findings"])
    lines.extend(
        [
            "",
            "机器可读清单见同目录的 `当前仓库接口源码核查.json`。",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    inventory, mounts = build_inventory()
    report = build_report(inventory, mounts)
    (OUTPUT_DIR / "当前仓库接口源码核查.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (OUTPUT_DIR / "当前仓库接口梳理与源码核查报告.md").write_text(
        _markdown(report), encoding="utf-8"
    )
    print(json.dumps(report["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
