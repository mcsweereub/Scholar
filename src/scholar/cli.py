"""`scholar`: Scholar from the command line, and for the Claude Code skill (`scholar install-skill`).

It reads and writes Scholar's own database (the app picks the changes up through the revision counter). Only
`research` calls Claude: it writes a report, for when you want the answer rather than to study it. Nothing here
touches a question's framing or locked predictions: on the study path, framing, predicting, the search and the
reveal happen in the app, in that order, so the guesses come before any evidence.
"""
from __future__ import annotations

import argparse
import json
import signal
import sys
import threading
from datetime import date
from pathlib import Path
from typing import Any

from . import claude, report, settings, srs, study
from .jobs import JobError
from .sources.net import Fetcher
from .store import LEVELS, Store

RATINGS = {"again": 1, "hard": 2, "good": 3, "easy": 4}
SKILL_TEMPLATE = Path(__file__).with_name("skill.md")


class CliError(Exception):
    pass


def _out(args: argparse.Namespace, data: Any, text: str) -> None:
    print(json.dumps(data, indent=1, default=str) if args.json else text)


def _store(args: argparse.Namespace) -> Store:
    return Store(args.db or settings.default_db_path())


def _today() -> date:
    return date.today()


def _complete():
    return claude.complete


def _fetcher() -> Fetcher:
    return Fetcher(settings.data_dir() / "cache")


def _question(store: Store, qid: int) -> dict[str, Any]:
    q = store.question(qid)
    if not q:
        raise CliError(f"no question #{qid} (see `scholar questions`)")
    return q


def _topic(store: Store, name_or_id: str) -> dict[str, Any]:
    t = store.topic(int(name_or_id.lstrip("#"))) if name_or_id.lstrip("#").isdigit() else store.topic_by_name(name_or_id)
    if not t:
        raise CliError(f"no topic {name_or_id!r} (see `scholar topics`)")
    return t


def _link(view: str) -> str:
    return f"Open it in Scholar: view {view}"


# -- read ------------------------------------------------------------------------------------------
def cmd_topics(args: argparse.Namespace) -> int:
    rows = _store(args).topics()
    data = [{k: t[k] for k in ("id", "name", "level", "questions", "answered", "last_studied", "plan")} for t in rows]
    lines = [f"#{t['id']} {t['name']} ({t['level']}): {t['questions']} question(s), {t['answered'] or 0} answered"
             for t in rows]
    _out(args, data, "\n".join(lines) or "No topics yet. Add one with `scholar ask TOPIC QUESTION`.")
    return 0


def _q_row(q: dict[str, Any]) -> dict[str, Any]:
    return {"id": q["id"], "topic": q["topic_name"], "question": q["title"], "mode": q["mode"],
            "stage": "report" if q["mode"] == "research" else q["stage"],
            "parent_id": q["parent_id"], "predictions_locked": bool(q["predicted_at"]), "updated_at": q["updated_at"]}


def cmd_questions(args: argparse.Namespace) -> int:
    store = _store(args)
    tid = _topic(store, args.topic)["id"] if args.topic else None
    rows = [_q_row(q) for q in store.questions(tid)]
    lines = [f"#{r['id']} [{r['stage']}] {r['question']} ({r['topic']})" for r in rows]
    _out(args, rows, "\n".join(lines) or "No questions yet.")
    return 0


def _show_report(args: argparse.Namespace, store: Store, q: dict[str, Any], **extra: Any) -> None:
    sources = store.question_sources(q["id"])
    rep = {k: v for k, v in (q["report"] or {}).items() if k != "found"}  # `found` only serves the next update
    syn = q["synthesis"] or {}
    data = {**_q_row(q), "question_id": q["id"], **extra, "report": rep or None,
            "evidence": {k: syn.get(k) for k in ("findings", "disagreements", "opposing_view", "gaps")} if syn else None,
            "search": q["research"],
            "sources": [{k: s[k] for k in ("label", "title", "authors", "year", "venue", "tier", "funders", "flags", "doi", "url", "reading")}
                        for s in sources]}
    text = report.to_text(q, sources) if rep else f"{q['title']}\nNo report yet."
    _out(args, data, f"{text}\n\n{_link('question:' + str(q['id']))}")


