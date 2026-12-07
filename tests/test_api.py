from __future__ import annotations

import json
import subprocess

from fastapi.testclient import TestClient

from scholar import claude, prompts
from scholar.api.app import create_app
from scholar.jobs import Jobs

from .conftest import TOKEN, new_question, sample_frame


def test_health_open_and_token_required(store):
    app = create_app(store, token=TOKEN, jobs=Jobs(synchronous=True))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        assert c.get("/health").json()["app"] == "scholar"
        assert c.get("/api/status").status_code == 401
        assert c.get("/api/status", params={"token": TOKEN}).status_code == 401  # never in the URL
        assert c.get("/api/status", headers={"X-Hub-Token": TOKEN}).status_code == 200
    with TestClient(app, base_url="http://evil.example") as c:
        assert c.get("/health").status_code == 421


def test_security_headers_and_strict_bodies(client):
    r = client.get("/api/status")
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["cache-control"] == "no-store"
    assert client.post("/api/topics", json={"name": "X", "evil": 1}).status_code == 422
    assert client.put("/api/settings", json={"model": "bad model; rm"}).status_code == 422


def test_topics_crud_and_unique_names(client):
    t = client.post("/api/topics", json={"name": "Hydroponics", "level": "some", "prior_knowledge": "I grow basil"}).json()["topic"]
    assert t["level"] == "some"
    assert client.post("/api/topics", json={"name": "hydroponics"}).status_code == 409
    t2 = client.put(f"/api/topics/{t['id']}", json={"description": "Growing without soil"}).json()["topic"]
    assert t2["description"] == "Growing without soil"
    listed = client.get("/api/topics").json()["topics"]
    assert listed[0]["name"] == "Hydroponics" and listed[0]["questions"] == 0
    client.delete(f"/api/topics/{t['id']}")
    assert client.get(f"/api/topics/{t['id']}").status_code == 404


def test_question_creates_topic_and_reuses_it(client):
    q = new_question(client)
    assert q["topic_name"] == "Sleep" and q["stage"] == "frame" and q["title"] == "Do naps help focus?"
    q2 = new_question(client, topic_name="sleep", text="How much sleep do I need?")
    assert q2["topic_id"] == q["topic_id"]
    assert client.post("/api/questions", json={"text": "No topic here"}).status_code == 422
    topic = client.get(f"/api/topics/{q['topic_id']}").json()
    assert len(topic["questions"]) == 2


def test_follow_up_must_share_topic(client):
    q = new_question(client)
    other = new_question(client, topic_name="Cooking", text="Why does bread rise?")
    bad = client.post("/api/questions", json={"topic_id": other["topic_id"], "text": "Follow-up", "parent_id": q["id"]})
    assert bad.status_code == 422
    child = client.post("/api/questions", json={"topic_id": q["topic_id"], "text": "Does nap timing matter?",
                                                "parent_id": q["id"]}).json()["question"]
    got = client.get(f"/api/questions/{q['id']}").json()
    assert [c["id"] for c in got["children"]] == [child["id"]]
    assert client.get(f"/api/questions/{child['id']}").json()["parent"]["id"] == q["id"]


def test_frame_job_stores_claudes_framing(client, fake_claude):
    q = new_question(client)
    r = client.post(f"/api/questions/{q['id']}/frame")
    assert r.status_code == 200 and r.json()["job"]["state"] == "done", r.text
    got = client.get(f"/api/questions/{q['id']}").json()["question"]
    assert got["frame"]["wordings"][0]["text"].startswith("Does a 20-minute nap")
    assert got["frame"]["model"] == claude.DEFAULT_MODEL
    call = fake_claude.calls[0]
    assert call["feature"] == "frame" and call["schema"] is prompts.Frame
    assert "<question>" in call["user"] and "I crash every afternoon" in call["user"]
    assert "do NOT answer the question" in call["system"] and "British" in call["system"]


def test_frame_failure_is_reported(client, fake_claude):
    q = new_question(client)
    fake_claude.fail = "Claude Code failed: not signed in"
    job = client.post(f"/api/questions/{q['id']}/frame").json()["job"]
    assert job["state"] == "failed" and "not signed in" in job["error"]


