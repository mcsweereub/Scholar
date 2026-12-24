from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from fastapi.testclient import TestClient

from scholar import prompts, srs
from scholar.api.app import create_app
from scholar.jobs import Jobs

from .conftest import AUTH, TODAY, TOKEN, new_question, researched_question

RECALL = "Naps help focus and they are proven to work every time."


# -- the scheduler -----------------------------------------------------------------------------

def test_new_card_intervals_grow_with_rating():
    card = {"reps": 0}
    iv = srs.intervals(card, TODAY)
    assert iv[1] == 0 and 1 <= iv[2] <= iv[3] < iv[4]
    s = srs.review(card, 3, TODAY)
    assert s["reps"] == 1 and s["lapses"] == 0 and s["due"] == (TODAY + timedelta(days=iv[3])).isoformat()


def test_successful_reviews_space_out_and_lapses_shrink():
    card: dict = {"reps": 0}
    day, gaps = TODAY, []
    for _ in range(4):
        sched = srs.review(card, 3, day)
        card.update(sched)
        gaps.append(sched["scheduled_days"])
        day = date.fromisoformat(sched["due"])
    assert gaps == sorted(gaps) and gaps[-1] > gaps[0] * 3
    before = card["stability"]
    lapse = srs.review(card, 1, day)
    assert lapse["due"] == day.isoformat() and lapse["stability"] < before and lapse["lapses"] == 1
    assert srs.recall_probability(card["stability"], card["stability"]) == __import__("pytest").approx(0.9)


def test_overdue_good_review_grows_more_than_on_time():
    card = {"reps": 3, "stability": 10.0, "difficulty": 5.0, "last_review": TODAY.isoformat()}
    on_time = srs.review(card, 3, TODAY + timedelta(days=10))["stability"]
    early = srs.review(card, 3, TODAY + timedelta(days=2))["stability"]
    assert on_time > early > 10


# -- recall & teach ----------------------------------------------------------------------------

def test_recall_needs_sources_and_enough_text(client):
    q = new_question(client)
    assert client.post(f"/api/questions/{q['id']}/recall", json={"text": RECALL}).status_code == 409
    assert client.post(f"/api/questions/{q['id']}/recall", json={"text": "short"}).status_code == 422


def test_recall_is_marked_and_makes_checked_cards(client, store, fake_claude):
    q = researched_question(client, store)
    r = client.post(f"/api/questions/{q['id']}/recall", json={"text": RECALL})
    assert r.status_code == 200 and r.json()["job"]["state"] == "done", r.text
    assert r.json()["job"]["result"]["cards"] == 2
    d = client.get(f"/api/questions/{q['id']}").json()
    assert d["question"]["stage"] == "recall"
    [a] = d["attempts"]
    m = a["marking"]
    assert a["text"] == RECALL and m["score"] == 100  # clamped
    assert [p["point"] for p in m["missed"]] == ["Grogginess after long naps."]  # the invented-source one is dropped
    assert m["wrong"][0]["correction"] == "The evidence is limited [S2]." and "[S99]" not in m["summary"]
    assert m["dropped_citations"] == 4  # S42, S77, S50 (card), S99 (summary)
    cards = d["cards"]
    assert [c["front"] for c in cards] == ["How long does grogginess last after a long nap?", "What do short naps do to alertness?"]
    assert cards[0]["due"] == TODAY.isoformat() and cards[0]["origin"] == "recall" and cards[0]["attempt_id"] == a["id"]
    call = fake_claude.calls[-1]
    assert call["feature"] == "recall" and "<my_recall>" in call["user"] and RECALL in call["user"]
    assert "[S1] Nap study 1" in call["user"]


def test_remark_replaces_unreviewed_cards_only(client, store):
    q = researched_question(client, store)
    a = client.post(f"/api/questions/{q['id']}/recall", json={"text": RECALL}).json()["attempt"]
    first = store.cards(q["id"])
    client.post(f"/api/cards/{first[0]['id']}/review", json={"rating": 3})
    client.post(f"/api/attempts/{a['id']}/mark")
    after = store.cards(q["id"])
    assert len(after) == 3 and after[0]["id"] == first[0]["id"]  # the reviewed one stays, the other was remade


def test_failed_marking_keeps_your_writing(client, store, fake_claude):
    q = researched_question(client, store)
    fake_claude.fail = "Claude is busy"
    r = client.post(f"/api/questions/{q['id']}/recall", json={"text": RECALL})
    assert r.json()["job"]["state"] == "failed"
    [a] = client.get(f"/api/questions/{q['id']}").json()["attempts"]
    assert a["text"] == RECALL and a["marking"] is None
    fake_claude.fail = None
    assert client.post(f"/api/attempts/{a['id']}/mark").json()["job"]["state"] == "done"
    assert store.attempt(a["id"])["marking"]["score"] == 100


