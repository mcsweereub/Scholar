from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient

from scholar import prompts
from scholar.api.app import create_app
from scholar.claude import Result
from scholar.jobs import Jobs
from scholar.store import Store

TOKEN = "test-token-0123456789"  # the hub contract requires at least 16 characters
AUTH = {"X-Hub-Token": TOKEN}
TODAY = date(2026, 12, 7)


def sample_frame() -> prompts.Frame:
    return prompts.Frame(
        question_type="cause_effect",
        wordings=[prompts.Wording(text="Does a 20-minute nap after lunch change afternoon focus in healthy adults?",
                                  why="Names the dose, the time and the outcome."),
                  prompts.Wording(text="How does napping affect attention later in the day?", why="Broader.")],
        sub_questions=["What counts as a nap?", "How is focus measured?", "Does nap length matter?"],
        scope_note="Healthy adults; leave shift work for later.",
        hooks=[prompts.Hook(known="Coffee wakes me up", link="Another way of changing alertness to compare against.")],
        key_terms=[prompts.Term(term="sleep inertia", meaning="Grogginess just after waking.")],
        predictions=["Does a short nap raise, lower or not change afternoon focus?", "Is a 90-minute nap better than 20?"],
        warm_up=prompts.WarmUp(title="Notice your afternoon dip", kind="observe",
                               steps=["Rate your focus 1-10 at 2pm and 4pm for three days."], minutes=5,
                               why="You'll have your own data to compare with the studies."),
        encouragement="It's specific and you can test it on yourself.")


class FakeClaude:
    """Stands in for claude.complete: records each call and returns canned answers by schema."""

    def __init__(self):
        self.calls: list[dict[str, Any]] = []
        self.fail: str | None = None

    def __call__(self, system, user, schema, *, model, feature="scholar"):
        self.calls.append({"system": system, "user": user, "schema": schema, "model": model, "feature": feature})
        if self.fail:
            return Result(None, model, self.fail)
        if schema is prompts.Frame:
            return Result(sample_frame(), model, None, 1.0)
        raise AssertionError(f"unexpected schema {schema}")


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHOLAR_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("HUB_CLAUDE_MODEL", raising=False)
    monkeypatch.delenv("HUB_USAGE_FILE", raising=False)


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "t.sqlite3")
    yield s
    s.close()


@pytest.fixture
def fake_claude():
    return FakeClaude()


@pytest.fixture
def client(store, fake_claude):
    app = create_app(store, token=TOKEN, complete=fake_claude, jobs=Jobs(synchronous=True), today=lambda: TODAY)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        c.headers.update(AUTH)
        yield c


def new_question(client, **extra) -> dict[str, Any]:
    body = {"topic_name": "Sleep", "text": "Do naps help focus?", "why": "I crash every afternoon at work.",
            "known": "Coffee wakes me up", **extra}
    r = client.post("/api/questions", json=body)
    assert r.status_code == 200, r.text
    return r.json()["question"]
