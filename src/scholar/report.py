"""Research reports: a question in, a balanced cited answer out, with no study steps.

It runs the same pipeline as the study path (study.gather, study.check_synthesis): Claude plans the searches, the
backend runs them, and every citation is checked. A report goes further than the study path in three ways:

- a second round: Claude reads the abstracts, names what's missing and asks for up to MAX_EXTRA more searches, and the
  best review is followed to the papers it cites and those that cite it (sources/follow.py). One extra round, never more.
- full papers: the most important ones are read in full where there's a free, official copy (sources/fulltext.py).
- a claim check: another Claude call sees only each claim and its passages, and what doesn't hold up goes (claims.py).

What this module adds is the part that shouldn't be left to Claude's judgement:

- neutral_question: the wording that gets researched. The words as typed never reach the call that writes the answer.
- balanced_queries: there is always a search for contrary evidence and one for systematic reviews.
- evidence_lines: papers sharing authors or data, and reviews pooling the same studies, count as one line of evidence.
- confidence_limits: the highest confidence the evidence allows, whatever Claude said, with the reasons.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from . import claims, overlap, prompts, study
from .jobs import JobError
from .sources import follow, fulltext, model, search
from .sources.net import Fetcher
from .store import Store, now

MAX_QUERIES = 6
MAX_EXTRA = 3        # searches in the second round
EXTRA_SOURCES = 10   # new sources the second round may add
MAX_PICKS = 6        # papers Claude chooses to read in full; the rest of fulltext.MAX_READ go by rank
LEVELS = ("none", "low", "medium", "high")
LEVEL_LABEL = {"none": "No good evidence", "low": "Low confidence", "medium": "Medium confidence", "high": "High confidence"}
STRENGTHS = ("limited", "moderate", "strong")
STRENGTH_LIMIT = {"none": "limited", "low": "limited", "medium": "moderate", "high": "strong"}
POOLED = ("synthesis", "guideline")
NO_EVIDENCE = "No good evidence was found that answers this."
NOT_COVERED = ("This isn't a question that research papers answer, so Scholar didn't stretch weak ones to fit. "
               "It searches scholarly databases, which don't cover subjects like this.")

# -- the question ----------------------------------------------------------------------------------

_LOADED = r"(?:bad|worse|worst|harmful|dangerous|toxic|poison(?:ous)?|deadly|evil|useless|pointless|overrated|stupid|great|better|best|superior|amazing|good)"
_LEADING = [
    r"\b(?:isn't|isnt|aren't|arent|doesn't|doesnt|don't|dont|won't|can't|shouldn't|wasn't)\s+(?:it|they|that|this|there|we|you)\b",
    r",\s*right\s*\??\s*$",
    r"\b(?:prove|proves|proof)\s+that\b",
    r"\bhow\s+(?:bad|harmful|dangerous|toxic|useless|amazing|great|terrible)\b",
    rf"\bwhy\s+(?:is|are|was|were)\b.*\b{_LOADED}\b",
    rf"^\s*why\b(?!\s+(?:do|does|did|would|might|can|could)\b).*\b{_LOADED}\b",
    r"\bwhy\s+(?:doesn't|don't|won't|can't|shouldn't|should|do\s+people\s+(?:still\s+)?(?:fall|believe))\b",
    r"\b(?:scam|hoax|myth|debunk\w*|cover[- ]?up|miracle|brainwash\w*|sheeple|so-called|big\s+pharma)\b",
    r"\b(?:obviously|clearly|surely|undeniabl[ey]|everyone\s+knows|the\s+truth\s+about|admit(?:s|ted)?)\b",
]
_LEADING_RX = [re.compile(p, re.I) for p in _LEADING]


def leading_signs(text: str) -> list[str]:
    """Wording that plainly presumes an answer. Deliberately short: Claude judges the subtle cases, and this
    catches one that slips through."""
    text = text.replace("’", "'")
    return [m.group(0).strip(" ,") for rx in _LEADING_RX if (m := rx.search(text))]


def neutral_question(asked: str, plan: prompts.ReportPlan) -> str:
    """The wording to research: Claude's neutral one, unless it still leans. Then a plain question built from the
    core search words, so nothing of the leaning phrasing is left."""
    neutral = " ".join(plan.neutral_question.split())[:500]
    if len(neutral) >= 3 and not leading_signs(neutral):
        return neutral
    if not neutral and not plan.leading and not leading_signs(asked):
        return asked.strip()
    core = next((x.text.strip() for x in plan.queries if x.angle in ("core", "technical") and x.text.strip()), "")
    if not core or leading_signs(core):
        raise JobError("Scholar couldn't put this question neutrally. Try wording it so either answer is possible.")
    return f"What does research show, for and against, about {core}?"[:500]


def balanced_queries(queries: list[prompts.SearchQuery]) -> list[prompts.SearchQuery]:
    """At most MAX_QUERIES, always with one search for contrary evidence and one for systematic reviews: added if
    Claude left them out, and never the ones cut."""
    qs = [prompts.SearchQuery(text=" ".join(x.text.split()), angle=x.angle) for x in queries if x.text.strip()]
    if not qs:
        return []
    base = next((x for x in qs if x.angle == "core"), qs[0])
    subject = " ".join(base.text.split()[:5])
    contrary = next((x for x in qs if x.angle == "contrasting"), None) or prompts.SearchQuery(
        text=f"{subject} no effect", angle="contrasting")
    review = next((x for x in qs if x.angle == "review"), None) or prompts.SearchQuery(text=subject, angle="review")
    if not re.search(r"systematic review|meta-?\s?analys", review.text, re.I):
        review = prompts.SearchQuery(text=f"{review.text} systematic review", angle="review")
    rest = [x for x in qs if x.angle != "review" and x is not contrary]
    return [*rest[:MAX_QUERIES - 2], contrary, review]


# -- how far the evidence goes ----------------------------------------------------------------------

def _tier(s: dict[str, Any]) -> str:
    t = s.get("tier") or "unknown"
    return t if t != "unknown" else (s.get("appraisal") or {}).get("design") or "unknown"


def review_overlaps(sources: dict[str, dict[str, Any]]) -> dict[tuple[str, str], overlap.Overlap]:
    """How far each pair of reviews pools the same studies, for the pairs where that could be checked."""
    reviews = [x for x, s in sources.items() if _tier(s) in POOLED]
    pairs = ((a, b, overlap.compare(sources[a], sources[b])) for i, a in enumerate(reviews) for b in reviews[i + 1:])
    return {(a, b): o for a, b, o in pairs if o}


def evidence_lines(sources: dict[str, dict[str, Any]], same_data: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every source in exactly one line of evidence: [{sources, why}]. Papers are joined when they share a team
    (model.same_team), when they're reviews that pool many of the same studies (overlap.py), both checked here, or
    when Claude says they rest on the same data."""
    labels = list(sources)
    parent = {x: x for x in labels}
    why: list[tuple[str, str]] = []

    def root(x: str) -> str:
        while parent[x] != x:
            x = parent[x]
        return x

    def join(a: str, b: str, reason: str) -> None:
        why.append((a, reason))
        ra, rb = root(a), root(b)
        if ra != rb:
            parent[rb] = ra

    for i, a in enumerate(labels):
        for b in labels[i + 1:]:
            if model.same_team(sources[a].get("author_keys") or [], sources[b].get("author_keys") or []):
                join(a, b, "some of the same authors")
    for (a, b), o in review_overlaps(sources).items():
        if o.high:
            join(a, b, f"between {a} and {b}, {o.text}")
    for g in same_data:
        ids = study._keep_ids(g.get("sources") or [], set(labels))
        for b in ids[1:]:
            join(ids[0], b, (g.get("why") or "the same data").strip().rstrip("."))
    out = []
    for r in dict.fromkeys(root(x) for x in labels):
        members = [x for x in labels if root(x) == r]
        out.append({"sources": members, "why": "; ".join(dict.fromkeys(w for x, w in why if x in members))})
    return out


