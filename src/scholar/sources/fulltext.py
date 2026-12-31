"""Reading a paper in full, where a free and official copy exists.

Where it looks, in order: Europe PMC's open-access XML, arXiv's web version (then its PDF), and the publisher or
repository links OpenAlex lists. `polite.download` does the asking and takes no for an answer: once a site refuses,
nothing else is tried for that paper.

What comes back is cut into sections, and `excerpt` keeps the parts that say how far to trust a paper: methods,
results, limitations, funding and conflicts of interest. A copy counts as read only if the paper's title is in it
and it has the shape of a paper, so a login page or the wrong document doesn't.

The text is a stranger's. It's stripped of tags and of anything that looks like one of our S-numbers before Claude
sees it, and it's only kept in the week-long cache, never in the database.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from typing import Any

from . import pdftext
from . import providers as P
from .model import Candidate, norm_doi, norm_title
from .net import Fetcher, FetchError
from .polite import Refused, download

EPMC_XML = "https://www.ebi.ac.uk/europepmc/webservices/rest/{}/fullTextXML"
ARXIV_HTML, ARXIV_PDF = "https://arxiv.org/html/{}", "https://arxiv.org/pdf/{}"

MAX_READ = 8       # papers read in full per report
MAX_TRIED = 14     # papers looked for, since not every one has a copy
AT_ONCE = 4
MAX_COPIES = 3     # publisher or repository links tried per paper
MIN_CHARS = 3000   # shorter than this isn't a whole paper

# What Claude is sent of one paper, in characters: most for the results, always room for the small print.
BUDGET = {"methods": 3000, "results": 5500, "limitations": 2000, "discussion": 2000, "funding": 700, "conflicts": 700}
OTHER_BUDGET = 5000  # for papers without the usual sections
HEADING = {"methods": "Methods", "results": "Results", "limitations": "Limitations", "discussion": "Discussion",
           "funding": "Funding", "conflicts": "Conflicts of interest", "other": "Text"}

_KINDS: list[tuple[str, str]] = [  # checked in this order
    ("conflicts", r"(conflicts?|competing|declarations?) (of )?(interests?|financial)|disclosures?\b|coi.statement"),
    ("funding", r"\bfunding|financial support|grant support|role of the (funding|sponsor)|acknowledge?ments?"),
    ("limitations", r"\blimitations?\b|threats to validity"),
    ("skip", r"^(references|bibliography|literature cited|supplement|supporting information|appendi|author contributions?"
             r"|data availability|abbreviations|abstract|publisher.s note|consent|ethic)"),
    ("results", r"\bresults?\b|\bfindings\b|\bexperiments?\b|\bevaluation\b"),
    ("methods", r"\bmethod(s|ology)?\b|materials|participants|procedures?\b|study design|search strategy|data (collection|sources)"
                r"|statistical analys|experimental (setup|design)"),
    ("discussion", r"\bdiscussion|\bconclusions?\b|implications"),
]


def kind_of(heading: str, inherit: str = "other") -> str:
    h = heading.lower().replace("-", " ").replace("_", " ").strip()
    h = re.sub(r"^(section )?[\divxlc]+(\.\d+)*[.):]?\s+", "", h)
    return next((k for k, rx in _KINDS if re.search(rx, h)), inherit)


def clean(text: str) -> str:
    """Untrusted text made safe to put between our tags: no tags, and no [S3] that isn't ours."""
    text = re.sub(r"</?[A-Za-z_][^<>]{0,200}>", " ", text)
    text = re.sub(r"\[\s*(S\d+(?:\s*[,–-]\s*S?\d+)*)\s*\]", r"(\1)", text)
    text = "".join(c for c in text if c.isprintable() or c.isspace())  # drops zero-width and control characters
    return re.sub(r"\s+", " ", text).strip()


_OWN_LIMITS = re.compile(r"\blimitations? (of|in|to) (this|our|the (present|current))\b|\b(this|our) \w+ (has|had) \w+ limitations?\b", re.I)

Section = dict[str, str]  # {kind, heading, text}


def _sections(parts: list[tuple[str, str, str]]) -> list[Section]:
    """(kind, heading, paragraph) in order -> sections, joining neighbours under one heading. A paragraph about
    limitations inside a discussion becomes its own section."""
    out: list[Section] = []
    for kind, heading, para in parts:
        para = clean(para)
        if kind == "skip" or not para:
            continue
        if (kind == "discussion" and re.search(r"\blimitations?\b", para, re.I)) or (kind == "other" and _OWN_LIMITS.search(para)):
            kind, heading = "limitations", ""
        if out and out[-1]["kind"] == kind and out[-1]["heading"] == heading:
            out[-1]["text"] += "\n" + para
        else:
            out.append({"kind": kind, "heading": clean(heading)[:120], "text": para})
    return out