def test_teach_needs_persona_and_is_critiqued(client, store, fake_claude):
    q = researched_question(client, store)
    text = "A nap is like charging your phone for a bit. Any nap helps you focus."
    assert client.post(f"/api/questions/{q['id']}/teach", json={"text": text}).status_code == 422
    r = client.post(f"/api/questions/{q['id']}/teach", json={"text": text, "persona": "a curious 12-year-old"})
    assert r.json()["job"]["state"] == "done", r.text
    d = client.get(f"/api/questions/{q['id']}").json()
    assert d["question"]["stage"] == "teach"
    m = d["attempts"][0]["marking"]
    assert m["clarity"] == 5 and len(m["errors"]) == 1 and m["questions"]
    assert d["cards"][0]["origin"] == "teach"
    call = fake_claude.calls[-1]
    assert call["feature"] == "teach" and "<persona>\na curious 12-year-old" in call["user"] and "<my_explanation>" in call["user"]
    assert "Cards I already have" not in call["user"]
    client.post(f"/api/questions/{q['id']}/teach", json={"text": text, "persona": "a curious 12-year-old"})
    assert "Cards I already have:\n- Why can a long nap leave you groggy?" in fake_claude.calls[-1]["user"]


# -- cards & review ----------------------------------------------------------------------------

def test_cards_crud_and_review_queue(client, store):
    q = researched_question(client, store)
    c = client.post(f"/api/questions/{q['id']}/cards", json={"front": "What is sleep inertia?", "back": "Grogginess on waking."}).json()["card"]
    assert c["origin"] == "you" and c["due"] == TODAY.isoformat() and c["reps"] == 0
    assert client.post(f"/api/questions/{q['id']}/cards", json={"front": "Hi", "back": "x", "x": 1}).status_code == 422
    queue = client.get("/api/review").json()
    assert [x["id"] for x in queue["cards"]] == [c["id"]] and queue["counts"] == {"total": 1, "due": 1, "new": 1}
    assert queue["cards"][0]["question_title"] and queue["cards"][0]["preview"]["1"] == 0
    r = client.post(f"/api/cards/{c['id']}/review", json={"rating": 3, "answer": "Waking grogginess"}).json()
    assert r["card"]["reps"] == 1 and r["card"]["due"] > TODAY.isoformat() and r["next_in_days"] >= 1
    assert client.get("/api/review").json()["cards"] == []
    assert store.reviewed_on(datetime.now(UTC).date().isoformat()) == 1  # reviews are stamped with the real clock, not TODAY
    assert client.post(f"/api/cards/{c['id']}/review", json={"rating": 5}).status_code == 422
    client.put(f"/api/cards/{c['id']}", json={"suspended": True, "back": " Grogginess "})
    assert store.card(c["id"])["suspended"] is True and store.card(c["id"])["back"] == "Grogginess"
    client.delete(f"/api/cards/{c['id']}")
    assert client.put(f"/api/cards/{c['id']}", json={"front": "Again?"}).status_code == 404


def test_review_queue_shows_card_sources(client, store):
    q = researched_question(client, store)
    client.post(f"/api/questions/{q['id']}/recall", json={"text": RECALL})
    card = client.get("/api/review", params={"question_id": q["id"]}).json()["cards"][0]
    assert card["source_info"][0]["label"] == "S2" and card["source_info"][0]["title"] == "Nap study 2"


def test_check_suggests_a_rating_you_still_choose(client, store, fake_claude):
    q = researched_question(client, store)
    c = client.post(f"/api/questions/{q['id']}/cards", json={"front": "What is sleep inertia?", "back": "Grogginess [S2]."}).json()["card"]
    r = client.post(f"/api/cards/{c['id']}/check", json={"answer": "being sleepy"}).json()["job"]
    assert r["state"] == "done" and r["result"]["rating"] == 4 and r["result"]["verdict"] == "partly"
    assert fake_claude.calls[-1]["feature"] == "check" and "<my_answer>\nbeing sleepy" in fake_claude.calls[-1]["user"]
    assert store.card(c["id"])["reps"] == 0  # checking doesn't review


# -- today & notifications -------------------------------------------------------------------

def test_today_and_notifications_are_sent_once(client, store):
    q = researched_question(client, store)
    client.post(f"/api/questions/{q['id']}/cards", json={"front": "What is sleep inertia?", "back": "Grogginess."})
    client.post(f"/api/questions/{q['id']}/exercises/generate", json={})
    ex = client.get(f"/api/questions/{q['id']}").json()["exercises"]
    client.put(f"/api/exercises/{ex[0]['id']}", json={"planned_for": TODAY.isoformat()})
    t = client.get("/api/today").json()
    assert t["cards"]["due"] == 1 and [e["id"] for e in t["exercises"]] == [ex[0]["id"]]
    n = client.get("/api/notifications").json()["notifications"]
    assert [x["title"] for x in n] == ["1 recall card to review", f"Planned for today: {ex[0]['title']}"]
    assert client.get("/api/notifications").json()["notifications"] == n  # not repeated
    assert client.get("/api/notifications", params={"after": n[-1]["id"]}).json()["notifications"] == []
    assert client.get("/api/status").json()["counts"]["cards"]["due"] == 1


def test_notifications_need_the_token(store):
    app = create_app(store, token=TOKEN, jobs=Jobs(synchronous=True), today=lambda: TODAY)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        assert c.get("/api/notifications").status_code == 401
        assert c.get("/api/notifications", headers=AUTH).json() == {"notifications": []}


def test_check_schema_is_registered():
    assert {"verdict", "feedback", "rating"} <= set(prompts.CardCheck.model_fields)