def _cite(ids: list[str]) -> str:
    return f"[{', '.join(ids)}]"


def confidence_limits(basis: list[str], sources: dict[str, dict[str, Any]], lines: list[dict[str, Any]], *,
                      consensus: str = "", contrary_ran: bool = True) -> list[dict[str, str]]:
    """What the evidence under an answer allows at most: [{code, max, text}], one per rule that applies.
    `basis`: the ids the answer rests on. `sources`: id -> source, with its appraisal under "appraisal"."""
    def appraisal(x: str) -> dict[str, Any]:
        return sources[x].get("appraisal") or {}

    def tier(x: str) -> str:
        return _tier(sources[x])

    def company(x: str) -> bool:
        return bool(appraisal(x).get("company_funded")) or any(f["code"] == "industry" for f in sources[x].get("flags") or [])

    out: list[dict[str, str]] = []

    def limit(code: str, most: str, text: str) -> None:
        out.append({"code": code, "max": most, "text": text})

    usable = [x for x in basis if x in sources and tier(x) != "web" and appraisal(x).get("relevance") != 1
              and not any(f["kind"] == "danger" for f in sources[x].get("flags") or [])]
    if not usable:
        limit("no_support", "none", "None of the sources found directly supports an answer.")
        return out
    under = [g for g in lines if set(g["sources"]) & set(usable)]
    if len(under) == 1:
        pooled = [x for x in usable if tier(x) in POOLED]
        if len(pooled) > 1:
            limit("one_review", "medium", f"The reviews it rests on {_cite(pooled)} count as one, not as independent evidence: "
                                          f"{under[0]['why'] or 'they rest on the same data'}.")
        elif pooled:
            limit("one_review", "medium", f"It rests on one review {_cite(pooled)}, with nothing independent beside it.")
        elif len(usable) == 1:
            limit("one_study", "low", f"It rests on one study {_cite(usable)}.")
        else:
            limit("one_study", "low", f"{_cite(usable)} count as one study: {under[0]['why'] or 'the same authors or data'}.")
    elif all(tier(x) in POOLED for x in usable):
        line = {x: i for i, g in enumerate(under) for x in g["sources"]}
        checked = review_overlaps({x: sources[x] for x in usable})
        if not any(line[a] != line[b] for a, b in checked):
            limit("review_overlap", "medium", f"It rests only on reviews {_cite(usable)}. Reviews of one question often pool the same "
                                              "studies, and how far these do couldn't be checked, so they don't count as independent.")
    if all(tier(x) == "preprint" or sources[x].get("venue_type") == "preprint-server" for x in usable):
        limit("preprints", "low", "It rests only on preprints, which haven't been peer-reviewed.")
    if all(company(x) for x in usable):
        limit("industry", "low", "It rests only on research paid for by companies.")
    if all(tier(x) in ("case", "opinion") for x in usable):
        limit("weak_design", "low", "It rests only on case reports or opinion pieces.")
    if not any(sources[x].get("abstract") or sources[x].get("tldr") or sources[x].get("full_text") for x in usable):
        limit("titles", "low", "Only the titles could be read: no abstracts were available.")
    elif not (full := [x for x in usable if sources[x].get("full_text")]):
        limit("abstracts", "medium", "Only abstracts were read, not the full papers.")
    elif len(under) > 1 and sum(1 for g in under if set(g["sources"]) & set(full)) < 2:
        limit("one_full_text", "medium", f"Only {_cite(full)} could be read in full. What stands beside it was read only as "
                                         "abstracts.")
    if consensus == "mixed":
        limit("mixed", "medium", "Good sources disagree.")
    elif consensus == "weak":
        limit("weak", "low", "The evidence found is thin overall.")
    elif consensus == "none":
        limit("none", "none", "The sources found don't address the question.")
    if not contrary_ran:
        limit("no_contrary", "low", "The search for contrary evidence failed, so this could be one-sided. Try Update later.")
    return out


