"""The scholarly APIs, each turned into Candidates.

- OpenAlex (works search; free key optional: without one a shared $0.10/day budget, about 100 searches)
- Europe PMC (biomedicine, life sciences, psychology; publication types such as systematic review, RCT)
- Semantic Scholar (TLDRs, influential citations; only with a free key: keyless requests are nearly
  always refused with 429)
- arXiv (physics, maths, CS, quantitative fields: always preprints; one request per 3 s)
- Crossref (retractions, corrections and expressions of concern for a DOI, via `updated-by`)
- Wikipedia (orientation only: never passed to Claude as evidence)

Each search returns at most `n` Candidates ranked as the provider ranked them (relevance 1/(1+rank)).
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import quote

from .model import Candidate, author_key, clean_text, norm_doi
from .net import Fetcher

OPENALEX = "https://api.openalex.org/works"
EUROPEPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
S2 = "https://api.semanticscholar.org/graph/v1/paper/search"
ARXIV = "https://export.arxiv.org/api/query"
CROSSREF = "https://api.crossref.org/works/"
WIKI_API = "https://en.wikipedia.org/w/api.php"
WIKI_SUMMARY = "https://en.wikipedia.org/api/rest_v1/page/summary/"

OPENALEX_SELECT = ("id,doi,display_name,publication_year,publication_date,type,primary_location,open_access,best_oa_location,"
                   "locations,referenced_works,cited_by_count,is_retracted,abstract_inverted_index,authorships,funders,citation_normalized_percentile")
S2_FIELDS = "title,authors,abstract,year,publicationDate,venue,citationCount,influentialCitationCount,publicationTypes,externalIds,openAccessPdf,tldr,journal"
S2_TYPES = {"MetaAnalysis": "meta-analysis", "Review": "review", "ClinicalTrial": "clinical trial", "CaseReport": "case report",
            "Editorial": "editorial", "LettersAndComments": "letter", "Study": "study", "JournalArticle": "journal article"}


def _authors(names: list[str]) -> str:
    names = [n.strip() for n in names if n and n.strip()]
    return ", ".join(names[:3]) + (", et al." if len(names) > 3 else "")


def _author_keys(names: list[str], surname_first: bool = False) -> list[str]:
    """Keys for spotting the same team: the first and last 20 authors are plenty, even for a consortium paper."""
    keys = [k for k in (author_key(n, surname_first) for n in names) if k]
    return keys if len(keys) <= 40 else keys[:20] + keys[-20:]


def _date(value: Any) -> str:
    s = str(value or "")[:10]
    return s if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s) else ""


def _key(doi: str, fallback: str) -> str:
    d = norm_doi(doi)
    return f"doi:{d}" if d else fallback


def _ranked(cands: list[Candidate]) -> list[Candidate]:
    for i, c in enumerate(cands):
        c.relevance = round(1 / (1 + i), 4)
    return cands


# -- OpenAlex --------------------------------------------------------------------------------------

def openalex_abstract(inv: dict[str, list[int]] | None) -> str:
    """OpenAlex ships abstracts as an inverted index (word -> positions)."""
    if not inv:
        return ""
    pos: dict[int, str] = {}
    for word, places in inv.items():
        for p in places:
            pos[p] = word
    return clean_text(" ".join(pos[i] for i in sorted(pos)))


# Hosts OpenAlex links to that aren't the publisher's or an official repository's own copy, or that ask programs to
# use another route: PubMed Central and Europe PMC pages (their API is used instead) and sites anyone can upload to.
_NOT_OFFICIAL = ("researchgate.net", "academia.edu", "semanticscholar.org", "psu.edu", "scribd.com", "sci-hub", "libgen",
                 "nih.gov", "europepmc.org", "ebi.ac.uk", "doaj.org")


def openalex_copies(w: dict[str, Any]) -> list[dict[str, str]]:
    """Free copies at the publisher, or in a repository that says which version or licence it holds."""
    own_preprint = (w.get("type") or "").lower() == "preprint"
    out: list[dict[str, str]] = []
    for loc in [w.get("best_oa_location"), w.get("primary_location"), *(w.get("locations") or [])]:
        if not loc or not loc.get("is_oa"):
            continue
        version = (loc.get("version") or "").removesuffix("Version")
        publisher = ((loc.get("source") or {}).get("type") or "") in ("journal", "conference", "book series", "ebook platform")
        if not (publisher or loc.get("license") or own_preprint or version in ("published", "accepted")):
            continue
        for url in (loc.get("pdf_url"), loc.get("landing_page_url")):
            host = str(url or "").split("/")[2].lower() if str(url or "").startswith("https://") and url.count("/") >= 2 else ""
            if not host or any(x in host for x in _NOT_OFFICIAL) or any(c["url"] == url for c in out):
                continue
            out.append({"url": url, "version": version, "host": (loc.get("source") or {}).get("display_name") or host})
    return out[:6]


def arxiv_id(*texts: str | None) -> str:
    """The arXiv number in a link or DOI, without its version."""
    for t in texts:
        m = re.search(r"arxiv(?:\.org/(?:abs|pdf|html)/|\.)(\d{4}\.\d{4,5}|[a-z-]+(?:\.[a-z]{2})?/\d{7})", t or "", re.I)
        if m:
            return m.group(1)
    return ""


def openalex_id(value: Any) -> str:
    m = re.search(r"W\d+$", str(value or ""))
    return m.group(0) if m else ""


def openalex_work(w: dict[str, Any]) -> Candidate:
    loc = w.get("primary_location") or {}
    src = loc.get("source") or {}
    best = w.get("best_oa_location") or {}
    oa = w.get("open_access") or {}
    doi = norm_doi(w.get("doi"))
    stype = (src.get("type") or "").lower()
    wtype = (w.get("type") or "").lower()
    pct = (w.get("citation_normalized_percentile") or {}).get("value")
    names = [(a.get("author") or {}).get("display_name") or "" for a in w.get("authorships") or []]
    return Candidate(
        key=_key(doi, f"openalex:{str(w.get('id', '')).rsplit('/', 1)[-1]}"),
        title=clean_text(w.get("display_name") or "", 400),
        doi=doi,
        year=w.get("publication_year"),
        authors=_authors(names),
        author_keys=_author_keys(names),
        published=_date(w.get("publication_date")),
        venue=src.get("display_name") or "",
        venue_type="preprint-server" if wtype == "preprint" else {"journal": "journal", "repository": "repository",
                                                                   "conference": "conference"}.get(stype, stype),
        pub_types=[wtype] if wtype and wtype not in ("article",) else [],
        abstract=openalex_abstract(w.get("abstract_inverted_index")),
        url=f"https://doi.org/{doi}" if doi else (loc.get("landing_page_url") or ""),
        oa_url=best.get("pdf_url") or best.get("landing_page_url") or oa.get("oa_url") or "",
        cited_by=w.get("cited_by_count"),
        percentile=round(pct, 3) if isinstance(pct, int | float) else None,
        retracted=bool(w.get("is_retracted")),
        hijacked=bool(src.get("is_suspected_hijacked")),
        funders=[f.get("display_name", "") for f in w.get("funders") or [] if f.get("display_name")],
        providers=["openalex"],
        copies=openalex_copies(w),
        arxiv_id=arxiv_id(doi, *(x.get("landing_page_url") for x in w.get("locations") or [] if x)),
        openalex=openalex_id(w.get("id")),
        refs=[i for i in map(openalex_id, w.get("referenced_works") or []) if i],
    )


def openalex_search(f: Fetcher, query: str, n: int = 8, key: str = "") -> list[Candidate]:
    data = f.get(OPENALEX, {"search": query, "per_page": n, "select": OPENALEX_SELECT, "api_key": key or None})
    return _ranked([openalex_work(w) for w in (data.get("results") or [])[:n]])


FOLLOW_REFS, FOLLOW_CITING = 100, 50


def openalex_one(f: Fetcher, work_id: str, key: str = "") -> Candidate:
    """One work's record, by "W123" or "doi:10.1/x" (free of charge)."""
    return openalex_work(f.get(f"{OPENALEX}/{quote(work_id, safe='/()._-;:')}", {"select": OPENALEX_SELECT, "api_key": key or None}))


