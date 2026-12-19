from __future__ import annotations

import pytest

from scholar import prompts, study

from .conftest import new_question, researched_question

ANSWER = "Naps always work and are better than coffee for afternoon focus."


def test_calibration_scores_confidence_against_outcomes():
    checks = [{"confidence": 90, "verdict": "right"}, {"confidence": 80, "verdict": "wrong"},
              {"confidence": 60, "verdict": "partly"}, {"confidence": 70, "verdict": "unclear"}, {"confidence": None, "verdict": "right"}]
    c = study.calibration(checks)
    assert c["n"] == 3 and c["mean_confidence"] == 77 and c["hit_rate"] == 50
    assert c["brier"] == pytest.approx(((0.9 - 1) ** 2 + 0.8 ** 2 + (0.6 - 0.5) ** 2) / 3, abs=1e-3)
    assert study.calibration([{"confidence": 70, "verdict": "unclear"}]) is None


def test_draft_saves_without_claude(client, store, fake_claude):
    q = researched_question(client, store)
    n = len(fake_claude.calls)
    r = client.put(f"/api/questions/{q['id']}/answer", json={"answer": " Draft "})
    assert r.json()["question"]["answer"] == "Draft" and "job" not in r.json() and len(fake_claude.calls) == n
    assert client.put(f"/api/questions/{q['id']}/answer", json={"answer": "Too short", "review": True}).status_code == 422


def test_review_needs_sources(client):
    q = new_question(client)
    assert client.put(f"/api/questions/{q['id']}/answer", json={"answer": ANSWER, "review": True}).status_code == 409


def test_reveal_matches_locked_guesses_and_checks_citations(client, store, fake_claude):
    q = researched_question(client, store)
    r = client.put(f"/api/questions/{q['id']}/answer", json={"answer": ANSWER, "review": True})
    assert r.json()["job"]["state"] == "done", r.text
    got = client.get(f"/api/questions/{q['id']}").json()["question"]
    assert got["stage"] == "answered" and got["answered_at"] and got["answer"] == ANSWER
    rv = got["answer_review"]
    [p1] = rv["predictions"]  # P9 isn't one of yours, so it's ignored
    assert p1["guess"] == "Yes, a bit" and p1["confidence"] == 70 and p1["verdict"] == "partly"
    assert p1["evidence"] == "A small boost [S1]."
    assert rv["calibration"] == {"n": 1, "mean_confidence": 70, "hit_rate": 50, "brier": 0.04}
    assert [f["question"] for f in rv["follow_ups"]] == ["Does nap timing matter?", "Is caffeine plus a nap better than either?"]
    assert all(f["added_id"] is None for f in rv["follow_ups"])
    assert rv["missing"] == ["Sleep inertia [S2]."]
    call = fake_claude.calls[-1]
    assert call["feature"] == "answer" and call["schema"] is prompts.AnswerReview
    assert "[P1] Does a nap help?\nMy guess: Yes, a bit (70% sure)" in call["user"] and "<my_answer>" in call["user"]
    # Predictions are untouched.
    assert got["predictions"][0]["guess"] == "Yes, a bit" and got["predicted_at"]


def test_followups_join_the_tree(client, store):
    q = researched_question(client, store)
    client.put(f"/api/questions/{q['id']}/answer", json={"answer": ANSWER, "review": True})
    r = client.post(f"/api/questions/{q['id']}/followups",
                    json={"questions": [{"text": "Does nap timing matter?", "why": "Naps before 1pm did better."},
                                        {"text": "My own follow-up?"}]})
    kids = r.json()["questions"]
    assert all(k["parent_id"] == q["id"] and k["topic_id"] == q["topic_id"] and k["stage"] == "frame" for k in kids)
    d = client.get(f"/api/questions/{q['id']}").json()
    assert {c["id"] for c in d["children"]} == {k["id"] for k in kids}
    assert d["question"]["answer_review"]["follow_ups"][0]["added_id"] == kids[0]["id"]
    assert client.post(f"/api/questions/{q['id']}/followups", json={"questions": []}).status_code == 422


def test_followup_framing_knows_the_parent_answer(client, store, fake_claude):
    q = researched_question(client, store)
    client.put(f"/api/questions/{q['id']}/answer", json={"answer": ANSWER})
    [kid] = client.post(f"/api/questions/{q['id']}/followups", json={"questions": [{"text": "Does nap timing matter?"}]}).json()["questions"]
    client.post(f"/api/questions/{kid['id']}/frame")
    user = fake_claude.calls[-1]["user"]
    assert "<parent_question>" in user and ANSWER in user


def test_today_reports_calibration(client, store):
    q = researched_question(client, store)
    assert client.get("/api/today").json()["calibration"] is None
    client.put(f"/api/questions/{q['id']}/answer", json={"answer": ANSWER, "review": True})
    t = client.get("/api/today").json()
    assert t["calibration"]["n"] == 1 and t["answered"] == 1