def capped(level: str, limits: list[dict[str, str]], order: tuple[str, ...] = LEVELS) -> str:
    return min([level, *(x["max"] for x in limits)], key=order.index)


# -- putting it together -----------------------------------------------------------------------------

_FINDING_LIMITS = ("no_support", "one_study", "one_review", "review_overlap", "preprints", "industry", "weak_design", "titles")
UNCHECKED_ANSWER = "The short answer Claude first wrote didn't hold up when it was checked. The best supported finding is this one."


def check_report(raw: dict[str, Any], sent: list[tuple[str, dict[str, Any]]], *,
                 contrary_ran: bool) -> tuple[dict[str, Any], dict[str, Any]]:
    """Claude's report after every rule: (synthesis in the study path's shape, what the report adds)."""
    by_label = dict(sent)
    known = set(by_label)
    syn, dropped = study.check_synthesis(raw, known, sent[0][0] if sent else None)

    def clean(text: str) -> str:
        nonlocal dropped
        dropped += len({i.strip().upper() for m in study._CITE_RX.finditer(text or "") for i in m.group(1).split(",")} - known)
        return study._clean_citations(text or "", known)

    for a in syn["appraisals"]:
        a["source"] = a["source"].strip().upper()
    appraisals = {a["source"]: a for a in syn["appraisals"]}
    sources = {x: {**s, "appraisal": appraisals.get(x)} for x, s in sent}
    lines = evidence_lines({x: s for x, s in sources.items() if s["tier"] != "web"}, syn.pop("same_data"))

    def research_only(ids: list[str]) -> bool:
        return any(sources[i]["tier"] != "web" for i in ids)

    findings = []
    for f in syn["findings"]:
        if not research_only(f["sources"]):
            continue  # a web page can't carry a finding
        f["claim"], f["caveat"] = clean(f["claim"]), clean(f["caveat"])
        limits = [x for x in confidence_limits(f["sources"], sources, lines) if x["code"] in _FINDING_LIMITS]
        most = min([STRENGTH_LIMIT[x["max"]] for x in limits] or ["strong"], key=STRENGTHS.index)
        f["strength"] = min(f["strength"], most, key=STRENGTHS.index)
        findings.append(f)

    def rank(f: dict[str, Any]) -> tuple[int, float]:
        return (-STRENGTHS.index(f["strength"]), -max(model.TIER_WEIGHT[sources[i]["tier"]] for i in f["sources"]))

    syn["findings"] = sorted(findings, key=rank)
    ov = syn.get("opposing_view")
    if ov and not research_only(ov["sources"]):
        ov = syn["opposing_view"] = None
    if ov:
        ov["position"], ov["why_it_matters"] = clean(ov["position"]), clean(ov["why_it_matters"])
    for d in syn["disagreements"]:
        d["point"], d["why"] = clean(d["point"]), clean(d["why"])
        for side in d["sides"]:
            side["position"] = clean(side["position"])
    syn["gaps"] = [clean(g) for g in syn["gaps"]]
    syn["claims_vs_evidence"] = clean(syn.get("claims_vs_evidence") or "")

    answer = clean(syn.pop("short_answer"))
    named = syn.pop("answer_sources")
    replaced = not answer and syn["findings"] and syn["confidence"] != "none"
    if replaced:  # nothing of the answer survived the claim check: say so, and give the best finding that did
        top = syn["findings"][0]
        answer, named = f"{UNCHECKED_ANSWER} {claims._cite(top['claim'], top['sources'])}", top["sources"]
    dropped += len({i.strip().upper() for i in named} - known)
    basis = study._keep_ids(named, known) or study._keep_ids(
        [i for m in study._CITE_RX.finditer(answer) for i in m.group(1).split(",")], known)
    if ov:  # the case against an answer can't also be what supports it, unless there's nothing else
        basis = [i for i in basis if i not in ov["sources"]] or basis
    claimed = syn.pop("confidence")
    limits = confidence_limits(basis, sources, lines, consensus=syn["consensus"], contrary_ran=contrary_ran)
    if replaced:
        limits.append({"code": "answer_replaced", "max": "low", "text": "The first answer wasn't supported by the sources it cited."})
    level = capped(claimed, limits)
    if not answer or (level == "none" and claimed != "none"):
        answer, level = NO_EVIDENCE, "none"  # Claude may have given an answer, but nothing usable stands behind it
    reason = clean(syn.pop("confidence_reason"))

    cited = {i for f in syn["findings"] for i in f["sources"]} | set(basis) | set(ov["sources"] if ov else [])
    cited |= {i for d in syn["disagreements"] for side in d["sides"] for i in side["sources"]}
    cited |= {i.strip() for m in study._CITE_RX.finditer(answer) for i in m.group(1).split(",")}
    dated = [(s.get("published") or str(s.get("year") or ""), x) for x, s in sources.items() if s["tier"] != "web"]
    newest = max((d for d in dated if d[0]), default=None)
    extra = {
        "answer": answer, "confidence": level, "claimed": claimed, "reason": reason, "limits": limits,
        "would_change": [clean(x) for x in syn.pop("would_change") if x.strip()],
        "basis": basis, "lines": [g for g in lines if len(g["sources"]) > 1],
        "used": [x for x, _ in sent if x in cited],
        # Many records only know the year and say 1 January.
        "newest": {"label": newest[1], "date": newest[0].removesuffix("-01-01")} if newest else None,
    }
    syn["dropped_citations"] = dropped
    return syn, extra