def cmd_show(args: argparse.Namespace) -> int:
    """A question's state. The evidence and the reveal only exist once the guesses were locked."""
    store = _store(args)
    q = _question(store, args.id)
    data = _q_row(q)
    if q["mode"] == "research":
        _show_report(args, store, q)
        return 0
    lines = [f"#{q['id']} {q['title']}", f"Topic: {q['topic_name']} | stage: {q['stage']}"]
    if q["title"] != q["text"]:
        lines.append(f"First asked as: {q['text']}")
    if q["sub_questions"]:
        data["sub_questions"] = q["sub_questions"]
        lines += ["Sub-questions:", *(f"  - {s}" for s in q["sub_questions"])]
    if q["predicted_at"]:
        preds = [{"prompt": p["prompt"], "guess": p["guess"], "confidence": p.get("confidence")} for p in q["predictions"]]
        data["predictions"] = preds
        data["overall_guess"], data["overall_confidence"] = q["overall_guess"], q["overall_confidence"]
        lines.append("Locked predictions:")
        lines += [f"  - {p['prompt']} -> {p['guess'] or '(no guess)'}" + (f" ({p['confidence']}%)" if p["confidence"] else "")
                  for p in preds]
        if q["overall_guess"]:
            lines.append(f"  Overall: {q['overall_guess']}" + (f" ({q['overall_confidence']}%)" if q["overall_confidence"] else ""))
    elif q["frame"]:
        lines.append("Predictions not locked yet: the learner guesses in the app before any evidence is shown.")
    syn = q["synthesis"]
    if syn:
        data["evidence"] = {"consensus": syn.get("consensus"), "summary": syn.get("summary"),
                            "findings": [f.get("claim") for f in syn.get("findings") or []]}
        lines += [f"Evidence ({syn.get('consensus')}): {syn.get('summary')}"]
    counts = {"exercises": len(store.exercises(q["id"])), "cards": len(store.cards(q["id"])),
              "attempts": len(store.attempts(q["id"]))}
    data.update(counts)
    lines.append(f"{counts['exercises']} exercise(s), {counts['attempts']} recall/teach attempt(s), {counts['cards']} card(s)")
    rv = q["answer_review"]
    if rv:
        data["answer"], data["review"] = q["answer"], {k: rv.get(k) for k in ("answer_verdict", "biggest_shift", "calibration")}
        lines.append(f"Answered ({rv.get('answer_verdict')}): {rv.get('biggest_shift') or ''}".rstrip())
    lines.append(_link(f"question:{q['id']}"))
    _out(args, data, "\n".join(lines))
    return 0


def cmd_today(args: argparse.Namespace) -> int:
    store = _store(args)
    today = _today().isoformat()
    counts = store.card_counts(today)
    ex = store.planned_exercises(today)
    cal = study.calibration(study.all_checks(store))
    data = {"today": today, "cards": counts, "reviewed_today": store.reviewed_on(today),
            "exercises": [{k: e[k] for k in ("id", "title", "status", "planned_for", "minutes", "question_id")} for e in ex],
            "calibration": cal}
    lines = [f"{counts['due']} card(s) due ({counts['new']} new), {data['reviewed_today']} reviewed today."]
    lines += [f"Exercise #{e['id']} [{e['status']}] {e['title']}" + (f" ({e['minutes']} min)" if e["minutes"] else "")
              for e in ex]
    if cal:
        lines.append(f"Calibration: {cal['hit_rate']}% right at {cal['mean_confidence']}% average confidence "
                     f"over {cal['n']} guesses (Brier {cal['brier']}).")
    _out(args, data, "\n".join(lines))
    return 0


def cmd_due(args: argparse.Namespace) -> int:
    """Due cards, fronts only: the back is shown with `card ID --reveal` after the learner answers."""
    store = _store(args)
    tid = _topic(store, args.topic)["id"] if args.topic else None
    cards = store.due_cards(_today().isoformat(), topic_id=tid, limit=args.limit)
    data = [{"id": c["id"], "front": c["front"], "question_id": c["question_id"], "new": c["reps"] == 0} for c in cards]
    _out(args, data, "\n".join(f"#{c['id']} {c['front']}" for c in data) or "Nothing due. Well done.")
    return 0


