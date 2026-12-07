from __future__ import annotations

import typing

from scholar import prompts, study
from scholar.api.app import Kind
from scholar.store import EXERCISE_KINDS

from .conftest import new_question, researched_question


def test_kinds_match_store():
    assert typing.get_args(Kind) == EXERCISE_KINDS
    assert set(prompts.KIND_TEXT) == set(EXERCISE_KINDS)


def test_exercises_need_sources_first(client):
    q = new_question(client)
    r = client.post(f"/api/questions/{q['id']}/exercises/generate", json={})
    assert r.status_code == 409


def test_generate_checks_citations_and_moves_stage(client, store, fake_claude):
    q = researched_question(client, store)
    r = client.post(f"/api/questions/{q['id']}/exercises/generate",
                    json={"wishes": "Only weekdays", "kinds": ["experiment", "observe"], "count": 3})
    assert r.status_code == 200 and r.json()["job"]["state"] == "done", r.text
    assert r.json()["job"]["result"]["dropped_citations"] == 2  # S42 in the list, S99 in the text
    d = client.get(f"/api/questions/{q['id']}").json()
    assert d["question"]["stage"] == "do"
    exs = d["exercises"]
    assert [e["kind"] for e in exs] == ["observe", "experiment"]  # the blank-titled one is dropped
    first = exs[0]
    assert first["sources"] == ["S1"] and "[S99]" not in first["why"] and "[S1]" in first["why"]
    assert first["status"] == "suggested" and first["origin"] == "claude" and first["check_text"].startswith("You have six")
    call = fake_claude.calls[-1]
    assert call["feature"] == "exercises" and call["schema"] is prompts.ExerciseSet
    for tag in ("<evidence>", "<predictions>", "<wishes>"):
        assert tag in call["user"]
    assert "Only weekdays" in call["user"] and "Yes, a bit" in call["user"] and "[S1] Nap study 1" in call["user"]
    assert "Kinds I'd like: experiment, observe" in call["user"]


def test_regenerate_keeps_what_you_started(client, store, fake_claude):
    q = researched_question(client, store)
    url = f"/api/questions/{q['id']}/exercises/generate"
    client.post(url, json={})
    exs = client.get(f"/api/questions/{q['id']}").json()["exercises"]
    client.put(f"/api/exercises/{exs[1]['id']}", json={"status": "doing"})
    client.post(url, json={"replace": True})
    after = client.get(f"/api/questions/{q['id']}").json()["exercises"]
    assert len(after) == 3 and after[0]["id"] == exs[1]["id"]  # the untouched suggestion was replaced
    client.post(url, json={"replace": False})
    assert len(client.get(f"/api/questions/{q['id']}").json()["exercises"]) == 5
    assert "don't repeat them" in fake_claude.calls[-1]["user"] and "experiment: Nap vs no nap" in fake_claude.calls[-1]["user"]


def test_edit_and_own_exercise(client, store):
    q = researched_question(client, store)
    bad = client.post(f"/api/questions/{q['id']}/exercises", json={"kind": "build", "title": "Sheet", "steps": []})
    assert bad.status_code == 422
    e = client.post(f"/api/questions/{q['id']}/exercises",
                    json={"kind": "build", "title": "A nap log sheet", "steps": [" Draw columns ", ""],
                          "planned_for": "2026-12-08"}).json()["exercise"]
    assert e["origin"] == "you" and e["status"] == "doing" and e["steps"] == ["Draw columns"]
    assert e["planned_for"] == "2026-12-08"
    e2 = client.put(f"/api/exercises/{e['id']}", json={"planned_for": "", "minutes": 15, "materials": ["Pen"]}).json()["exercise"]
    assert e2["planned_for"] is None and e2["minutes"] == 15 and e2["materials"] == ["Pen"]
    assert client.put(f"/api/exercises/{e['id']}", json={"status": "lost"}).status_code == 422
    assert client.put(f"/api/exercises/{e['id']}", json={"planned_for": "tomorrow"}).status_code == 422
    assert client.put(f"/api/exercises/{e['id']}", json={"evil": 1}).status_code == 422
    client.delete(f"/api/exercises/{e['id']}")
    assert client.put(f"/api/exercises/{e['id']}", json={"minutes": 5}).status_code == 404


def test_log_gets_feedback_with_checked_citations(client, store, fake_claude):
    q = researched_question(client, store)
    client.post(f"/api/questions/{q['id']}/exercises/generate", json={})
    ex = client.get(f"/api/questions/{q['id']}").json()["exercises"][1]
    assert client.post(f"/api/exercises/{ex['id']}/log", json={}).status_code == 422
    assert client.post(f"/api/exercises/{ex['id']}/feedback").status_code == 409
    r = client.post(f"/api/exercises/{ex['id']}/log", json={"did": "Napped Mon and Wed", "result": "4pm focus 7 vs 5"})
    assert r.status_code == 200 and r.json()["job"]["state"] == "done", r.text
    got = store.exercise(ex["id"])
    assert got["status"] == "done" and got["logged_at"] and got["did"] == "Napped Mon and Wed"
    fb = got["feedback"]
    assert fb["verdict"] == "partly" and "[S7]" not in fb["summary"]
    assert "[S2]" in fb["against_evidence"] and "S88" not in fb["against_evidence"]
    call = fake_claude.calls[-1]
    assert call["feature"] == "feedback" and "<my_log>" in call["user"] and "4pm focus 7 vs 5" in call["user"]
    assert "[S2] Nap study 2" in call["user"] and "[S3]" not in call["user"]  # only the exercise's sources
    # Logging again clears the old feedback until the new one arrives; no feedback when asked not to.
    client.post(f"/api/exercises/{ex['id']}/log", json={"did": "Again", "feedback": False})
    assert store.exercise(ex["id"])["feedback"] is None


def test_check_exercise_drops_unknown_ids():
    ex = {"sources": ["s1", "S5"], "why": "As shown [S1, S5].", "check": "See [S9].", "solution": ""}
    out, dropped = study.check_exercise(ex, {"S1", "S2"})
    assert out["sources"] == ["S1"] and out["why"] == "As shown [S1]." and out["check"] == "See." and dropped == 2


def test_failed_claude_call_keeps_exercises(client, store, fake_claude):
    q = researched_question(client, store)
    client.post(f"/api/questions/{q['id']}/exercises/generate", json={})
    fake_claude.fail = "Claude is busy"
    r = client.post(f"/api/questions/{q['id']}/exercises/generate", json={})
    assert r.json()["job"]["state"] == "failed" and "busy" in r.json()["job"]["error"]
    assert len(client.get(f"/api/questions/{q['id']}").json()["exercises"]) == 2


def test_deleting_question_removes_exercises(client, store):
    q = researched_question(client, store)
    client.post(f"/api/questions/{q['id']}/exercises/generate", json={})
    client.delete(f"/api/questions/{q['id']}")
    assert store.exercises(q["id"]) == []