def _signature(c: dict[str, Any]) -> list[str]:
    """Ways to recognise the same work later: its key and, for a distinctive title, the title."""
    t = model.norm_title(c["title"])
    return [c["key"], *([t] if len(t) >= 25 else [])]


def _alerts(old_sources: list[dict[str, Any]], g: study.Gathered) -> list[dict[str, str]]:
    """Papers the last report read that have since been retracted or drawn an expression of concern."""
    bad = {}
    for e in g.outcome.excluded:
        for k in (model.norm_doi(e["doi"]), model.norm_title(e["title"])):
            if k:
                bad[k] = e["reason"]
    for _, s in g.sent:
        if any(f["code"] == "concern" for f in s["flags"]):
            bad[s["key"]] = "expression of concern"
    out = []
    for s in old_sources:
        reason = next((bad[k] for k in (model.norm_doi(s["doi"]), model.norm_title(s["title"]), s["key"]) if k in bad), None)
        if reason and not any(f["kind"] == "danger" for f in s["flags"]):
            out.append({"title": s["title"], "reason": reason})
    return out


# -- the steps ---------------------------------------------------------------------------------------

class Meter:
    """`complete`, counting what a report costs: the calls and their tokens, never what was in them."""

    def __init__(self, complete: study.Complete):
        self.complete = complete
        self.steps: list[dict[str, Any]] = []

    def __call__(self, *args: Any, **kw: Any) -> Any:
        res = self.complete(*args, **kw)

        def n(*keys: str) -> int:
            return sum(int(v) for k in keys if isinstance(v := res.usage.get(k), int | float) and v > 0)

        self.steps.append({"step": kw.get("feature", ""), "input": n("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"),
                           "output": n("output_tokens")})
        return res

    def total(self) -> dict[str, Any]:
        return {"calls": len(self.steps), "input_tokens": sum(x["input"] for x in self.steps),
                "output_tokens": sum(x["output"] for x in self.steps), "steps": self.steps}