def cmd_card(args: argparse.Namespace) -> int:
    store = _store(args)
    c = store.card(args.id)
    if not c:
        raise CliError(f"no card #{args.id}")
    data: dict[str, Any] = {"id": c["id"], "front": c["front"], "due": c["due"], "reps": c["reps"]}
    lines = [f"#{c['id']} {c['front']}"]
    if args.reveal:
        data["back"] = c["back"]
        nxt = srs.intervals(c, _today())
        data["next_in_days"] = {name: nxt[r] for name, r in RATINGS.items()}
        lines += [f"Answer: {c['back']}",
                  "Grade it: " + ", ".join(f"{name} (next in {nxt[r]} d)" for name, r in RATINGS.items())]
    _out(args, data, "\n".join(lines))
    return 0


def cmd_grade(args: argparse.Namespace) -> int:
    store = _store(args)
    c = store.card(args.id)
    if not c:
        raise CliError(f"no card #{args.id}")
    rating = RATINGS[args.rating]
    sched = srs.review(c, rating, _today())
    c = store.record_review(args.id, rating, (args.answer or "").strip()[:4000], sched) or c
    _out(args, {"id": args.id, "rating": args.rating, "due": c["due"], "next_in_days": sched["scheduled_days"]},
         f"Graded #{args.id} {args.rating}: next review " +
         ("today" if sched["scheduled_days"] == 0 else f"in {sched['scheduled_days']} day(s) ({c['due']})"))
    return 0


# -- write -----------------------------------------------------------------------------------------
def cmd_ask(args: argparse.Namespace) -> int:
    """A new question (and its topic if it's new). Framing and predictions follow in the app."""
    store = _store(args)
    text = args.question.strip()
    if not 5 <= len(text) <= 500:
        raise CliError("a question is 5-500 characters")
    topic = store.topic_by_name(args.topic) or None
    created_topic = topic is None
    if topic is None:
        if not 1 <= len(args.topic.strip()) <= 80:
            raise CliError("a topic name is 1-80 characters")
        topic = store.add_topic(args.topic, level=args.level)
    q = store.add_question(topic["id"], text, why=(args.why or "")[:2000], known=(args.known or "")[:4000],
                           goal=(args.goal or "")[:2000])
    _out(args, {"question_id": q["id"], "topic_id": topic["id"], "topic_created": created_topic},
         f"Added question #{q['id']} to {'new topic ' if created_topic else ''}{topic['name']}. Next: sharpen it and "
         f"lock your predictions in the app, before reading anything. {_link(f'question:{q['id']}')}")
    return 0


def cmd_research(args: argparse.Namespace) -> int:
    """Write a report (or update one). Progress goes to stderr, so --json stays clean; Ctrl+C stops it."""
    store = _store(args)
    if args.update is not None:
        q = _question(store, args.update)
        if q["mode"] != "research" or not q["report"]:
            raise CliError(f"#{args.update} isn't a finished report")
    else:
        text = (args.question or "").strip()
        if not 3 <= len(text) <= 500:
            raise CliError("give a question of 3-500 characters, or --update ID")
        if len(args.topic.strip()) > 80:
            raise CliError("a topic name is 1-80 characters")
        q = store.add_question(store.report_topic(args.topic)["id"], text, mode="research")
    stop = threading.Event()

    def on_interrupt(*_: Any) -> None:
        print("Stopping…", file=sys.stderr, flush=True)
        stop.set()

    old = signal.signal(signal.SIGINT, on_interrupt)
    try:
        res = report.write(store, q["id"], _complete(), _fetcher(), this_year=_today().year, update=args.update is not None,
                           anyway=args.anyway, note=lambda m: print(m, file=sys.stderr, flush=True), cancelled=stop.is_set)
    except JobError as e:
        kept = "Your report is as it was." if args.update is not None else f"Question #{q['id']} is saved: open it in Scholar to try again."
        raise CliError(f"{e} {kept}") from e
    finally:
        signal.signal(signal.SIGINT, old)
    if not res["rewritten"]:
        print(f"Nothing new since {q['report']['checked_at'][:10]}.", file=sys.stderr, flush=True)
    _show_report(args, store, _question(store, q["id"]), new=res["new"], rewritten=res["rewritten"])
    return 0


