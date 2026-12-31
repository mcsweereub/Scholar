"""One source as every provider describes it, how strong its evidence is, and how candidates merge.

Evidence tier (strongest first) comes from publication types the providers report:
  synthesis    systematic review / meta-analysis
  guideline    practice guideline / consensus statement
  trial        randomised or clinical trial
  observational cohort, case-control, cross-sectional, observational study
  review       narrative review
  case         case report / case series
  opinion      editorial, letter, comment
  preprint     not peer-reviewed (arXiv, medRxiv, OpenAlex type "preprint")
  web          a web page (Tavily, optional): not research; context and practical detail only
  unknown      the metadata doesn't say; Claude classifies it from the abstract (tier_by = "claude")
The tier is always shown with where it came from, never folded silently into a ranking.
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from typing import Any

TIERS = ("synthesis", "guideline", "trial", "observational", "review", "case", "opinion", "preprint", "web", "unknown")
TIER_WEIGHT = {"synthesis": 1.0, "guideline": 0.9, "trial": 0.75, "observational": 0.55, "review": 0.6,
               "case": 0.3, "opinion": 0.2, "preprint": 0.35, "web": 0.1, "unknown": 0.45}

# Publication-type words (lower case) -> tier, checked strongest first.
_TYPE_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("synthesis", ("systematic review", "meta-analysis", "meta analysis", "metaanalysis")),
    ("guideline", ("practice guideline", "guideline", "consensus development conference")),
    ("trial", ("randomized controlled trial", "randomised controlled trial", "clinical trial", "controlled clinical trial")),
    ("observational", ("observational study", "cohort", "case-control", "cross-sectional", "comparative study")),
    ("case", ("case report", "case reports")),
    ("opinion", ("editorial", "letter", "comment", "news")),
    ("review", ("review", "review-article")),
    ("preprint", ("preprint",)),
]

_COMPANY_RX = re.compile(r"\b(inc|ltd|llc|plc|gmbh|corp|corporation|company|co\.|pharma\w*|s\.a\.|a/s|ag|limited|b\.v\.)\b", re.I)


@dataclass
class Candidate:
    key: str                         # "doi:<lower doi>" or "<provider>:<id>"
    title: str
    doi: str = ""
    year: int | None = None
    authors: str = ""                # "Smith J, Lee K, et al."
    venue: str = ""
    venue_type: str = ""             # journal | repository | conference | preprint-server | book | ""
    pub_types: list[str] = field(default_factory=list)
    abstract: str = ""
    tldr: str = ""
    url: str = ""                    # landing page (DOI link preferred)
    oa_url: str = ""                 # free full text, when there is one
    cited_by: int | None = None
    influential: int | None = None   # Semantic Scholar's influential citations
    percentile: float | None = None  # OpenAlex citation_normalized_percentile (0..1, field- and year-normalised)
    retracted: bool = False
    updates: list[dict[str, str]] = field(default_factory=list)  # Crossref updated-by: {type, doi, source}
    hijacked: bool = False           # OpenAlex: the journal is suspected of being hijacked
    funders: list[str] = field(default_factory=list)
    providers: list[str] = field(default_factory=list)
    queries: list[int] = field(default_factory=list)  # indexes of the searches that found it
    relevance: float = 0.0           # sum over searches of 1 / (1 + rank)
    published: str = ""              # YYYY-MM-DD, when the provider gives a full date
    author_keys: list[str] = field(default_factory=list)  # author_key() of each author, for spotting the same team
    # Where a free, official copy might be (fulltext.py), and what the work cites (overlap.py):
    pmcid: str = ""                  # in Europe PMC's open-access set
    arxiv_id: str = ""
    copies: list[dict[str, str]] = field(default_factory=list)  # OpenAlex: {url, version, host}, best first
    openalex: str = ""               # W...
    refs: list[str] = field(default_factory=list)  # OpenAlex ids of the works it cites

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def norm_doi(doi: str | None) -> str:
    d = (doi or "").strip().lower()
    d = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:)", "", d)
    return d if d.startswith("10.") else ""


def norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def author_key(name: str, surname_first: bool = False) -> str:
    """"Jane Q. Smith" -> "smith|jane"; "Smith JQ" (surname_first) and "J. Smith" -> "smith|j." (initial only)."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", name or "") if not unicodedata.combining(c))
    parts = re.findall(r"[^\W\d_]+(?:['’-][^\W\d_]+)*", plain)
    if len(parts) < 2:
        return ""
    surname, given = (parts[-2], parts[-1][0]) if surname_first else (parts[-1], parts[0])
    return f"{surname.lower()}|{given.lower()}" + ("." if len(given) == 1 else "")


def same_author(a: str, b: str) -> bool:
    """The same surname and first name; an initial matches any first name that starts with it."""
    if not a or not b:
        return False
    (sa, ga), (sb, gb) = a.split("|"), b.split("|")
    return sa == sb and (ga == gb or ((ga.endswith(".") or gb.endswith(".")) and ga[0] == gb[0]))


def same_team(a: list[str], b: list[str]) -> bool:
    """Two papers from the same people: two shared authors, the same first or last author, or any shared author
    when one of them has at most two. One shared name in two long lists isn't enough (common surnames)."""
    if not a or not b:
        return False
    shared = sum(1 for x in a if any(same_author(x, y) for y in b))
    return shared >= 2 or (shared == 1 and (min(len(a), len(b)) <= 2 or same_author(a[0], b[0]) or same_author(a[-1], b[-1])))


