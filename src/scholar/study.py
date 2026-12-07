"""The Claude steps, end to end: gather the material, call Claude, store the result.

`complete` is claude.complete (tests pass a fake with the same signature).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from . import prompts
from .claude import Result, choose_model
from .jobs import JobError
from .store import Store

Complete = Callable[..., Result]


def _call(complete: Complete, system: str, user: str, schema, settings: dict[str, Any], feature: str) -> Result:
    res = complete(system, user, schema, model=choose_model(settings.get("model")), feature=feature)
    if res.value is None:
        raise JobError(res.error or "Claude didn't answer.")
    return res


def frame(store: Store, qid: int, complete: Complete, note: Callable[[str], None] = lambda _m: None) -> dict[str, Any]:
    q = store.question(qid)
    if not q:
        raise JobError("That question no longer exists.")
    topic = store.topic(q["topic_id"]) or {"name": q["topic_name"], "level": "new"}
    parent = store.question(q["parent_id"]) if q.get("parent_id") else None
    settings = store.settings()
    note("Sharpening your question")
    res = _call(complete, prompts.frame_system(settings, topic.get("level", "new")),
                prompts.frame_user(topic, q, parent), prompts.Frame, settings, "frame")
    framed = res.value.model_dump()  # type: ignore[union-attr]
    framed["model"] = res.model
    store.update_question(qid, {"frame": framed})
    return {"question_id": qid}