def openalex_cited(f: Fetcher, ids: list[str], key: str = "") -> list[Candidate]:
    """The works with these ids: what a review cites."""
    data = f.get(OPENALEX, {"filter": "ids.openalex:" + "|".join(ids[:FOLLOW_REFS]), "per_page": FOLLOW_REFS,
                            "select": OPENALEX_SELECT, "api_key": key or None})
    return [openalex_work(w) for w in data.get("results") or []]


def openalex_citing(f: Fetcher, work_id: str, key: str = "") -> list[Candidate]:
    """The newest works that cite this one."""
    data = f.get(OPENALEX, {"filter": f"cites:{work_id}", "sort": "publication_date:desc", "per_page": FOLLOW_CITING,
                            "select": OPENALEX_SELECT, "api_key": key or None})
    return [openalex_work(w) for w in data.get("results") or []]


# -- Europe PMC ------------------------------------------------------------------------------------

def europepmc_record(r: dict[str, Any]) -> Candidate:
    doi = norm_doi(r.get("doi"))
    src, rid = r.get("source", ""), r.get("id", "")
    authors = [a.strip() for a in (r.get("authorString") or "").rstrip(".").split(",")]
    oa = ""
    for u in (r.get("fullTextUrlList") or {}).get("fullTextUrl") or []:
        if u.get("availabilityCode") in ("OA", "F") and u.get("url"):
            oa = u["url"]
            if u.get("documentStyle") in ("pdf", "html"):
                break
    year = r.get("pubYear")
    return Candidate(
        key=_key(doi, f"epmc:{src}:{rid}"),
        title=clean_text(r.get("title") or "", 400).rstrip("."),
        doi=doi,
        year=int(year) if str(year or "").isdigit() else None,
        authors=_authors(authors),
        author_keys=_author_keys(authors, surname_first=True),
        published=_date(r.get("firstPublicationDate")),
        venue=((r.get("journalInfo") or {}).get("journal") or {}).get("title") or ("Preprint" if src == "PPR" else ""),
        venue_type="preprint-server" if src == "PPR" else "journal",
        pub_types=list((r.get("pubTypeList") or {}).get("pubType") or []) + (["preprint"] if src == "PPR" else []),
        abstract=clean_text(r.get("abstractText")),
        url=f"https://doi.org/{doi}" if doi else f"https://europepmc.org/article/{src}/{rid}",
        oa_url=oa if r.get("isOpenAccess") == "Y" or oa else "",
        cited_by=r.get("citedByCount"),
        providers=["europepmc"],
        pmcid=str(r.get("pmcid") or "") if r.get("isOpenAccess") == "Y" else "",
    )


