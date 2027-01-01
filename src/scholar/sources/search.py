"""Running a research plan: every query against the chosen providers, merged, checked and shortlisted.

The shortlist reserves the top results of every query before filling up by score, so the
deliberately contrasting searches always reach Claude, not only whatever is most cited.
Retracted works and journals suspected of being hijacked never reach the shortlist; they're
counted and listed in the search report instead.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from . import providers as P
from .model import Candidate, dedupe, norm_doi, norm_title, score
from .net import Fetcher, FetchError

PROVIDER_NAMES = {"openalex": "OpenAlex", "europepmc": "Europe PMC", "semanticscholar": "Semantic Scholar",
                  "arxiv": "arXiv", "web": "Web (Tavily)", "crossref": "Crossref", "wikipedia": "Wikipedia"}
SHORTLIST = 22
PER_QUERY_RESERVED = 2
WEB_QUERIES = 2   # web search only for the first queries (the plain ones): one credit each
WEB_MAX = 3       # web pages in the shortlist at most: research comes first


@dataclass
class Plan:
    queries: list[str]
    domains: list[str]
    orientation: str = ""
    # Works found by following a review rather than by searching: (what they are, works), each ranked like a search.
    seeds: list[tuple[str, list[Candidate]]] = field(default_factory=list)


@dataclass
class Outcome:
    shortlist: list[Candidate]
    excluded: list[dict[str, Any]]                 # retracted / hijacked: {title, doi, reason}
    providers: dict[str, dict[str, Any]]          # name -> {status: ok|skipped|failed, found, note}
    overview: dict[str, str] | None = None
    total_found: int = 0
    checked_updates: int = 0
    found: list[Candidate] = field(default_factory=list)      # every work found, before the shortlist
    query_found: list[int] = field(default_factory=list)      # results per query (all providers, before merging)
    query_ran: list[bool] = field(default_factory=list)       # whether any research database answered that query


def signature(c: Candidate) -> list[str]:
    """Ways to recognise the same work later: its key and, for a distinctive title, the title."""
    t = norm_title(c.title)
    return [c.key, *([t] if len(t) >= 25 else [])]


def choose_providers(domains: list[str], keys: dict[str, str]) -> dict[str, str]:
    """name -> "" (run) or a reason it's skipped."""
    d = set(domains)
    return {
        "openalex": "",
        "europepmc": "" if d & {"biomedical", "social_behavioural"} or not d else "not this field",
        "semanticscholar": "" if keys.get("s2") else "needs a free API key (Settings)",
        "arxiv": "" if "physical_cs_math" in d else "not this field",
        "web": "" if keys.get("tavily") else "off (needs a Tavily key and web sources switched on in Settings)",
    }


