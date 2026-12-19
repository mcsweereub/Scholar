"""Stage 6 links: the study plan's Momentum habit (through Momentum's CLI only) and the `scholar` CLI + skill."""
from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from scholar import cli
from scholar import momentum as mo
from scholar.api.app import create_app
from scholar.jobs import Jobs

from .conftest import AUTH, TODAY, TOKEN, new_question, researched_question


class FakeMomentum:
    """Stands in for `momentum --json --source cli ...`: records the arguments, answers like the CLI."""

    def __init__(self):
        self.calls: list[list[str]] = []
        self.dirs: list[str] = []
        self.fail = ""

    def __call__(self, momentum_dir: str):
        self.dirs.append(momentum_dir)

        def run(args: list[str]) -> Any:
            self.calls.append(args)
            if self.fail:
                raise mo.MomentumError(self.fail)
            if args[0] == "add-habit":
                return {"id": 42, "name": args[1], "kind": "duration"}
            if args[0] == "log":
                return [{"habit": "Study Sleep", "habit_id": 42, "progress": "20 of 20 min", "streak": 3}]
            raise mo.MomentumError("unexpected command")

        return run


@pytest.fixture
def fake_momentum():
    return FakeMomentum()


@pytest.fixture
def mclient(store, fake_claude, web, fake_momentum, tmp_path):
    root = tmp_path / "Momentum"
    root.mkdir()
    (root / "pyproject.toml").write_text('[project]\nname = "momentum"\n', encoding="utf-8")
    app = create_app(store, token=TOKEN, complete=fake_claude, jobs=Jobs(synchronous=True), today=lambda: TODAY,
                     fetcher=web.fetcher, momentum=fake_momentum)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        c.headers.update(AUTH)
        c.momentum_root = root  # type: ignore[attr-defined]
        yield c


def test_momentum_dir_is_checked(mclient, tmp_path):
    r = mclient.put("/api/settings", json={"momentum_dir": str(tmp_path)})
    assert r.status_code == 422 and "pyproject" in r.text
    other = tmp_path / "Other"
    other.mkdir()
    (other / "pyproject.toml").write_text('[project]\nname = "other"\n', encoding="utf-8")
    assert mclient.put("/api/settings", json={"momentum_dir": str(other)}).status_code == 422
    r = mclient.put("/api/settings", json={"momentum_dir": str(mclient.momentum_root)})
    assert r.status_code == 200 and r.json()["settings"]["momentum_dir"]
    assert mclient.put("/api/settings", json={"momentum_dir": ""}).json()["settings"]["momentum_dir"] == ""


def test_plan_and_habit(mclient, fake_momentum):
    q = new_question(mclient)
    tid = q["topic_id"]
    assert mclient.post(f"/api/topics/{tid}/plan/habit").status_code == 409  # no plan yet
    r = mclient.put(f"/api/topics/{tid}/plan", json={"when": " after lunch ", "where": "at my desk", "minutes": 25,
                                                     "days": ["mon", "tue", "wed", "thu", "fri"]})
    assert r.status_code == 200 and r.json()["topic"]["plan"]["when"] == "after lunch"
    assert mclient.put(f"/api/topics/{tid}/plan", json={"days": ["someday"]}).status_code == 422
    assert mclient.put(f"/api/topics/{tid}/plan", json={"minutes": 25, "extra": 1}).status_code == 422
    assert mclient.post(f"/api/topics/{tid}/plan/habit").status_code == 409  # no Momentum folder yet
    mclient.put("/api/settings", json={"momentum_dir": str(mclient.momentum_root)})
    t = mclient.post(f"/api/topics/{tid}/plan/habit").json()["topic"]
    assert t["plan"]["habit_id"] == 42 and t["plan"]["habit_name"] == "Study Sleep"
    args = fake_momentum.calls[-1]
    assert args[:2] == ["add-habit", "Study Sleep"]
    assert args[args.index("--target") + 1] == "25m" and args[args.index("--days-due") + 1] == "weekdays"
    assert args[args.index("--kind") + 1] == "duration" and "after lunch at my desk" in args[args.index("--description") + 1]
    assert mclient.post(f"/api/topics/{tid}/plan/habit").status_code == 409  # only once
    # editing the plan keeps the habit link
    t = mclient.put(f"/api/topics/{tid}/plan", json={"minutes": 30, "days": ["sat", "sun"]}).json()["topic"]
    assert t["plan"]["habit_id"] == 42 and t["plan"]["minutes"] == 30
    r = mclient.post(f"/api/topics/{tid}/plan/log", json={"minutes": 20, "note": "read two papers"})
    assert r.status_code == 200 and r.json()["logged"]["progress"] == "20 of 20 min"
    assert fake_momentum.calls[-1] == ["log", "#42=20m", "--note", "read two papers"]
    fake_momentum.fail = "Momentum: no such habit"
    r = mclient.post(f"/api/topics/{tid}/plan/log", json={"minutes": 20})
    assert r.status_code == 502 and "no such habit" in r.text
    t = mclient.delete(f"/api/topics/{tid}/plan/habit").json()["topic"]
    assert t["plan"]["habit_id"] is None and t["plan"]["minutes"] == 30


