"""Call contract for the safety-experience agent.

The station brain owns the LangGraph main graph, checkpoints, and retries.
This service answers one step. The response shape follows the worker contract
in the heterogeneous-agent access note: status, output, progress, speech,
cards, and remote. Task identifiers are echoed so the brain can log the call.
"""

from __future__ import annotations

import inspect
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.config import MAX_QUESTION_LENGTH
from app.query import answer_question


class Actor(BaseModel):
    user_id: str = Field(min_length=1)


class StepEntities(BaseModel):
    work_type: list[str] = Field(default_factory=list)
    object_ids: list[str] = Field(default_factory=list)


class OntologyPack(BaseModel):
    posts: list[Any] = Field(default_factory=list)
    equipment: list[Any] = Field(default_factory=list)
    leaf_ids: list[str] = Field(default_factory=list)


class StepInput(BaseModel):
    mode: Literal["answer", "slice"]
    question: str = Field(min_length=1, max_length=MAX_QUESTION_LENGTH)
    question_type: str | None = None
    entities: StepEntities = Field(default_factory=StepEntities)
    ontology_pack: OntologyPack = Field(default_factory=OntologyPack)
    prior_turn: dict[str, Any] | None = None


class AgentInvokeRequest(BaseModel):
    task_id: str = Field(min_length=1)
    request_id: str = Field(min_length=1)
    trace_id: str = Field(min_length=1)
    actor: Actor
    step_input: StepInput


def _accepts_keyword(func: Any, name: str) -> bool:
    try:
        signature = inspect.signature(func)
    except (TypeError, ValueError):
        return False
    return name in signature.parameters or any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD for parameter in signature.parameters.values()
    )


def invoke_agent(request: AgentInvokeRequest, *, answer: Any = None) -> dict[str, Any]:
    """Answer the current step and return the worker envelope.

    ``answer`` and ``slice`` both use the question already prepared by the
    brain. ``slice`` also forwards ``ontology_pack``. This call does not
    store a checkpoint and does not call another agent.
    """

    step = request.step_input
    pack = step.ontology_pack.model_dump()
    object_ids = list(step.entities.object_ids)
    if answer is None:
        from app.conclude import configured_conclude

        result = answer_question(
            step.question,
            ontology_pack=pack,
            object_ids=object_ids,
            conclude=configured_conclude(),
            prior_turn=step.prior_turn,
        )
    else:
        kwargs: dict[str, Any] = {"ontology_pack": pack, "object_ids": object_ids}
        if step.prior_turn and _accepts_keyword(answer, "prior_turn"):
            kwargs["prior_turn"] = step.prior_turn
        result = answer(step.question, **kwargs)
    output = result.get("output")
    cards = result.get("cards")
    status = result.get("status")
    if status not in {"completed", "failed", "need_clarify"}:
        status = "failed"
    return {
        "task_id": request.task_id,
        "request_id": request.request_id,
        "trace_id": request.trace_id,
        "status": status,
        "speech": result.get("speech") or "",
        "output": output if isinstance(output, dict) else {},
        "progress": {},
        "cards": cards if isinstance(cards, list) else [],
        "remote": {},
    }