def europepmc_search(f: Fetcher, query: str, n: int = 8) -> list[Candidate]:
    data = f.get(EUROPEPMC, {"query": query, "format": "json", "resultType": "core", "pageSize": n})
    return _ranked([europepmc_record(r) for r in ((data.get("resultList") or {}).get("result") or [])[:n]])


def europepmc_open_id(f: Fetcher, doi: str) -> str:
    """The PMCID of the open-access copy Europe PMC holds of this DOI, or ""."""
    if '"' in doi:
        return ""
    data = f.get(EUROPEPMC, {"query": f'DOI:"{doi}"', "format": "json", "resultType": "core", "pageSize": 3})
    records = [europepmc_record(r) for r in (data.get("resultList") or {}).get("result") or []]
    return next((c.pmcid for c in records if c.doi == norm_doi(doi) and c.pmcid), "")


# -- Semantic Scholar ------------------------------------------------------------------------------

def s2_paper(p: dict[str, Any]) -> Candidate:
    doi = norm_doi((p.get("externalIds") or {}).get("DOI"))
    venue = (p.get("journal") or {}).get("name") or p.get("venue") or ""
    preprint = "arxiv" in venue.lower() or "rxiv" in venue.lower()
    names = [a.get("name") or "" for a in p.get("authors") or []]
    return Candidate(
        key=_key(doi, f"s2:{p.get('paperId', '')}"),
        title=clean_text(p.get("title") or "", 400),
        doi=doi,
        year=p.get("year"),
        authors=_authors(names),
        author_keys=_author_keys(names),
        published=_date(p.get("publicationDate")),
        venue=venue,
        venue_type="preprint-server" if preprint else ("journal" if venue else ""),
        pub_types=[S2_TYPES.get(t, t.lower()) for t in p.get("publicationTypes") or []] + (["preprint"] if preprint else []),
        abstract=clean_text(p.get("abstract")),
        tldr=clean_text((p.get("tldr") or {}).get("text"), 600),
        url=f"https://doi.org/{doi}" if doi else f"https://www.semanticscholar.org/paper/{p.get('paperId', '')}",
        oa_url=(p.get("openAccessPdf") or {}).get("url") or "",
        cited_by=p.get("citationCount"),
        influential=p.get("influentialCitationCount"),
        providers=["semanticscholar"],
    )


def s2_search(f: Fetcher, query: str, n: int = 8, key: str = "") -> list[Candidate]:
    data = f.get(S2, {"query": query, "limit": n, "fields": S2_FIELDS}, headers={"x-api-key": key} if key else None,
                 pace=1.1)
    return _ranked([s2_paper(p) for p in (data.get("data") or [])[:n]])


# -- arXiv -----------------------------------------------------------------------------------------

_ATOM = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}


def arxiv_query(query: str) -> str:
    words = [w for w in re.findall(r"[A-Za-z0-9-]+", query) if len(w) > 2][:6]
    return " AND ".join(f"all:{w}" for w in words) or "all:science"