def extra_queries(found: list[prompts.SearchQuery], already: list[prompts.SearchQuery]) -> list[prompts.SearchQuery]:
    """At most MAX_EXTRA, none of them blank, repeated or leaning towards an answer."""
    seen = {x.text.lower() for x in already}
    out = []
    for x in found:
        text = " ".join(x.text.split())[:200]
        if text and text.lower() not in seen and not leading_signs(text):
            seen.add(text.lower())
            out.append(prompts.SearchQuery(text=text, angle=x.angle))
    return out[:MAX_EXTRA]


def best_review(named: str, g: study.Gathered) -> model.Candidate | None:
    """The review to follow: Claude's choice if it's a review, else the highest ranked systematic review, else any review."""
    works = {label: (s, c) for (label, s), c in zip(g.sent, g.outcome.shortlist, strict=True)}
    s, c = works.get(named.strip().upper(), ({}, None))
    if c and s["tier"] in (*POOLED, "review"):
        return c
    return next((c for tier in ("synthesis", "guideline", "review") for s, c in works.values() if s["tier"] == tier), None)


def merge_rounds(a: study.Gathered, b: study.Gathered) -> study.Gathered:
    """Both rounds as one search: S-numbers carry on, and nothing is counted twice."""
    offset, texts = len(a.report["queries"]), len(b.report["queries"])
    links = a.links + [{**x, "queries": [i + offset for i in x["queries"] if i < texts]} for x in b.links]
    known = {k for c in a.outcome.found for k in search.signature(c)}
    found = a.outcome.found + [c for c in b.outcome.found if not known & set(search.signature(c))]
    out = {(e["doi"] or e["title"]).lower(): e for e in [*a.outcome.excluded, *b.outcome.excluded]}
    providers = {n: dict(r) for n, r in a.outcome.providers.items()}
    for n, r in b.outcome.providers.items():
        p = providers.setdefault(n, {"status": r["status"], "found": 0, "note": ""})
        p["found"] += r["found"]
        if r["note"] and r["note"] != p["note"] and r["status"] != "skipped":
            p["note"] = "; ".join(x for x in (p["note"], f"second round: {r['note']}") if x)
    outcome = search.Outcome(
        a.outcome.shortlist + b.outcome.shortlist, list(out.values()), providers, a.outcome.overview, total_found=len(found),
        checked_updates=a.outcome.checked_updates + b.outcome.checked_updates, found=found,
        query_found=a.outcome.query_found + b.outcome.query_found, query_ran=a.outcome.query_ran + b.outcome.query_ran)
    report = {**a.report, "queries": a.report["queries"] + [{**x, "round": 2} for x in b.report["queries"]], "providers": providers,
              "excluded": outcome.excluded, "total_found": outcome.total_found, "shortlisted": len(a.sent) + len(b.sent),
              "checked_updates": outcome.checked_updates}
    return study.Gathered(a.sent + b.sent, links, outcome, report)


def read_in_full(g: study.Gathered, first: list[str], fetcher: Fetcher, *, this_year: int, note: Callable[[str], None],
                 cancelled: Callable[[], bool]) -> None:
    """Read the most important papers in full where that's allowed, `first` before the rest, and record for every source
    how much of it was read."""
    works = {label: c for (label, _), c in zip(g.sent, g.outcome.shortlist, strict=True)}
    ranked = sorted(works, key=lambda x: model.score(works[x], this_year), reverse=True)
    order = list(dict.fromkeys([*study._keep_ids(first, set(works))[:MAX_PICKS], *ranked]))
    got = fulltext.read_papers(fetcher, [(x, works[x]) for x in order], note=note, cancelled=cancelled)
    if cancelled():
        raise JobError("Stopped.")
    for (label, s), link in zip(g.sent, g.links, strict=True):
        res = got.get(label, {})
        if paper := res.get("paper"):
            s["full_text"], s["studies"] = fulltext.excerpt(paper["sections"]), paper["studies"]
            link["reading"] = {"level": "full", "note": "", **{k: paper[k] for k in ("via", "url", "version")}}
        else:
            level = "extract" if s["tier"] == "web" else "abstract" if s["abstract"] else "summary" if s["tldr"] else "title"
            link["reading"] = {"level": level, "note": res.get("note", "")}