def skill_text() -> str:
    root = settings.REPO_ROOT.as_posix()
    cmd = f"uv run -q --project {root} scholar"
    return SKILL_TEMPLATE.read_text(encoding="utf-8").replace("{{CMD}}", cmd).replace("{{ROOT}}", root)


def cmd_install_skill(args: argparse.Namespace) -> int:
    text = skill_text()
    if args.print:
        print(text)
        return 0
    dest = Path(args.dest).expanduser() if args.dest else Path.home() / ".claude" / "skills" / "scholar"
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "SKILL.md").write_text(text, encoding="utf-8")
    _out(args, {"path": str(dest / "SKILL.md")}, f"Installed the Claude Code skill: {dest / 'SKILL.md'}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="machine-readable output")
    ap = argparse.ArgumentParser(prog="scholar", description=__doc__.splitlines()[0])
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    ap.add_argument("--db", type=Path, help="SQLite file (default: .scholar_data/scholar.sqlite3)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("topics", parents=[common], help="list topics")
    p.set_defaults(fn=cmd_topics)
    p = sub.add_parser("questions", parents=[common], help="list questions")
    p.add_argument("--topic", help="topic name or #id")
    p.set_defaults(fn=cmd_questions)
    p = sub.add_parser("show", parents=[common], help="one question: stage, locked guesses, evidence, answer")
    p.add_argument("id", type=lambda s: int(s.lstrip("#")))
    p.set_defaults(fn=cmd_show)
    p = sub.add_parser("today", parents=[common], help="cards due, exercises planned, calibration")
    p.set_defaults(fn=cmd_today)
    p = sub.add_parser("due", parents=[common], help="recall cards due (fronts only)")
    p.add_argument("--topic")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(fn=cmd_due)
    p = sub.add_parser("card", parents=[common], help="one card; --reveal shows the answer and the next intervals")
    p.add_argument("id", type=lambda s: int(s.lstrip("#")))
    p.add_argument("--reveal", action="store_true")
    p.set_defaults(fn=cmd_card)
    p = sub.add_parser("grade", parents=[common], help="record a review: again | hard | good | easy")
    p.add_argument("id", type=lambda s: int(s.lstrip("#")))
    p.add_argument("rating", choices=list(RATINGS))
    p.add_argument("--answer", help="what the learner answered (kept with the review)")
    p.set_defaults(fn=cmd_grade)
    p = sub.add_parser("ask", parents=[common], help="add a question (and its topic if new)")
    p.add_argument("topic")
    p.add_argument("question")
    p.add_argument("--why", help="why it matters to you")
    p.add_argument("--known", help="what you already know or believe")
    p.add_argument("--goal", help="what a good answer would let you do")
    p.add_argument("--level", choices=LEVELS, default="new", help="for a new topic")
    p.set_defaults(fn=cmd_ask)
    p = sub.add_parser("research", parents=[common], help="write a balanced, cited report (no study steps)")
    p.add_argument("question", nargs="?", help="a question or a subject")
    p.add_argument("--topic", default="", help="topic to file it under (default: Research)")
    p.add_argument("--update", type=lambda s: int(s.lstrip("#")), metavar="ID", help="run report ID again and list what's new")
    p.add_argument("--anyway", action="store_true", help="search even if research papers don't seem to cover the subject")
    p.set_defaults(fn=cmd_research)
    p = sub.add_parser("install-skill", parents=[common], help="install the Claude Code skill (~/.claude/skills/scholar)")
    p.add_argument("--dest", help="folder to write SKILL.md into")
    p.add_argument("--print", action="store_true", help="print it instead")
    p.set_defaults(fn=cmd_install_skill)
    return ap


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except (CliError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