# -- JATS XML (Europe PMC) -----------------------------------------------------------------------------

_XLINK = "{http://www.w3.org/1999/xlink}href"


def _text(e: ET.Element | None, skip: tuple[str, ...] = ()) -> str:
    if e is None:
        return ""
    out = [e.text or ""]
    for c in e:
        if c.tag not in skip:
            out.append(_text(c, skip))
        out.append(c.tail or "")
    return "".join(out)


def _ref_keys(ref: ET.Element) -> list[str]:
    """Every way to recognise a cited work: DOI, PubMed id and, for a distinctive one, title."""
    keys = []
    for e in ref.iter():
        kind = (e.get("pub-id-type") or e.get("ext-link-type") or "").lower()
        value = (e.get(_XLINK) if e.tag == "ext-link" else e.text) or ""
        if kind == "doi" and norm_doi(value):
            keys.append("doi:" + norm_doi(value))
        elif kind == "pmid" and value.strip().isdigit():
            keys.append("pmid:" + value.strip())
        elif e.tag == "article-title" and len(t := norm_title(_text(e))) >= 25:
            keys.append("title:" + t)
    return list(dict.fromkeys(keys))


def _cited(e: ET.Element, order: list[str]) -> set[str]:
    """Reference ids cited under `e`, with ranges ("12–15" links only its ends) filled in."""
    out: set[str] = set()
    for parent in e.iter():
        last = ""
        for c in parent:
            if c.tag != "xref" or c.get("ref-type") != "bibr":
                last = ""
                continue
            ids = [x for x in (c.get("rid") or "").split() if x in order]
            if ids and last:
                a, b = order.index(last), order.index(ids[0])
                out.update(order[a:b + 1] if 0 < b - a <= 60 else [])
            out.update(ids)
            last = ids[-1] if ids and (c.tail or "").strip() in ("-", "–", "—") else ""
    return out


def parse_jats(xml: str) -> dict[str, Any] | None:
    if "<!ENTITY" in xml:  # no real article defines its own, and they're how XML bombs work
        return None
    try:
        root = ET.fromstring(xml)
    except (ET.ParseError, ValueError):
        return None
    article = root if root.tag == "article" else root.find(".//article")
    if article is None:
        return None
    parts: list[tuple[str, str, str]] = []
    in_results: list[ET.Element] = []

    def walk(sec: ET.Element, inherit: str) -> None:
        title = _text(sec.find("title")).strip()
        kind = kind_of(title, kind_of(sec.get("sec-type") or "", inherit))
        if kind == "results":
            in_results.append(sec)
        for c in sec:
            if c.tag == "sec":
                walk(c, kind)
            elif c.tag in ("p", "list", "disp-quote", "boxed-text"):
                parts.append((kind, title, _text(c, ("table-wrap", "fig", "table", "graphic"))))

    body = article.find("body")
    for c in body if body is not None else ():
        if c.tag == "sec":
            walk(c, "other")
        elif c.tag == "p":
            parts.append(("other", "", _text(c)))
    for e in article.iter():
        fn = (e.get("fn-type") or "").lower()
        if e.tag in ("ack", "funding-group", "funding-statement"):
            parts.append(("funding", "", " ".join(_text(p) for p in e.iter("p")) or _text(e)))
        elif e.tag in ("fn", "notes") and ("coi" in fn or "conflict" in fn or kind_of(_text(e.find("title"))) == "conflicts"):
            parts.append(("conflicts", "", _text(e)))
        elif e.tag in ("fn", "notes") and ("financial" in fn or "supported" in fn):
            parts.append(("funding", "", _text(e)))
    back = article.find("back")
    for c in back.iter("sec") if back is not None else ():
        walk(c, "skip")

    refs = {r.get("id") or f"_{i}": _ref_keys(r) for i, r in enumerate(article.iter("ref"))}
    order = list(refs)
    used: set[str] = set()
    for e in [*in_results, *article.iter("table-wrap")]:
        used |= _cited(e, order)
    title = _text(article.find("front/article-meta/title-group/article-title"))
    # A review cites the studies it includes in its results and tables; everything else it cites is background.
    return {"title": clean(title), "sections": _dedupe(_sections(parts)), "studies": [refs[x] for x in order if x in used and refs[x]]}


def _dedupe(sections: list[Section]) -> list[Section]:
    seen: set[str] = set()
    return [s for s in sections if not (s["text"] in seen or seen.add(s["text"]))]  # type: ignore[func-returns-value]


# -- web pages (arXiv, publishers) -----------------------------------------------------------------------