def write(store: Store, qid: int, complete: study.Complete, fetcher: Fetcher, *, this_year: int, update: bool = False,
          anyway: bool = False, note: Callable[[str], None] = lambda _m: None,
          cancelled: Callable[[], bool] = lambda: False) -> dict[str, Any]:
    """Write the question's report. `update`: repeat the last report's searches without the cache, and rewrite only
    if something new turns up. `anyway`: search even though the subject looks outside what research covers."""
    q = store.question(qid)
    if not q:
        raise JobError("That question no longer exists.")
    settings = store.settings()
    old = q["report"]
    repeat = bool(update and old and (q["research"] or {}).get("queries"))
    meter = Meter(complete)
    searcher = fetcher.fresh() if repeat else fetcher  # papers themselves don't change: those still come from the cache
    openalex_key = settings.get("openalex_key", "")

    def gather(queries: list[prompts.SearchQuery], **kw: Any) -> study.Gathered:
        return study.gather(store, queries, domains, "", searcher, settings, this_year=this_year, note=note, cancelled=cancelled, **kw)

    def ask(system: str, user: str, schema: Any, feature: str) -> Any:
        return study._call(meter, system, user, schema, settings, feature, cancelled)

    changes, had, picks = None, [], []
    if repeat:
        queries = [prompts.SearchQuery(text=x["text"], angle=x["angle"]) for x in q["research"]["queries"]]
        domains = q["research"]["domains"]
        head = {k: old[k] for k in ("question", "asked", "leading", "leading_why", "coverage", "coverage_note")}
        had = store.question_sources(qid)  # read now: the search refreshes these records' warnings
        followed = q["research"].get("followed")
        seeds = []
        if followed:
            seeds, followed = follow.follow(searcher, followed, follow.terms(head["question"], *(x.text for x in queries)), openalex_key)
        # Both of last time's rounds at once: what they found is known, so there's nothing left to plan.
        g = gather(queries, seeds=seeds, shortlist=search.SHORTLIST + EXTRA_SOURCES)
        g.report["queries"] = [{**x, **({"round": was["round"]} if was.get("round") else {})}
                               for x, was in zip(g.report["queries"], q["research"]["queries"], strict=True)]
        g.report.update(followed=followed, first_gaps=q["research"].get("first_gaps") or [])
    else:
        note("Putting the question neutrally and planning the searches")
        plan: prompts.ReportPlan = ask(prompts.report_plan_system(settings), prompts.report_plan_user(q["topic_name"], q["text"]),
                                       prompts.ReportPlan, "report-plan").value
        queries, domains = balanced_queries(plan.queries), list(plan.domains)
        if not queries:
            raise JobError("Claude didn't suggest any searches. Try again.")
        neutral = neutral_question(q["text"], plan)
        head = {"question": neutral, "asked": q["text"], "leading": plan.leading or bool(leading_signs(q["text"])),
                "leading_why": plan.leading_why.strip(), "coverage": plan.coverage, "coverage_note": plan.coverage_note.strip()}
        if plan.coverage == "not_covered" and not anyway:
            return _save(store, qid, {**head, **_empty(NOT_COVERED), "searched": False, "usage": meter.total()}, None, None)
        g = gather(queries)
        if g.sent:
            note(f"Claude is reading {len(g.sent)} abstracts to see what's missing")
            first: prompts.FirstReading = ask(prompts.first_reading_system(settings),
                                              prompts.first_reading_user(neutral, queries, g.sent), prompts.FirstReading,
                                              "report-first-reading").value
            picks = first.read_in_full
            more = extra_queries(first.searches, queries)
            seeds, followed = [], None
            if review := best_review(first.best_review, g):
                note("Following the best review to the papers it cites and those that cite it")
                seeds, followed = follow.follow(searcher, {"title": review.title, "doi": review.doi, "openalex": review.openalex},
                                                follow.terms(neutral, *(x.text for x in queries)), openalex_key)
            if more or seeds:
                g = merge_rounds(g, gather(more, seeds=seeds, shortlist=EXTRA_SOURCES, after=g))
            g.report.update(followed=followed, first_gaps=[x.strip() for x in first.gaps if x.strip()][:4])

    failed = study.failed_services(g.outcome)
    contrary_ran = any(x["ran"] for x in g.report["queries"] if x["angle"] == "contrasting")
    found = sorted({k for c in g.outcome.found for k in _signature(c.to_dict())})
    head["searched"] = True

    if repeat:
        was_ok = {n for n, r in q["research"]["providers"].items() if r["status"] == "ok" and n in search.PROVIDER_NAMES}
        lost = [search.PROVIDER_NAMES[n] for n, r in g.outcome.providers.items() if r["status"] == "failed" and n in was_ok
                and n not in ("web", "wikipedia")]
        if lost:
            raise JobError(f"{' and '.join(lost)} didn't answer, so this can't be compared fairly with last time. "
                           "Your report is unchanged. Try again later.")
        before = set(old["found"])
        new = [x for x, s in g.sent if not before & set(_signature(s))]
        new_total = sum(1 for c in g.outcome.found if not before & set(_signature(c.to_dict())))
        alerts = _alerts(had, g)
        changes = {"at": now(), "since": old["at"], "sources": new, "alerts": alerts, "also_found": max(0, new_total - len(new)),
                   "before": {"answer": old["answer"], "confidence": old["confidence"]}}
        if not new and not alerts:
            # Nothing to add: keep the report and its S-numbers, and don't spend a Claude call on rewording it.
            store.update_question(qid, {"report": {**old, "checked_at": now(), "found": sorted(before | set(found))}})
            return {"question_id": qid, "new": 0, "rewritten": False}
        picks = new

    if not g.sent:
        if failed:
            raise JobError("No sources found. " + "; ".join(failed))
        return _save(store, qid, {**head, **_empty(NO_EVIDENCE), "found": found, "changes": changes, "usage": meter.total()}, g, None)

    read_in_full(g, picks, fetcher, this_year=this_year, note=note, cancelled=cancelled)
    full = sum(1 for _, s in g.sent if s.get("full_text"))
    note(f"Claude is reading {full} full paper{'' if full == 1 else 's'} and {len(g.sent) - full} abstracts, and writing the report")
    notes = [f"- {a} and {b}: {o.text}. " + ("Count them as one." if o.high else "Largely separate.")
             for (a, b), o in review_overlaps(dict(g.sent)).items()]
    res = ask(prompts.report_system(settings), prompts.report_user(head["question"], g.sent, notes), prompts.Report, "report")
    raw = res.value.model_dump()

    known = {label for label, _ in g.sent}
    items = claims.collect(raw, known)
    if items:
        note(f"Checking {len(items)} claims against the passages they cite")
    verdicts = claims.check(items, {label: prompts.source_text(s) or s["title"] for label, s in g.sent}, raw["quotes"],
                            lambda user: ask(prompts.claim_check_system(settings), user, prompts.ClaimChecks, "report-claims").value)
    checks = claims.apply(raw, items, verdicts, known)
    raw.pop("quotes")
    syn, extra = check_report(raw, g.sent, contrary_ran=contrary_ran)
    # Shown on the study path, but not checked claim by claim: use the answer that was.
    syn.update(model=res.model, summary=extra["answer"], claims_vs_evidence="")
    g.report["used"] = len(extra["used"])
    return _save(store, qid, {**head, **extra, "found": found, "changes": changes, "checks": checks, "usage": meter.total()}, g, syn)