def run(fetcher: Fetcher, plan: Plan, *, keys: dict[str, str], this_year: int, per_query: int = 8,
        shortlist: int = SHORTLIST, already: list[Candidate] | None = None,
        note: Callable[[str], None] = lambda _m: None, cancelled: Callable[[], bool] = lambda: False) -> Outcome:
    """`already`: works Claude has, which aren't shortlisted again (a report's second round)."""
    chosen = choose_providers(plan.domains, keys)
    report: dict[str, dict[str, Any]] = {n: {"status": "skipped", "found": 0, "note": why}
                                         for n, why in chosen.items() if why}
    active = [n for n, why in chosen.items() if not why]
    note("Searching " + ", ".join(PROVIDER_NAMES[n] for n in active))

    def one(name: str, qi: int, q: str) -> tuple[str, int, list[Candidate] | FetchError]:
        try:
            if name == "openalex":
                res = P.openalex_search(fetcher, q, per_query, keys.get("openalex", ""))
            elif name == "europepmc":
                res = P.europepmc_search(fetcher, q, per_query)
            elif name == "semanticscholar":
                res = P.s2_search(fetcher, q, per_query, keys.get("s2", ""))
            elif name == "web":
                res = P.tavily_search(fetcher, q, keys.get("tavily", ""))
            else:
                res = P.arxiv_search(fetcher, q, min(per_query, 6))
        except FetchError as e:
            return name, qi, e
        for c in res:
            c.queries = [qi]
        return name, qi, res

    jobs = [(n, i, q) for n in active for i, q in enumerate(plan.queries) if n != "web" or i < WEB_QUERIES]
    found: list[Candidate] = []
    query_found, query_ran = [0] * len(plan.queries), [False] * len(plan.queries)
    errors: dict[str, list[str]] = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        for name, qi, res in pool.map(lambda a: one(*a), jobs):
            r = report.setdefault(name, {"status": "ok", "found": 0, "note": ""})
            if isinstance(res, FetchError):
                errors.setdefault(name, []).append(str(res))
                continue
            r["found"] += len(res)
            query_found[qi] += len(res)
            query_ran[qi] = query_ran[qi] or name != "web"
            found += res
    for name, errs in errors.items():  # a partly failed service still counts as searched, but says so
        n = sum(1 for j in jobs if j[0] == name)
        if len(errs) == n:
            report[name].update(status="failed", note=errs[-1])
        else:
            report[name]["note"] = f"{len(errs)} of {n} searches failed: {errs[-1]}"
    if cancelled():
        return Outcome([], [], report)
    for i, (_, works) in enumerate(plan.seeds):
        for c in works:
            c.queries = [len(plan.queries) + i]
        found += works

    merged = dedupe(found)
    have = {k for c in already or [] for k in signature(c)}
    excluded = [{"title": c.title, "doi": c.doi, "reason": "retracted" if c.retracted else "journal suspected hijacked"}
                for c in merged if c.retracted or c.hijacked]
    pool_ = [c for c in merged if not (c.retracted or c.hijacked or have & set(signature(c)))]
    ranked = sorted(pool_, key=lambda c: score(c, this_year), reverse=True)

    picked: list[Candidate] = []
    research = [c for c in ranked if c.venue_type != "web"]
    for qi in range(len(plan.queries) + len(plan.seeds)):
        for c in [c for c in research if qi in c.queries][:PER_QUERY_RESERVED]:
            if c not in picked:
                picked.append(c)
    webs = 0
    for c in ranked:
        if len(picked) >= shortlist:
            break
        if c in picked or (c.venue_type == "web" and webs >= WEB_MAX):
            continue
        webs += c.venue_type == "web"
        picked.append(c)
    picked = picked[:shortlist]

    # Retractions, corrections and expressions of concern for the shortlist (Crossref, incl. Retraction Watch).
    note(f"Checking {len(picked)} sources for retractions and corrections")
    with_doi = [c for c in picked if norm_doi(c.doi)]
    checked = 0
    cr = {"status": "ok", "found": 0, "note": ""}

    unchecked = 0
    for c in with_doi:
        if cancelled():
            break
        for attempt in (1, 2):
            try:
                c.updates = P.crossref_updates(fetcher, c.doi)
                checked += 1
                break
            except FetchError as e:
                if e.status == 404:  # not a Crossref DOI (e.g. DataCite): nothing to check
                    break
                if e.status == 429 and attempt == 1:
                    time.sleep(2)
                    continue
                unchecked += 1
                break
    if unchecked:
        cr["note"] = f"{unchecked} couldn't be checked (Crossref busy): look for retraction notices on those yourself"
    cr["found"] = checked
    report["crossref"] = cr
    for c in list(picked):
        if any(u["type"] == "retraction" for u in c.updates):
            picked.remove(c)
            excluded.append({"title": c.title, "doi": c.doi, "reason": "retracted"})

    overview = None
    if plan.orientation:
        try:
            overview = P.wikipedia_overview(fetcher, plan.orientation)
            report["wikipedia"] = {"status": "ok", "found": 1 if overview else 0, "note": "background only, not evidence"}
        except FetchError as e:
            report["wikipedia"] = {"status": "failed", "found": 0, "note": str(e)}

    return Outcome(picked, excluded, report, overview, total_found=len(merged), checked_updates=checked,
                   found=merged, query_found=query_found, query_ran=query_ran)