def test_apply_frame_then_predict_and_lock(client):
    q = new_question(client)
    client.post(f"/api/questions/{q['id']}/frame")
    r = client.post(f"/api/questions/{q['id']}/frame/apply", json={
        "title": "Does a 20-minute nap change afternoon focus?",
        "sub_questions": ["What counts as a nap?", "What counts as a nap?", " "],
        "predictions": ["Raise, lower or no change?", "Is 90 minutes better than 20?"]})
    got = r.json()["question"]
    assert got["stage"] == "predict" and got["sub_questions"] == ["What counts as a nap?"]
    assert [p["prompt"] for p in got["predictions"]] == ["Raise, lower or no change?", "Is 90 minutes better than 20?"]

    # can't lock with nothing written
    assert client.post(f"/api/questions/{q['id']}/predictions/lock").status_code == 422
    preds = {"predictions": [{"prompt": "Raise, lower or no change?", "guess": "Raise, a little", "confidence": 70},
                             {"prompt": "Is 90 minutes better than 20?", "guess": "", "confidence": None}],
             "overall_guess": "Short naps help a bit", "overall_confidence": 60}
    assert client.put(f"/api/questions/{q['id']}/predictions", json=preds).status_code == 200
    # re-applying the framing keeps guesses for prompts that remain
    again = client.post(f"/api/questions/{q['id']}/frame/apply", json={
        "title": "Does a 20-minute nap change afternoon focus?", "predictions": ["Raise, lower or no change?"]}).json()["question"]
    assert again["predictions"] == [{"prompt": "Raise, lower or no change?", "guess": "Raise, a little", "confidence": 70}]

    locked = client.post(f"/api/questions/{q['id']}/predictions/lock").json()["question"]
    assert locked["predicted_at"] and locked["stage"] == "research"
    assert client.put(f"/api/questions/{q['id']}/predictions", json=preds).status_code == 409
    assert client.post(f"/api/questions/{q['id']}/frame/apply", json={"title": "Another wording"}).status_code == 409


def test_confidence_bounds(client):
    q = new_question(client)
    bad = {"predictions": [{"prompt": "x", "guess": "y", "confidence": 30}]}
    assert client.put(f"/api/questions/{q['id']}/predictions", json=bad).status_code == 422


def test_delete_topic_removes_its_questions(client):
    q = new_question(client)
    client.delete(f"/api/topics/{q['topic_id']}")
    assert client.get(f"/api/questions/{q['id']}").status_code == 404


def test_model_choice(client, monkeypatch):
    client.put("/api/settings", json={"model": "claude-sonnet-5-5"})
    assert client.get("/api/status").json()["model"] == "claude-sonnet-5-5"
    monkeypatch.setenv("HUB_CLAUDE_MODEL", "claude-haiku-5-5")
    s = client.get("/api/status").json()
    assert s["model"] == "claude-haiku-5-5" and s["hub_model"] == "claude-haiku-5-5"


def test_complete_runs_claude_without_tools(tmp_path, monkeypatch):
    usage_file = tmp_path / "usage.jsonl"
    monkeypatch.setenv("HUB_USAGE_FILE", str(usage_file))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "should-be-removed")
    seen = {}

    def fake_run(args, **kw):
        seen["args"], seen["env"], seen["input"] = args, kw["env"], kw["input"]
        out = {"is_error": False, "structured_output": sample_frame().model_dump(),
               "usage": {"input_tokens": 10, "output_tokens": 5}}
        return subprocess.CompletedProcess(args, 0, json.dumps(out), "")

    res = claude.complete("sys", "user text", prompts.Frame, model="claude-opus-5-5", feature="frame",
                          cli="claude", run=fake_run)
    assert res.error is None and isinstance(res.value, prompts.Frame)
    assert seen["args"][seen["args"].index("--tools") + 1] == ""
    assert "--strict-mcp-config" in seen["args"] and "ANTHROPIC_API_KEY" not in seen["env"]
    assert seen["input"] == "user text"
    line = json.loads(usage_file.read_text().strip())
    assert line["feature"] == "frame" and line["input_tokens"] == 10 and "user text" not in usage_file.read_text()