def _empty(answer: str) -> dict[str, Any]:
    return {"answer": answer, "confidence": "none", "claimed": "none", "reason": "", "limits": [], "would_change": [],
            "basis": [], "lines": [], "used": [], "newest": None, "found": [], "changes": None, "checks": None, "usage": None}


def _save(store: Store, qid: int, rep: dict[str, Any], g: study.Gathered | None, syn: dict[str, Any] | None) -> dict[str, Any]:
    if not store.question(qid):
        raise JobError("That question was deleted while the report was being written.")
    rep["at"] = rep["checked_at"] = now()
    if g:
        study.link_and_appraise(store, qid, g, (syn or {}).get("appraisals") or [])
    else:
        store.link_sources(qid, [])
    store.update_question(qid, {"title": rep["question"], "report": rep, "research": g.report if g else None, "synthesis": syn})
    ch = rep.get("changes")
    return {"question_id": qid, "sources": len(g.sent) if g else 0, "confidence": rep["confidence"],
            "new": len(ch["sources"]) if ch else 0, "rewritten": True}


# -- as text (the CLI) -------------------------------------------------------------------------------

def _funding(s: dict[str, Any]) -> str:
    return "funding: " + (", ".join(s["funders"][:3]) if s["funders"] else "not listed")


def _followed(x: dict[str, Any]) -> str:
    return (f"- followed the review \"{x['title']}\": {x['cites'] or 0} relevant papers it cites, {x['cited_by'] or 0} newer ones citing it"
            + (f" ({x['note']})" if x["note"] else ""))


def _checks(c: dict[str, Any]) -> str:
    return (f"{c['checked']} claims checked against the passages they cite: {c['supported']} supported, {c['reworded']} reworded, "
            f"{c['removed']} removed.")


READING = {"full": "full text read", "abstract": "abstract only", "summary": "one-line summary only", "title": "title only",
           "extract": "page extract"}


def reading_text(s: dict[str, Any]) -> str:
    """How much of a source was read ("" for a report from before this was recorded)."""
    r = s.get("reading")
    if not r:
        return ""
    return READING[r["level"]] + (f" (via {r['via']})" if r.get("via") else f" ({r['note']})" if r["note"] else "")


