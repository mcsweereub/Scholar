"""Following a good review both ways through OpenAlex: the papers it cites, and the newest papers that cite it.

A keyword search misses papers that use other words; a review's own reference list doesn't. Both lists are long and
mostly beside the point, so only the works that share words with the question are kept.
"""

from __future__ import annotations

import re
from typing import Any

from . import providers as P
from .model import Candidate, norm_doi
from .net import Fetcher, FetchError

KEEP = 8  # per direction, before the shortlist
_COMMON = {"does", "what", "which", "when", "with", "from", "that", "this", "have", "effect", "effects", "affect", "affects",
           "systematic", "review", "reviews", "meta", "analysis", "study", "studies", "research", "people", "between", "about",
           "trial", "trials", "evidence", "show", "against", "versus", "compared", "their", "there", "they", "more", "than", "into",
           "and", "the", "for", "are", "how", "not", "but", "can", "has", "was", "who", "why", "its", "any", "all", "use", "new"}


def terms(*texts: str) -> set[str]:
    """The telling words, without a plural s: three letters are enough, for "nap" or "HIV"."""
    words = {w for t in texts for w in re.findall(r"[a-z]{3,}", t.lower())} - _COMMON
    return {w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in words}


def closest(works: list[Candidate], words: set[str]) -> list[Candidate]:
    """The works that share at least two of the question's words, those with them in the title first."""
    def likeness(c: Candidate) -> int:
        return 2 * len(words & terms(c.title)) + len(words & terms(c.abstract))

    scored = [(likeness(c), c) for c in works if len(words & terms(c.title, c.abstract)) >= min(2, len(words))]
    return P._ranked([c for n, c in sorted(scored, key=lambda x: -x[0]) if n][:KEEP])


def follow(f: Fetcher, review: dict[str, Any], words: set[str], key: str = "") -> tuple[list[tuple[str, list[Candidate]]], dict[str, Any]]:
    """`review`: {title, doi, openalex}. Returns what `search.Plan.seeds` takes, and a report of what was followed."""
    info: dict[str, Any] = {"title": review["title"], "doi": norm_doi(review["doi"]), "openalex": review.get("openalex") or "",
                            "cites": None, "cited_by": None, "note": ""}
    seeds: list[tuple[str, list[Candidate]]] = []
    if not (info["openalex"] or info["doi"]):
        info["note"] = "OpenAlex has no record of it"
        return seeds, info
    try:
        record = P.openalex_one(f, info["openalex"] or f"doi:{info['doi']}", key)
        info["openalex"] = record.openalex or info["openalex"]
        if record.refs:
            cited = closest(P.openalex_cited(f, record.refs, key), words)
            info["cites"] = len(cited)
            seeds.append(("cited by the review", cited))
        if info["openalex"]:
            citing = closest(P.openalex_citing(f, info["openalex"], key), words)
            info["cited_by"] = len(citing)
            seeds.append(("citing the review", citing))
    except FetchError as e:
        info["note"] = "OpenAlex: " + str(e)
    return seeds, info