def test_finished_exercise_logs_minutes_only_when_on(mclient, store, fake_momentum):
    q = researched_question(mclient, store)
    mclient.post(f"/api/questions/{q['id']}/exercises/generate", json={})
    ex = mclient.get(f"/api/questions/{q['id']}").json()["exercises"]
    tid = q["topic_id"]
    mclient.put("/api/settings", json={"momentum_dir": str(mclient.momentum_root)})
    mclient.put(f"/api/topics/{tid}/plan", json={"minutes": 20})
    mclient.post(f"/api/topics/{tid}/plan/habit")
    n = len(fake_momentum.calls)
    r = mclient.post(f"/api/exercises/{ex[0]['id']}/log", json={"did": "Napped", "minutes": 15, "feedback": False})
    assert "momentum" not in r.json() and len(fake_momentum.calls) == n  # auto-log is off
    mclient.put("/api/settings", json={"momentum_auto": True})
    r = mclient.post(f"/api/exercises/{ex[1]['id']}/log", json={"did": "Napped", "minutes": 15, "feedback": False})
    assert r.json()["momentum"]["minutes"] == 15 and fake_momentum.calls[-1][:2] == ["log", "#42=15m"]
    fake_momentum.fail = "Momentum didn't answer in time."
    r = mclient.put(f"/api/exercises/{ex[0]['id']}", json={"status": "doing"})
    r = mclient.post(f"/api/exercises/{ex[0]['id']}/log", json={"did": "Again", "minutes": 10, "feedback": False})
    assert r.status_code == 200 and r.json()["exercise"]["status"] == "done" and "in time" in r.json()["momentum_error"]


def test_days_arg():
    assert mo.days_arg(["mon", "tue", "wed", "thu", "fri"]) == "weekdays"
    assert mo.days_arg(["sun", "sat"]) == "weekends"
    assert mo.days_arg(list(mo.DAYS)) == "" and mo.days_arg([]) == ""
    assert mo.days_arg(["wed", "mon"]) == "mon,wed"


def test_cli_runner_strips_secrets(monkeypatch, tmp_path):
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "momentum"\n', encoding="utf-8")
    seen: dict[str, Any] = {}

    class R:
        returncode, stdout, stderr = 0, '{"id": 7, "name": "Study X"}', ""

    def fake_run(cmd, **kw):
        seen.update(cmd=cmd, env=kw["env"])
        return R()

    monkeypatch.setenv("HUB_TOKEN", "secret-token-123456")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret")
    monkeypatch.setattr(mo.subprocess, "run", fake_run)
    assert mo.cli_runner(str(tmp_path))(["habits"]) == {"id": 7, "name": "Study X"}
    assert seen["cmd"][:5] == ["uv", "run", "-q", "--project", str(tmp_path)]
    assert seen["cmd"][5:9] == ["momentum", "--json", "--source", "cli"]
    assert "HUB_TOKEN" not in seen["env"] and "ANTHROPIC_API_KEY" not in seen["env"]
    R.returncode, R.stderr = 2, "error: no habit called 'x'"
    with pytest.raises(mo.MomentumError, match="no habit called"):
        mo.cli_runner(str(tmp_path))(["log", "x"])


# -- the scholar CLI ---------------------------------------------------------------------------------

def run_cli(capsys, db, *argv) -> Any:
    assert cli.main(["--json", "--db", str(db), *argv]) == 0
    return json.loads(capsys.readouterr().out)


def test_cli_ask_and_show(capsys, tmp_path, store):
    db = store.path
    out = run_cli(capsys, db, "ask", "Sleep", "Do naps help focus?", "--why", "Afternoon slump")
    assert out["topic_created"] and out["question_id"]
    again = run_cli(capsys, db, "ask", "sleep", "Does caffeine help too?")
    assert not again["topic_created"] and again["topic_id"] == out["topic_id"]
    shown = run_cli(capsys, db, "show", str(out["question_id"]))
    assert shown["stage"] == "frame" and not shown["predictions_locked"] and "predictions" not in shown
    assert len(run_cli(capsys, db, "questions", "--topic", "Sleep")) == 2
    assert run_cli(capsys, db, "topics")[0]["questions"] == 2
    assert cli.main(["--db", str(db), "show", "999"]) == 2


def test_cli_shows_locked_guesses_and_evidence(capsys, client, store):
    q = researched_question(client, store)
    shown = run_cli(capsys, store.path, "show", str(q["id"]))
    assert shown["predictions_locked"] and shown["predictions"][0]["guess"] == "Yes, a bit"
    assert "[S1, S2]" in shown["evidence"]["summary"]


def test_cli_quiz_flow(capsys, client, store, monkeypatch):
    monkeypatch.setattr(cli, "_today", lambda: TODAY)
    q = researched_question(client, store)
    store.add_cards(q["id"], [{"front": "What does a short nap improve?", "back": "Alertness [S1]", "sources": ["S1"],
                               "origin": "you"}], TODAY.isoformat())
    due = run_cli(capsys, store.path, "due")
    assert len(due) == 1 and "back" not in due[0] and due[0]["new"]
    card = run_cli(capsys, store.path, "card", str(due[0]["id"]))
    assert "back" not in card
    card = run_cli(capsys, store.path, "card", str(due[0]["id"]), "--reveal")
    assert card["back"].startswith("Alertness") and card["next_in_days"]["again"] == 0
    g = run_cli(capsys, store.path, "grade", str(due[0]["id"]), "good", "--answer", "alertness")
    assert g["next_in_days"] == card["next_in_days"]["good"] >= 1
    assert run_cli(capsys, store.path, "due") == []
    today = run_cli(capsys, store.path, "today")
    assert today["cards"]["total"] == 1 and today["cards"]["due"] == 0


def test_skill_template(tmp_path, capsys):
    text = cli.skill_text()
    assert "{{" not in text and text.startswith("---\nname: scholar\n")
    assert "scholar:*)" in text and "Never answer the question" in text
    assert cli.main(["install-skill", "--dest", str(tmp_path / "s")]) == 0
    assert (tmp_path / "s" / "SKILL.md").read_text(encoding="utf-8") == text
