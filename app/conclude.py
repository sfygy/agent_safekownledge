"""Write one grounded conclusion from the citations already chosen.

The model also sees bounded parent and table context for mapped citations. A conclusion that adds a
number, an article label, or an obligation word missing from the citations is
discarded, and the original quoted speech stays.
"""

from __future__ import annotations

import json
import logging
import re
import urllib.request
from typing import Any, Callable

from app.v4_sidecar import selected_context
from app.config import Settings, load_settings


_ARTICLE = re.compile(r"第[0-9一二三四五六七八九十百零]+条")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_OBLIGATIONS = ("必须", "严禁", "不得", "禁止", "应当")
_MAX_CONCLUSION = 300

Complete = Callable[[list[dict[str, str]]], str]


def configured_conclude() -> Complete | None:
    """Return a chat call when the LLM settings are complete."""

    settings = load_settings()
    if not settings.llm_configured:
        return None

    def complete(messages: list[dict[str, str]]) -> str:
        return chat_complete(settings, messages)

    return complete


def chat_complete(settings: Settings, messages: list[dict[str, str]]) -> str:
    """Call the OpenAI-compatible chat endpoint configured for this service."""

    url = settings.llm_base_url.rstrip("/") + "/chat/completions"
    payload = json.dumps(
        {"model": settings.llm_model, "messages": messages, "temperature": 0},
        ensure_ascii=False,
    ).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Authorization": f"Bearer {settings.llm_api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        body = json.loads(response.read().decode("utf-8"))
    message = body["choices"][0]["message"]["content"]
    return "" if message is None else str(message)


def messages_for(query: str, citations: list[dict[str, Any]], parents=(), tables=()) -> list[dict[str, str]]:
    """Use the same parent evidence as the grounding check."""

    lines = []
    for index, item in enumerate(citations, start=1):
        lines.append(
            f"{index}. {item.get('quote') or ''}\n出处：《{item.get('doc_name') or ''}》{item.get('locator') or ''}。"
        )
    if parents:
        lines.extend(["父块适用条件（仅辅助判断，不替换子块引用）：", *parents])
    if tables:
        lines.extend(["关联整表原文：", *tables])
    evidence = "\n".join(lines)
    return [
        {
            "role": "system",
            "content": (
                "你只根据给出的原文写一句中文结论，用来放在引用前面。"
                "不要引入原文没有的数字、条款号或义务词（必须、严禁、不得、禁止、应当）。"
                "不要写出处，不要复述整段原文。"
            ),
        },
        {"role": "user", "content": f"问题：{query}\n\n原文：\n{evidence}"},
    ]


def clean_conclusion(raw: str) -> str:
    """Keep one short paragraph, without a leading label."""

    text = " ".join(str(raw).split())
    if text.startswith("结论："):
        text = text.removeprefix("结论：").strip()
    return text.strip("「」\"'")


def conclusion_supported(conclusion: str, citations: list[dict[str, Any]], parents=(), tables=()) -> bool:
    """Require every number, article label, and obligation word to come from a citation."""

    if not conclusion or len(conclusion) > _MAX_CONCLUSION:
        return False
    evidence = "\n".join(
        f"{item.get('quote') or ''}\n{item.get('doc_name') or ''}\n{item.get('locator') or ''}\n{item.get('title_name') or ''}"
        for item in citations
    )
    evidence = "\n".join([evidence, *parents, *tables])
    if not set(_NUMBER.findall(conclusion)) <= set(_NUMBER.findall(evidence)):
        return False
    if any(label not in evidence for label in _ARTICLE.findall(conclusion)):
        return False
    if any(word in conclusion and word not in evidence for word in _OBLIGATIONS):
        return False
    return True


def attach_conclusion(result: dict[str, Any], query: str, complete: Complete | None) -> dict[str, Any]:
    """Attach linked assets even without a model. Only verified text supports conclusions."""

    if result.get("status") != "completed":
        return result
    output = result.get("output")
    if not isinstance(output, dict):
        return result
    if output.get("answer_status") not in {"answered", "conflict"}:
        return result
    citations = output.get("citations")
    if not isinstance(citations, list) or not citations:
        return result
    output = dict(output)
    result = {**result, "output": output}
    try:
        parents = selected_context(citations, output, use_prompt=complete is not None)
        if complete is None:
            return result
        tables = [row["text"] for row in output.get("related_tables", []) if row["prompt_included"]]
        raw = complete(messages_for(query, citations, parents, tables))
    except Exception as exc:
        logging.getLogger(__name__).warning("conclusion_call_failed error=%s", type(exc).__name__)
        return result
    conclusion = clean_conclusion(raw)
    if not conclusion_supported(conclusion, citations, parents, tables):
        logging.getLogger(__name__).warning("conclusion_rejected length=%d", len(conclusion))
        return result
    output["conclusion"] = conclusion
    result["speech"] = conclusion + "\n\n" + str(result.get("speech") or "")
    return result
