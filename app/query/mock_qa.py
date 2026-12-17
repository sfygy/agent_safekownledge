"""Offline station demos. Only task history can resolve an abbreviated reply."""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from app.citations import _citation, compose_speech
from app.configs.loader import load_config
from app.query.composer import _completed, _empty_output


def _normalize(text: str) -> str:
    compact = re.sub(r"[\s，。！？、,.!?：:]+", "", text.casefold())
    return re.sub(r"^(?:请问|麻烦|请|帮我|给我|我想了解|我想问|我想|了解一下|问一下)+", "", compact)


class DemoLeaf(BaseModel):
    model_config = ConfigDict(extra="forbid", str_min_length=1)

    leaf_id: str
    doc_name: str
    title_name: str
    locator: str
    level: str
    text: str


class DemoCase(BaseModel):
    model_config = ConfigDict(extra="forbid", str_min_length=1)

    opening: str
    opening_pattern: re.Pattern[str]
    clarification: str | None = None
    followup_topic: re.Pattern[str]
    question: str
    case_id: str
    chunk_id: str
    leaf: DemoLeaf

    def opens(self, text: str) -> bool:
        return text == _normalize(self.opening) or bool(self.opening_pattern.fullmatch(text))

    def first_turn(self) -> dict[str, Any]:
        output = _empty_output(None, [], None)
        if self.clarification:
            output["answer_status"] = "need_clarify"
            return {"status": "need_clarify", "output": output, "speech": self.clarification, "cards": []}

        from app.a2a.service_types import DELEGATE_TEXT

        output["answer_status"] = "out_of_scope"
        return _completed(DELEGATE_TEXT, output)

    def completed(self) -> dict[str, Any]:
        leaf = self.leaf.model_dump()
        output = _empty_output("条款规定类", ["mock"], None)
        output["answer_status"] = "answered"
        output["citations"] = [_citation(leaf)]
        # Evaluation locators already include the document name.
        leaf["locator"] = leaf["locator"].removeprefix(leaf["doc_name"] + "·")
        speech = compose_speech([leaf], [])
        return _completed(speech, output)


class MockQA(BaseModel):
    model_config = ConfigDict(extra="forbid", str_min_length=1)

    enabled: StrictBool = False
    miss_message: str
    list_questions: StrictBool
    cases: list[DemoCase] = Field(min_length=1)

    def answer(self, query: str, prior_turn: dict[str, Any] | None) -> dict[str, Any]:
        text = _normalize(query)
        previous = _normalize(str((prior_turn or {}).get("question") or ""))
        for case in self.cases:
            if text == _normalize(case.question):
                return case.completed()
        for case in self.cases:
            if previous and case.opens(previous) and case.followup_topic.search(text):
                return case.completed()
        for case in self.cases:
            if case.opens(text):
                return case.first_turn()

        speech = self.miss_message
        if self.list_questions:
            speech += "\n" + "\n".join(case.question for case in self.cases)
        return _completed(speech, _empty_output(None, [], None))


@lru_cache(maxsize=1)
def load_mock_qa() -> MockQA:
    return load_config("mock_qa.yaml", MockQA)