class _Reader(HTMLParser):
    """Headings and paragraphs of a page, leaving out menus, scripts, tables and maths markup."""

    SKIP = {"script", "style", "nav", "footer", "aside", "form", "table", "noscript", "template", "svg", "button", "math"}
    VOID = {"br", "img", "hr", "input", "meta", "link", "source", "wbr", "col", "area", "base", "embed", "track", "param"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[tuple[int, str]] = []  # (heading level or 0, text)
        self.level = 0
        self.buffer: list[str] = []
        self.skipping: list[str] = []
        self.names: list[str] = []  # what the page says the paper is called
        self.in_title = False

    def flush(self) -> None:
        text = " ".join("".join(self.buffer).split())
        if text:
            self.blocks.append((self.level, text))
        self.buffer = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "title" and not self.skipping:
            self.in_title = True
            return
        if tag == "meta" and (dict(attrs).get("name") or "").lower() == "citation_title":
            self.names.append(dict(attrs).get("content") or "")
        if tag in self.VOID:
            self.buffer.append(" ")
            return
        if self.skipping:
            if tag == self.skipping[0]:
                self.skipping.append(tag)
            return
        if tag in self.SKIP:
            if tag == "math":
                self.buffer.append(" " + (dict(attrs).get("alttext") or "")[:80] + " ")
            self.skipping = [tag]
        elif re.fullmatch(r"h[1-6]", tag):
            self.flush()
            self.level = int(tag[1])
        elif tag in ("p", "div", "section", "li", "article", "blockquote", "dd", "dt"):
            self.flush()

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self.in_title = False
            return
        if self.skipping:
            if tag == self.skipping[0]:
                self.skipping.pop()
            return
        if re.fullmatch(r"h[1-6]", tag):
            self.flush()
            self.level = 0
        elif tag in ("p", "div", "section", "li", "article", "blockquote", "dd", "dt"):
            self.flush()

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.names.append(data)
        elif not self.skipping:
            self.buffer.append(data)


def parse_html(html: str) -> dict[str, Any]:
    r = _Reader()
    try:
        r.feed(html)
        r.close()
    except (AssertionError, ValueError):
        pass  # keep what was read before the broken part
    r.flush()
    parts: list[tuple[str, str, str]] = []
    path: list[tuple[int, str]] = []  # (heading level, kind) from the outermost heading in
    kind = heading = ""
    for level, text in r.blocks:
        if level:
            path = [x for x in path if x[0] < level]
            heading, kind = text, kind_of(text, path[-1][1] if path else "other")
            path.append((level, kind))
        elif len(text) >= 40 or kind in ("funding", "conflicts"):
            parts.append((kind or "other", heading, text))
    return {"title": clean(" ".join([*r.names, *(t for level, t in r.blocks if level == 1)]))[:1500], "sections": _sections(parts), "studies": []}


# -- PDFs ------------------------------------------------------------------------------------------------

_PDF_HEADING = re.compile(r"^(?:\d{1,2}(?:\.\d{1,2})*\.?\s+)?([A-Z][A-Za-z,&' -]{3,60})[.:]?$")


def parse_pdf_text(text: str) -> dict[str, Any]:
    """A PDF has no headings, only lines: a short line that names a usual section starts one."""
    parts: list[tuple[str, str, str]] = []
    kind, heading, lines = "other", "", []

    def flush() -> None:
        body = re.sub(r"(\w)-\n(?=[a-z])", r"\1", "\n".join(lines))  # rejoin words split across lines
        parts.append((kind, heading, body))
        lines.clear()

    for line in (x.strip() for x in text.splitlines()):
        m = _PDF_HEADING.match(line)
        found = kind_of(m.group(1), "") if m and len(m.group(1).split()) <= 7 else ""
        if found:
            flush()
            kind, heading = found, line
        else:
            lines.append(line)
    flush()
    return {"title": clean(text[:4000]), "sections": _sections(parts), "studies": []}


# -- is it this paper? -------------------------------------------------------------------------------------

def same_title(title: str, found: str) -> bool:
    words = {w for w in norm_title(title).split() if len(w) > 3} or set(norm_title(title).split())
    seen = set(norm_title(found).split())
    if len(words) < 2:
        return norm_title(title) in norm_title(found)
    return len(words & seen) >= 0.75 * len(words)


def usable(paper: dict[str, Any] | None, title: str, *, strict: bool = False) -> bool:
    """The right paper, and all of it. `strict` for web pages, where an abstract page can look like a short paper."""
    if not paper or not same_title(title, paper["title"]):
        return False
    kinds = {s["kind"] for s in paper["sections"]}
    long_enough = sum(len(s["text"]) for s in paper["sections"]) >= MIN_CHARS
    return long_enough and (not strict or len(kinds & {"methods", "results", "discussion"}) >= 2)


# -- finding a copy ------------------------------------------------------------------------------------------

def may_have_copy(c: Candidate) -> bool:
    return c.venue_type != "web" and bool(c.pmcid or c.arxiv_id or c.copies or norm_doi(c.doi))


def _decode(body: bytes, content_type: str) -> str:
    m = re.search(r"charset=([\w-]+)", content_type)
    try:
        return body.decode(m.group(1) if m else "utf-8", errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


def fetch(f: Fetcher, c: Candidate, cancelled: Callable[[], bool] = lambda: False) -> dict[str, Any]:
    """{"paper": {sections, studies, via, url, version}} or {"note": why only the abstract was read}."""
    note = "no free copy found"

    def attempt(url: str, via: str, version: str) -> dict[str, Any] | None:
        nonlocal note
        try:
            page = download(f, url, cancelled=cancelled)
        except Refused:
            raise
        except FetchError as e:
            if e.status not in (404, 410):
                note = str(e)
            return None
        if b"%PDF-" in page.body[:1024]:
            paper, strict = parse_pdf_text(pdftext.extract(page.body)), False
        elif via == "Europe PMC":
            paper, strict = parse_jats(_decode(page.body, page.content_type)), False
        else:
            paper, strict = parse_html(_decode(page.body, page.content_type)), via != "arXiv"
        if not paper or not usable(paper, c.title, strict=strict):
            note = "the free copy couldn't be read"
            return None
        return {"sections": paper["sections"], "studies": paper["studies"], "via": via, "url": url, "version": version}

    try:
        pmcid = c.pmcid
        if not pmcid and not c.arxiv_id and norm_doi(c.doi):
            try:
                pmcid = P.europepmc_open_id(f, norm_doi(c.doi))
            except FetchError:
                pass  # only a look-up: the other places are still worth trying
        if pmcid and (got := attempt(EPMC_XML.format(pmcid), "Europe PMC", "published")):
            return {"paper": got}
        if c.arxiv_id:
            for pattern in (ARXIV_HTML, ARXIV_PDF):
                if got := attempt(pattern.format(c.arxiv_id), "arXiv", "submitted"):
                    return {"paper": got}
        for copy in c.copies[:MAX_COPIES]:
            if cancelled():
                break
            if "arxiv.org" in copy["url"]:
                continue
            if got := attempt(copy["url"], copy["host"], copy["version"]):
                return {"paper": got}
    except Refused as e:
        note = str(e)
    return {"note": note}


def read_papers(f: Fetcher, papers: list[tuple[str, Candidate]], *, note: Callable[[str], None] = lambda _m: None,
                cancelled: Callable[[], bool] = lambda: False) -> dict[str, dict[str, Any]]:
    """Read up to MAX_READ of `papers` (label, candidate), most important first: label -> what `fetch` returns."""
    queue = [(x, c) for x, c in papers if may_have_copy(c)][:MAX_TRIED]
    out: dict[str, dict[str, Any]] = {}

    def one(item: tuple[str, Candidate]) -> tuple[str, dict[str, Any]]:
        label, c = item
        missed: dict[str, Any] = {}

        def make() -> dict[str, Any] | None:
            res = fetch(f, c, cancelled)
            missed.update(res if "paper" not in res else {})
            return res.get("paper")

        paper = f.keep(f"paper:{c.key}", make)
        return label, {"paper": paper} if paper else missed

    with ThreadPoolExecutor(max_workers=AT_ONCE) as pool:
        while queue and not cancelled():
            got = sum("paper" in r for r in out.values())
            if got >= MAX_READ:
                break
            batch, queue = queue[:min(AT_ONCE, MAX_READ - got)], queue[min(AT_ONCE, MAX_READ - got):]
            note(f"Reading full papers where there's a free copy ({got} read so far)")
            out.update(pool.map(one, batch))
    return out


# -- what Claude is sent ---------------------------------------------------------------------------------------

def _cut(text: str, limit: int) -> str:
    """At most `limit` characters, ending at a sentence where one ends nearby."""
    if len(text) <= limit:
        return text
    text = text[:limit]
    end = max(text.rfind(". "), text.rfind(".\n"))
    return (text[:end + 1] if end > limit * 0.6 else text.rsplit(" ", 1)[0]) + " […]"


def excerpt(sections: list[Section]) -> str:
    """The parts of a paper worth Claude's reading, each under its heading."""
    out = []
    main = any(s["kind"] in ("methods", "results") for s in sections)
    for kind, limit in (*BUDGET.items(), ("other", OTHER_BUDGET)):
        text = "\n".join(s["text"] for s in sections if s["kind"] == kind)
        if text and (kind != "other" or not main):
            out.append(f"{HEADING[kind]}: {_cut(text, limit)}")
    return "\n".join(out)