def arxiv_feed(xml: str) -> list[Candidate]:
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return []
    out = []
    for e in root.findall("a:entry", _ATOM):
        aid = (e.findtext("a:id", "", _ATOM) or "").strip()
        pdf = next((ln.get("href", "") for ln in e.findall("a:link", _ATOM) if ln.get("title") == "pdf"), "")
        doi = norm_doi(e.findtext("arxiv:doi", "", _ATOM))
        published = e.findtext("a:published", "", _ATOM) or ""
        names = [a.findtext("a:name", "", _ATOM) for a in e.findall("a:author", _ATOM)]
        out.append(Candidate(
            key=_key(doi, f"arxiv:{aid.rsplit('/abs/', 1)[-1]}"),
            title=clean_text(e.findtext("a:title", "", _ATOM), 400),
            doi=doi,
            year=int(published[:4]) if published[:4].isdigit() else None,
            authors=_authors(names),
            author_keys=_author_keys(names),
            published=_date(published),
            venue="arXiv",
            venue_type="preprint-server",
            pub_types=["preprint"],
            abstract=clean_text(e.findtext("a:summary", "", _ATOM)),
            url=aid,
            oa_url=pdf,
            providers=["arxiv"],
            arxiv_id=arxiv_id(aid),
        ))
    return out


def arxiv_search(f: Fetcher, query: str, n: int = 6) -> list[Candidate]:
    xml = f.get(ARXIV, {"search_query": arxiv_query(query), "max_results": n}, kind="text", pace=3.1)
    return _ranked(arxiv_feed(xml)[:n])


# -- Crossref (updates) ----------------------------------------------------------------------------

def crossref_updates(f: Fetcher, doi: str) -> list[dict[str, str]]:
    """Retraction / correction / expression-of-concern notices for a DOI (Crossref `updated-by`,
    which includes Retraction Watch's data)."""
    data = f.get(CROSSREF + quote(doi, safe="/()._-;:"), pace=0.3)  # the keyless pool allows one request at a time
    msg = data.get("message") or {}
    return [{"type": str(u.get("type", "")).lower().replace(" ", "_"), "doi": str(u.get("DOI", "")),
             "source": str(u.get("source", ""))} for u in msg.get("updated-by") or [] if u.get("type")]


# -- Wikipedia (orientation) -----------------------------------------------------------------------

def wikipedia_overview(f: Fetcher, query: str) -> dict[str, str] | None:
    data = f.get(WIKI_API, {"action": "query", "list": "search", "srsearch": query, "format": "json", "srlimit": 1})
    hits = (data.get("query") or {}).get("search") or []
    if not hits:
        return None
    title = hits[0].get("title", "")
    s = f.get(WIKI_SUMMARY + quote(title.replace(" ", "_"), safe=""))
    page = ((s.get("content_urls") or {}).get("desktop") or {}).get("page") or ""
    if not s.get("extract") or not page.startswith("https://"):
        return None
    return {"title": s.get("title", title), "extract": clean_text(s.get("extract"), 1200), "url": page}


# -- the web (Tavily, optional) --------------------------------------------------------------------

TAVILY = "https://api.tavily.com/search"
# Social media, Q&A and content platforms: opinions, not sources.
WEB_EXCLUDE = ["facebook.com", "instagram.com", "tiktok.com", "x.com", "twitter.com", "reddit.com", "quora.com",
               "pinterest.com", "youtube.com", "medium.com", "linkedin.com", "answers.com"]


def tavily_result(r: dict[str, Any]) -> Candidate | None:
    url = str(r.get("url") or "")
    if not url.startswith("https://"):
        return None
    domain = re.sub(r"^www\.", "", url.split("/")[2]) if url.count("/") >= 2 else ""
    year = None
    if m := re.match(r"(\d{4})-", str(r.get("published_date") or "")):
        year = int(m.group(1))
    return Candidate(key="web:" + url.split("#")[0].rstrip("/").lower(), title=clean_text(r.get("title") or domain, 300),
                     year=year, venue=domain, venue_type="web", pub_types=["web page"],
                     abstract=clean_text(r.get("content"), 1500), url=url, providers=["web"])


def tavily_search(f: Fetcher, query: str, key: str, n: int = 5) -> list[Candidate]:
    """A basic web search (one Tavily credit). The key goes in the Authorization header only."""
    data = f.post(TAVILY, {"query": query, "search_depth": "basic", "max_results": n, "include_published_date": True,
                           "exclude_domains": WEB_EXCLUDE},
                  headers={"Authorization": f"Bearer {key}"})
    out = [c for c in (tavily_result(r) for r in data.get("results") or []) if c]
    return _ranked(out[:n])