def basis_text(sources: list[dict[str, Any]], used: list[str]) -> str:
    """What the report rests on, in a sentence."""
    seen = [s for s in sources if s["label"] in used and s.get("reading")]
    full = sum(s["reading"]["level"] == "full" for s in seen)
    if not full:
        return "Based on abstracts, not full papers."
    return f"Read in full: {full} of the {len(seen)} sources used." + (" The rest: abstracts at most." if full < len(seen) else "")


def usage_text(u: dict[str, Any]) -> str:
    n = u["input_tokens"] + u["output_tokens"]
    calls = f"{u['calls']} Claude call{'' if u['calls'] == 1 else 's'}"
    return f"{calls}, {n:,} tokens ({u['input_tokens']:,} in, {u['output_tokens']:,} out)." if n else f"{calls}; tokens not reported."


def to_text(q: dict[str, Any], sources: list[dict[str, Any]]) -> str:
    """The report as plain text, in the same order as the app."""
    r, syn, found = q["report"], q["synthesis"] or {}, q["research"]
    by = {s["label"]: s for s in sources}
    out = [r["question"]]
    if r["question"].strip().lower() != r["asked"].strip().lower():
        out.append(f"You asked: {r['asked']}" + (f" (reworded: {r['leading_why'] or 'it leaned towards an answer'})" if r["leading"] else ""))

    def section(title: str, lines: list[str]) -> None:
        if lines:
            out.extend(["", title.upper(), *lines])

    ch = r["changes"]
    if ch:
        section(f"New since {ch['since'][:10]}", [
            *(f"- {a['reason']}: {a['title']}" for a in ch["alerts"]),
            *(f"- [{x}] {by[x]['title']} ({by[x]['year'] or 'no year'})" for x in ch["sources"] if x in by),
            f"Last time: {LEVEL_LABEL[ch['before']['confidence']].lower()}. {ch['before']['answer']}"])
    lowered = [f"Claude said {r['claimed']}; Scholar lowered it."] if r["claimed"] != r["confidence"] else []
    section("Short answer", [r["answer"], "", " ".join([LEVEL_LABEL[r["confidence"]] + "." if r["searched"] else "Not searched.", r["reason"], *lowered]).strip(),
                             *(f"- {x['text']}" for x in r["limits"])])
    if r["coverage"] != "covered" and r["coverage_note"]:
        out.append(r["coverage_note"])
    section("What the evidence shows", [f"- ({f['strength']}) {f['claim']} {_cite(f['sources'])}"
                                        + (f" Limit: {f['caveat']}" if f["caveat"] else "") for f in syn.get("findings") or []])
    ov = syn.get("opposing_view")
    if syn:
        section("Where studies disagree", [
            *(f"- {d['point']}: " + " / ".join(f"{s['position']} {_cite(s['sources'])}" for s in d["sides"]) + f" {d['why']}"
              for d in syn["disagreements"]),
            f"Strongest case against: {ov['position']} {_cite(ov['sources'])}" if ov
            else "Strongest case against: none found in these sources, though one search looked for it."])
    section("What isn't known", [f"- {g}" for g in syn.get("gaps") or []])
    section("What would change the answer", [f"- {x}" for x in r["would_change"]])
    section("Sources", [
        f"[{s['label']}] {s['title']} ({s['year'] or 'no year'}). {s['tier'] if s['tier'] != 'unknown' else 'design not stated'}; "
        f"{reading_text(s) + '; ' if reading_text(s) else ''}{_funding(s)}" + "".join(f"; {f['label']}" for f in s["flags"]) + (f". {s['url']}" if s["url"] else "")
        for s in sources if s["label"] in r["used"]]
        + [f"{_cite(g['sources'])} count as one line of evidence: {g['why']}." for g in r["lines"]])
    if found:
        left = found["total_found"] - found["shortlisted"] - len(found["excluded"])
        section("How it was searched", [
            basis_text(sources, r["used"]) + (f" Newest source: {r['newest']['date']} [{r['newest']['label']}]." if r["newest"] else ""),
            *(f"- {x['angle']}{' (second round)' if x.get('round') == 2 else ''}: {x['text']} ({x['found']} results)"
              + ("" if x["ran"] else " FAILED") for x in found["queries"]),
            *([_followed(found["followed"])] if found.get("followed") else []),
            *(f"- {search.PROVIDER_NAMES.get(n, n)}: {p['status']}{', ' + p['note'] if p['note'] else ''}"
              for n, p in found["providers"].items() if p["status"] == "failed" or (p["note"] and p["status"] == "ok")),
            f"{found['total_found']} found, {found['shortlisted']} read, {len(r['used'])} used; {max(0, left)} ranked too low to read, "
            f"{len(found['excluded'])} left out (retracted or suspect journal).",
            *([_checks(r["checks"])] if r.get("checks") else [])])
    if r.get("usage"):
        out.extend(["", usage_text(r["usage"])])
    return "\n".join(out)
