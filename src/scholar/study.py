"""The Claude steps, end to end: gather the material, call Claude, store the result.

`complete` is claude.complete (tests pass a fake with the same signature).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from . import prompts
from .claude import Result, choose_model
from .jobs import JobError
from .sources import model, search
from .sources.net import Fetcher
from .store import Store, now

Complete = Callable[..., Result]


def _call(complete: Complete, system: str, user: str, schema, settings: dict[str, Any], feature: str,
          cancelled: Callable[[], bool] | None = None) -> Result:
    res = complete(system, user, schema, model=choose_model(settings.get("model")), feature=feature,
                   **({"cancelled": cancelled} if cancelled else {}))
    if cancelled and cancelled():
        raise JobError("Stopped.")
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


# -- research --------------------------------------------------------------------------------------

_CITE_RX = re.compile(r"\[(S\d+(?:\s*,\s*S\d+)*)\]")


def _keep_ids(ids: list[str], known: set[str]) -> list[str]:
    return [i for i in dict.fromkeys(i.strip().upper() for i in ids) if i in known]


def _clean_citations(text: str, known: set[str]) -> str:
    """Drop any [S#] Claude cites that it wasn't sent; a bracket left empty disappears."""
    def fix(m: re.Match[str]) -> str:
        ids = _keep_ids(m.group(1).split(","), known)
        return f"[{', '.join(ids)}]" if ids else ""
    return re.sub(r"\s+([.,;])", r"\1", _CITE_RX.sub(fix, text)).strip()


def check_synthesis(syn: dict[str, Any], known: set[str], fallback: str | None) -> tuple[dict[str, Any], int]:
    """Every source id in Claude's answer must be one it was sent. Unknown ids are removed (and counted);
    a finding left with no source is dropped, since a claim without a source can't be shown as evidence."""
    dropped = 0

    def keep(ids: list[str]) -> list[str]:
        nonlocal dropped
        k = _keep_ids(ids, known)
        dropped += len(set(i.strip().upper() for i in ids)) - len(k)
        return k

    before = [i.strip().upper() for m in _CITE_RX.finditer(syn.get("summary", "")) for i in m.group(1).split(",")]
    dropped += sum(1 for i in set(before) if i not in known)
    syn["summary"] = _clean_citations(syn.get("summary", ""), known)
    findings = []
    for f in syn.get("findings") or []:
        f["sources"] = keep(f.get("sources") or [])
        if f["sources"]:
            findings.append(f)
    syn["findings"] = findings
    dis = []
    for d in syn.get("disagreements") or []:
        sides = []
        for side in d.get("sides") or []:
            side["sources"] = keep(side.get("sources") or [])
            if side["sources"]:
                sides.append(side)
        if len(sides) >= 2:
            d["sides"] = sides
            dis.append(d)
    syn["disagreements"] = dis
    ov = syn.get("opposing_view")
    if ov:
        ov["sources"] = keep(ov.get("sources") or [])
        if not ov["sources"]:
            syn["opposing_view"] = None
    reading, seen = [], set()
    for r in syn.get("reading_list") or []:
        sid = (r.get("source") or "").strip().upper()
        if sid in known and sid not in seen:
            r["source"] = sid
            reading.append(r)
            seen.add(sid)
        elif sid not in known:
            dropped += 1
    if reading and not any(r["role"] == "start_here" for r in reading):
        reading[0]["role"] = "start_here"
    if not reading and fallback:
        reading = [{"source": fallback, "role": "start_here", "why": "The most relevant source found.", "minutes": 15}]
    syn["reading_list"] = reading
    syn["appraisals"] = [a for a in syn.get("appraisals") or [] if (a.get("source") or "").strip().upper() in known]
    return syn, dropped


@dataclass
class Gathered:
    """One search run: what Claude may read (labelled S1..Sn), how to link it to the question, and the search report."""
    sent: list[tuple[str, dict[str, Any]]]
    links: list[dict[str, Any]]
    outcome: search.Outcome
    report: dict[str, Any]


def gather(store: Store, queries: list[prompts.SearchQuery], domains: list[str], orientation: str, fetcher: Fetcher,
           settings: dict[str, Any], *, this_year: int, note: Callable[[str], None],
           cancelled: Callable[[], bool], shortlist: int = search.SHORTLIST, after: Gathered | None = None,
           seeds: list[tuple[str, list[model.Candidate]]] | None = None) -> Gathered:
    """Run the searches, check for retractions and store the shortlist. Shared by the study path and research
    reports. Nothing is linked to the question yet: that waits until Claude has read the sources, so a stopped or
    failed run leaves the question's earlier sources and their S-numbers alone.
    `after`: an earlier round, whose sources aren't repeated and whose S-numbers these carry on from. `seeds`: works found
    by following a review."""
    first = len(after.sent) if after else 0
    outcome = search.run(fetcher, search.Plan([x.text for x in queries], list(domains), orientation, seeds or []),
                         shortlist=shortlist, already=after.outcome.shortlist if after else None,
                         keys={"openalex": settings.get("openalex_key", ""), "s2": settings.get("s2_key", ""),
                               "tavily": settings.get("tavily_key", "") if settings.get("web_sources") else ""},
                         this_year=this_year, note=note, cancelled=cancelled)
    if cancelled():
        raise JobError("Stopped.")
    sent: list[tuple[str, dict[str, Any]]] = []
    links = []
    for i, c in enumerate(outcome.shortlist, start=first):
        tier = model.tier_of(c)
        values = {**c.to_dict(), "tier": tier, "flags": model.flags(c, tier, this_year)}
        sid = store.upsert_source(values)
        label = f"S{i + 1}"
        links.append({"source_id": sid, "label": label, "rank": i, "queries": c.queries})
        sent.append((label, {**values, "id": sid}))
    report = {
        "queries": [{"text": x.text, "angle": x.angle, "found": outcome.query_found[i], "ran": outcome.query_ran[i]}
                    for i, x in enumerate(queries)],
        "domains": list(domains),
        "providers": outcome.providers,
        "excluded": outcome.excluded,
        "overview": outcome.overview,
        "total_found": outcome.total_found,
        "shortlisted": len(sent),
        "checked_updates": outcome.checked_updates,
        "searched_at": now(),
    }
    return Gathered(sent, links, outcome, report)


def failed_services(outcome: search.Outcome) -> list[str]:
    return [f"{search.PROVIDER_NAMES[n]}: {r['note']}" for n, r in outcome.providers.items() if r["status"] == "failed"]


def link_and_appraise(store: Store, qid: int, g: Gathered, appraisals: list[dict[str, Any]]) -> None:
    store.link_sources(qid, g.links)
    by_label = dict(g.sent)
    for a in appraisals:
        s = by_label.get(a["source"].strip().upper())
        if not s:
            continue
        store.set_appraisal(qid, s["id"], a)
        if s["tier"] == "unknown" and a.get("design") and a["design"] != "unknown":
            store.set_source_tier(s["id"], a["design"])


def research(store: Store, qid: int, complete: Complete, fetcher: Fetcher, *, this_year: int,
             note: Callable[[str], None] = lambda _m: None, cancelled: Callable[[], bool] = lambda: False) -> dict[str, Any]:
    q = store.question(qid)
    if not q:
        raise JobError("That question no longer exists.")
    topic = store.topic(q["topic_id"]) or {"name": q["topic_name"], "level": "new"}
    settings = store.settings()

    note("Planning the searches")
    res = _call(complete, prompts.plan_system(settings), prompts.plan_user(topic, q), prompts.ResearchPlan, settings, "plan",
                cancelled)
    plan_v: prompts.ResearchPlan = res.value  # type: ignore[assignment]
    queries = [x for x in plan_v.queries if x.text.strip()][:6]
    if not queries:
        raise JobError("Claude didn't suggest any searches. Try again.")

    g = gather(store, queries, list(plan_v.domains), plan_v.orientation.strip(), fetcher, settings, this_year=this_year,
               note=note, cancelled=cancelled)
    sent = g.sent
    if not sent:
        failed = failed_services(g.outcome)
        raise JobError("No sources found." + (" " + "; ".join(failed) if failed else " Try rewording the question."))

    note(f"Claude is reading {len(sent)} abstracts")
    res = _call(complete, prompts.synth_system(settings, topic.get("level", "new")),
                prompts.synth_user(topic, q, sent), prompts.Synthesis, settings, "synthesise",
                cancelled)
    known = {label for label, _ in sent}
    syn, dropped = check_synthesis(res.value.model_dump(), known, sent[0][0])  # type: ignore[union-attr]
    syn["model"] = res.model
    syn["dropped_citations"] = dropped

    link_and_appraise(store, qid, g, syn["appraisals"])
    store.update_question(qid, {"research": g.report, "synthesis": syn,
                                **({"stage": "research"} if q["stage"] in ("frame", "predict") else {})})
    return {"question_id": qid, "sources": len(sent), "dropped_citations": dropped}


# -- exercises (Do) --------------------------------------------------------------------------------

MAX_EXERCISES = 30  # per question, so "suggest more" can't grow without end


def check_exercise(ex: dict[str, Any], known: set[str]) -> tuple[dict[str, Any], int]:
    """Keep only source ids Claude was sent, in the list and in the text; returns the number dropped."""
    ids = [i.strip().upper() for i in ex.get("sources") or []]
    cited = {i.strip().upper() for f in ("why", "check", "solution") for m in _CITE_RX.finditer(ex.get(f) or "")
             for i in m.group(1).split(",")}
    dropped = len({i for i in set(ids) | cited if i not in known})
    ex["sources"] = _keep_ids(ids, known)
    for f in ("why", "check", "solution"):
        ex[f] = _clean_citations(ex.get(f) or "", known)
    return ex, dropped


def exercises(store: Store, qid: int, complete: Complete, *, wishes: str = "", kinds: list[str] | None = None,
              count: int = 4, replace: bool = True, note: Callable[[str], None] = lambda _m: None) -> dict[str, Any]:
    q = store.question(qid)
    if not q:
        raise JobError("That question no longer exists.")
    if not q.get("synthesis"):
        raise JobError("Find sources first: exercises are built from what they say.")
    topic = store.topic(q["topic_id"]) or {"name": q["topic_name"], "level": "new"}
    settings = store.settings()
    sources = store.question_sources(qid)
    existing = store.exercises(qid)
    keep = [e for e in existing if not (replace and e["status"] == "suggested" and e["origin"] == "claude")]
    count = max(1, min(count, MAX_EXERCISES - len(keep)))
    if len(keep) >= MAX_EXERCISES:
        raise JobError(f"This question already has {len(keep)} exercises. Remove some first.")

    note("Designing exercises")
    res = _call(complete, prompts.exercise_system(settings, topic.get("level", "new")),
                prompts.exercise_user(topic, q, sources, keep, wishes, kinds or [], count),
                prompts.ExerciseSet, settings, "exercises")
    known = {s["label"] for s in sources if s.get("label")}
    items, dropped = [], 0
    for ex in res.value.model_dump()["exercises"][:count]:  # type: ignore[union-attr]
        ex, d = check_exercise(ex, known)
        dropped += d
        steps = [s.strip() for s in ex["steps"] if s.strip()]
        if not ex["title"].strip() or not steps:
            continue
        items.append({"origin": "claude", "kind": ex["kind"], "title": ex["title"].strip()[:200], "why": ex["why"],
                      "steps": steps[:12], "materials": [m.strip() for m in ex["materials"] if m.strip()][:12],
                      "minutes": max(1, min(int(ex["minutes"] or 10), 600)), "difficulty": ex["difficulty"],
                      "check_text": ex["check"], "solution": ex["solution"], "sources": ex["sources"]})
    if not items:
        raise JobError("Claude didn't suggest any usable exercises. Try again.")
    ids = store.add_exercises(qid, items, replace_suggested=replace)
    if q["stage"] in ("frame", "predict", "research"):
        store.update_question(qid, {"stage": "do"})
    return {"question_id": qid, "exercises": ids, "dropped_citations": dropped}


def feedback(store: Store, eid: int, complete: Complete, note: Callable[[str], None] = lambda _m: None) -> dict[str, Any]:
    ex = store.exercise(eid)
    if not ex:
        raise JobError("That exercise no longer exists.")
    q = store.question(ex["question_id"])
    if not q:
        raise JobError("That question no longer exists.")
    if not (ex["did"].strip() or ex["result"].strip()):
        raise JobError("Write what you did and what happened first.")
    topic = store.topic(q["topic_id"]) or {"name": q["topic_name"], "level": "new"}
    settings = store.settings()
    sources = store.question_sources(q["id"])
    note("Reading your log")
    res = _call(complete, prompts.feedback_system(settings, topic.get("level", "new")),
                prompts.feedback_user(topic, q, ex, sources), prompts.Feedback, settings, "feedback")
    known = {s["label"] for s in sources if s.get("label")}
    fb = res.value.model_dump()  # type: ignore[union-attr]
    for f in ("summary", "against_evidence", "next_step", "takeaway"):
        fb[f] = _clean_citations(fb.get(f) or "", known)
    fb["model"] = res.model
    fb["at"] = now()
    store.update_exercise(eid, {"feedback": fb})
    return {"question_id": q["id"], "exercise_id": eid}


# -- remember: recall, teach, review ---------------------------------------------------------------

MAX_CARDS_PER_ATTEMPT = 8


def _check_items(items: list[dict[str, Any]], known: set[str], text_fields: tuple[str, ...]) -> tuple[list[dict[str, Any]], int]:
    """Keep known source ids; drop an item whose only sources were invented (an unsupported claim)."""
    out, dropped = [], 0
    for it in items:
        ids = [i.strip().upper() for i in it.get("sources") or []]
        kept = _keep_ids(ids, known)
        dropped += len(set(ids)) - len(kept)
        for f in text_fields:
            before = {i.strip().upper() for m in _CITE_RX.finditer(it.get(f) or "") for i in m.group(1).split(",")}
            dropped += len({i for i in before if i not in known} - set(ids))
            it[f] = _clean_citations(it.get(f) or "", known)
        if ids and not kept:
            continue
        it["sources"] = kept
        out.append(it)
    return out, dropped


def _cards(drafts: list[dict[str, Any]], known: set[str], origin: str) -> tuple[list[dict[str, Any]], int]:
    cards, dropped = _check_items(drafts, known, ("back",))
    out = [{"front": c["front"].strip()[:500], "back": c["back"].strip()[:1000], "sources": c["sources"], "origin": origin}
           for c in cards if c["front"].strip() and c["back"].strip()]
    return out[:MAX_CARDS_PER_ATTEMPT], dropped


def mark_attempt(store: Store, aid: int, complete: Complete, *, today: str,
                 note: Callable[[str], None] = lambda _m: None) -> dict[str, Any]:
    """Claude marks a recall or critiques a teach-back; its cards go straight into review (due today)."""
    a = store.attempt(aid)
    if not a:
        raise JobError("That attempt no longer exists.")
    q = store.question(a["question_id"])
    if not q:
        raise JobError("That question no longer exists.")
    if not q.get("synthesis"):
        raise JobError("Find sources first: your writing is checked against what they say.")
    topic = store.topic(q["topic_id"]) or {"name": q["topic_name"], "level": "new"}
    level = topic.get("level", "new")
    settings = store.settings()
    sources = store.question_sources(q["id"])
    known = {s["label"] for s in sources if s.get("label")}
    # Cards this attempt made that you haven't reviewed are remade; the rest are ones you already have.
    have = [c["front"] for c in store.cards(q["id"]) if not (c["attempt_id"] == aid and not c["reps"])][:60]
    if a["kind"] == "recall":
        note("Marking what you remembered")
        res = _call(complete, prompts.recall_system(settings, level),
                    prompts.recall_user(topic, q, sources, a["text"], store.exercises(q["id"]), have),
                    prompts.RecallMarking, settings, "recall")
        m = res.value.model_dump()  # type: ignore[union-attr]
        m["score"] = max(0, min(100, int(m["score"])))
        m["covered"], d1 = _check_items(m["covered"], known, ())
        m["missed"], d2 = _check_items(m["missed"], known, ())
        m["wrong"], d3 = _check_items(m["wrong"], known, ("correction",))
        dropped = d1 + d2 + d3
    else:
        note("Reading your explanation")
        res = _call(complete, prompts.teach_system(settings, level),
                    prompts.teach_user(topic, q, sources, a["text"], a["persona"], have),
                    prompts.TeachCritique, settings, "teach")
        m = res.value.model_dump()  # type: ignore[union-attr]
        m["clarity"] = max(1, min(5, int(m["clarity"])))
        m["errors"], dropped = _check_items(m["errors"], known, ("correction",))
    summary_ids = {i.strip().upper() for x in _CITE_RX.finditer(m.get("summary") or "") for i in x.group(1).split(",")}
    dropped += len(summary_ids - known)
    m["summary"] = _clean_citations(m.get("summary") or "", known)
    cards, d = _cards(m.pop("cards"), known, a["kind"])
    dropped += d
    # A re-mark replaces the cards this attempt made that you haven't reviewed yet.
    for c in store.cards(q["id"]):
        if c["attempt_id"] == aid and not c["reps"]:
            store.delete_card(c["id"])
    ids = store.add_cards(q["id"], cards, today, attempt_id=aid)
    m.update(model=res.model, dropped_citations=dropped, card_ids=ids)
    store.set_marking(aid, m)
    order = ("frame", "predict", "research", "do", "recall", "teach")
    if a["kind"] in order and q["stage"] in order and order.index(q["stage"]) < order.index(a["kind"]):
        store.update_question(q["id"], {"stage": a["kind"]})
    return {"question_id": q["id"], "attempt_id": aid, "cards": len(ids), "dropped_citations": dropped}


def check_card(store: Store, cid: int, answer: str, complete: Complete,
               note: Callable[[str], None] = lambda _m: None) -> dict[str, Any]:
    c = store.card(cid)
    if not c:
        raise JobError("That card no longer exists.")
    settings = store.settings()
    note("Checking your answer")
    res = _call(complete, prompts.check_system(settings), prompts.check_user(c, answer), prompts.CardCheck, settings, "check")
    out = res.value.model_dump()  # type: ignore[union-attr]
    out["rating"] = max(1, min(4, int(out["rating"])))
    out["feedback"] = _clean_citations(out["feedback"], set(c["sources"]))
    return {"card_id": cid, **out}


# -- answer: the reveal ----------------------------------------------------------------------------

OUTCOME = {"right": 1.0, "partly": 0.5, "wrong": 0.0}  # "unclear" doesn't count towards calibration


def calibration(checks: list[dict[str, Any]]) -> dict[str, Any] | None:
    """How well confidence matched outcomes, over predictions that had a confidence and a clear verdict.
    Brier score: mean (confidence - outcome)^2; 0 is perfect, 0.25 is what always saying 50 % scores."""
    pts = [(c["confidence"] / 100, OUTCOME[c["verdict"]]) for c in checks
           if c.get("confidence") and c.get("verdict") in OUTCOME]
    if not pts:
        return None
    n = len(pts)
    return {"n": n, "mean_confidence": round(100 * sum(p for p, _ in pts) / n),
            "hit_rate": round(100 * sum(o for _, o in pts) / n),
            "brier": round(sum((p - o) ** 2 for p, o in pts) / n, 3)}


def all_checks(store: Store) -> list[dict[str, Any]]:
    """Every checked prediction that counts towards your calibration: not the ones made after reading a report."""
    return [c for q in store.questions() if not q["answer_seen_at"]
            for c in (q.get("answer_review") or {}).get("predictions") or []]


def review_answer(store: Store, qid: int, complete: Complete, note: Callable[[str], None] = lambda _m: None) -> dict[str, Any]:
    q = store.question(qid)
    if not q:
        raise JobError("That question no longer exists.")
    if not q.get("synthesis"):
        raise JobError("Find sources first: your answer is compared with what they say.")
    if len(q["answer"].strip()) < 20:
        raise JobError("Write your answer first.")
    topic = store.topic(q["topic_id"]) or {"name": q["topic_name"], "level": "new"}
    settings = store.settings()
    sources = store.question_sources(qid)
    known = {s["label"] for s in sources if s.get("label")}
    note("Comparing with your predictions")
    res = _call(complete, prompts.answer_system(settings, topic.get("level", "new")),
                prompts.answer_user(topic, q, sources, q["answer"], store.exercises(qid)),
                prompts.AnswerReview, settings, "answer")
    r = res.value.model_dump()  # type: ignore[union-attr]
    # Claude's verdicts are matched back to your locked guesses by id; the guess shown is always yours, never Claude's.
    by_id = {c["id"].strip().lower(): c for c in r["predictions"]}
    checks = []
    for pid, prompt, guess, conf in prompts.prediction_items(q):
        c = by_id.get(pid.lower())
        if not c:
            continue
        checks.append({"id": pid, "prompt": prompt, "guess": guess, "confidence": conf, "verdict": c["verdict"],
                       "evidence": _clean_citations(c["evidence"], known), "note": c["note"]})
    r["predictions"] = checks
    for f in ("answer_feedback", "biggest_shift"):
        r[f] = _clean_citations(r.get(f) or "", known)
    r["missing"] = [_clean_citations(m, known) for m in r["missing"] if m.strip()]
    r["follow_ups"] = [{**f, "why": _clean_citations(f["why"], known), "added_id": None}
                       for f in r["follow_ups"][:6] if f["question"].strip()]
    # Guesses made after reading a report say nothing about how good your guesses are.
    r.update(calibration=None if q["answer_seen_at"] else calibration(checks), model=res.model, at=now())
    store.update_question(qid, {"answer_review": r, "answered_at": now(), "stage": "answered"})
    return {"question_id": qid}