def clean_text(s: str | None, limit: int = 6000) -> str:
    s = re.sub(r"<[^>]+>", " ", s or "")  # Europe PMC abstracts carry <h4>, <i> etc.
    s = re.sub(r"\s+", " ", s).strip()
    return s[:limit]


def tier_of(c: Candidate) -> str:
    if c.venue_type == "web":
        return "web"
    words = " | ".join(t.lower() for t in c.pub_types)
    title = c.title.lower()
    # Titles are reliable for the strongest designs, which many records don't type.
    if re.search(r"systematic review|meta-?analy", title) or "cochrane database of systematic reviews" in c.venue.lower():
        return "synthesis"
    for tier, keys in _TYPE_RULES:
        if any(k in words for k in keys):
            return tier
    if re.search(r"randomi[sz]ed (controlled |clinical )?trial", title):
        return "trial"
    if c.venue_type == "preprint-server":
        return "preprint"
    return "unknown"


def citations_per_year(c: Candidate, this_year: int) -> float | None:
    if c.cited_by is None:
        return None
    age = max(1, this_year - (c.year or this_year) + 1)
    return round(c.cited_by / age, 1)


def flags(c: Candidate, tier: str, this_year: int) -> list[dict[str, str]]:
    """Warnings shown next to a source. kind: danger (don't rely on it) | warning (read with care) | info."""
    out: list[dict[str, str]] = []
    if c.retracted or any(u.get("type") == "retraction" for u in c.updates):
        out.append({"code": "retracted", "kind": "danger", "label": "Retracted"})
    if any(u.get("type") in ("expression_of_concern", "expression-of-concern") for u in c.updates):
        out.append({"code": "concern", "kind": "danger", "label": "Expression of concern"})
    if c.hijacked:
        out.append({"code": "hijacked", "kind": "danger", "label": "Journal suspected hijacked"})
    if any(u.get("type") in ("correction", "erratum") for u in c.updates):
        out.append({"code": "corrected", "kind": "info", "label": "Correction issued"})
    if tier == "preprint":
        out.append({"code": "preprint", "kind": "warning", "label": "Not peer-reviewed"})
    if tier == "web":
        out.append({"code": "web", "kind": "warning", "label": "Web page: not research"})
    companies = [f for f in c.funders if _COMPANY_RX.search(f)]
    if companies:
        out.append({"code": "industry", "kind": "warning", "label": f"Funded by a company ({', '.join(companies[:2])})"})
    if c.year and this_year - c.year > 20:
        out.append({"code": "old", "kind": "info", "label": f"From {c.year}: check for newer work"})
    return out


def merge(into: Candidate, other: Candidate) -> Candidate:
    """Fill gaps in `into` from `other` (the same work found by another provider or search)."""
    for f in ("doi", "authors", "venue", "venue_type", "url", "oa_url", "tldr", "published", "author_keys", "pmcid",
              "arxiv_id", "copies", "openalex", "refs"):
        if not getattr(into, f) and getattr(other, f):
            setattr(into, f, getattr(other, f))
    if len(other.abstract) > len(into.abstract):
        into.abstract = other.abstract
    into.year = into.year or other.year
    into.pub_types = list(dict.fromkeys(into.pub_types + other.pub_types))
    for f in ("cited_by", "influential", "percentile"):
        a, b = getattr(into, f), getattr(other, f)
        setattr(into, f, b if a is None else (a if b is None else max(a, b)))
    into.retracted = into.retracted or other.retracted
    into.hijacked = into.hijacked or other.hijacked
    into.funders = list(dict.fromkeys(into.funders + other.funders))
    into.providers = list(dict.fromkeys(into.providers + other.providers))
    into.queries = sorted(set(into.queries + other.queries))
    into.relevance += other.relevance
    if not into.key.startswith("doi:") and norm_doi(into.doi):
        into.key = "doi:" + norm_doi(into.doi)
    return into


def dedupe(cands: list[Candidate]) -> list[Candidate]:
    """One candidate per work: the same DOI, or the same normalised title (and year, for short titles)."""
    out: list[Candidate] = []
    by_doi: dict[str, int] = {}
    by_title: dict[str, int] = {}

    def title_keys(c: Candidate) -> list[str]:
        t = norm_title(c.title)
        keys = [f"{t}|{c.year or ''}"]
        if len(t) >= 40:  # long titles are distinctive enough to match across years (preprint vs journal)
            keys.append(t)
        return keys

    for c in cands:
        if not c.title.strip():
            continue
        d = norm_doi(c.doi)
        idx = by_doi.get(d) if d else None
        if idx is None:
            idx = next((by_title[k] for k in title_keys(c) if k in by_title), None)
        if idx is None:
            out.append(c)
            idx = len(out) - 1
        else:
            merge(out[idx], c)
        m = out[idx]
        if norm_doi(m.doi):
            by_doi[norm_doi(m.doi)] = idx
        for k in title_keys(c) + title_keys(m):
            by_title.setdefault(k, idx)
    return out


def score(c: Candidate, this_year: int) -> float:
    """For choosing what Claude reads, never shown as a verdict: relevance, evidence tier, citations."""
    if c.retracted or c.hijacked:
        return -1.0
    cpy = citations_per_year(c, this_year) or 0.0
    has_text = 1.0 if (c.abstract or c.tldr) else 0.35
    return (1.5 * c.relevance + TIER_WEIGHT[tier_of(c)] + 0.25 * math.log1p(cpy)) * has_text
