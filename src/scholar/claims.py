"""The claim check: does the passage a claim cites actually say it?

After the report is written, a second Claude call gets each claim with passages from the sources it cites, and
nothing else: not the question, the other claims, how sure the writer was, or who wrote the papers. It answers
supported, partly or not supported. Then code, not Claude, acts on it:

- not supported: the claim is removed;
- partly: it's replaced by a wording the passage does support, or removed if there isn't one;
- a source whose passage doesn't back the claim is taken off it, so it can't count as evidence later;
- a claim the check skipped is asked about once more, then removed.

`collect` finds the claims in a raw report (prompts.Report as a dict), `check` asks, `apply` edits the report.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from . import prompts, study

MAX_SOURCES = 6      # per claim
WHOLE = 1500         # a text this short is shown whole
CHUNK = 700
QUOTE = 600
VERDICTS = ("supported", "partly", "not_supported")

Texts = dict[str, str]  # label -> everything Claude was sent of that source


# -- finding the claims ---------------------------------------------------------------------------------

def sentences(text: str) -> list[str]:
    """Sentences, each keeping its own citations ("Naps help. [S1] Coffee..." -> "Naps help [S1].")."""
    text = re.sub(r"([.!?])\s*(\[S\d+(?:\s*,\s*S\d+)*\])", r" \2\1", " ".join((text or "").split()))
    out: list[str] = []
    for part in re.split(r"(?<=[.!?])\s+(?=[A-Z])", text):
        if out and re.search(r"(?:\b[A-Z]|\be\.g|\bi\.e|\bvs|\bal|\bapprox|\bDr)\.$", out[-1]):
            out[-1] += " " + part  # "in the U.S. Army" isn't two sentences
        elif part:
            out.append(part)
    return out


def _cited(text: str) -> list[str]:
    return [i.strip().upper() for m in study._CITE_RX.finditer(text or "") for i in m.group(1).split(",")]


def _bare(text: str) -> str:
    return re.sub(r"\s+([.,;:!?])", r"\1", re.sub(r"\s+", " ", study._CITE_RX.sub("", text or ""))).strip()


def collect(raw: dict[str, Any], known: set[str]) -> list[dict[str, Any]]:
    """Every claim that cites a source: [{id, text, sources}]. The id says where it goes back."""
    out: list[dict[str, Any]] = []

    def add(cid: str, text: str, ids: list[str]) -> None:
        ids = study._keep_ids(ids, known)
        if ids and _bare(text):
            out.append({"id": cid, "text": _bare(text), "sources": ids})

    parts = sentences(raw.get("short_answer") or "")
    basis = [*(raw.get("answer_sources") or []), *(i for p in parts for i in _cited(p))]
    for i, p in enumerate(parts):
        add(f"A{i + 1}", p, _cited(p) or basis)
    for i, f in enumerate(raw.get("findings") or []):
        add(f"F{i + 1}", f["claim"], [*f["sources"], *_cited(f["claim"])])
    for i, d in enumerate(raw.get("disagreements") or []):
        for k, side in enumerate(d["sides"]):
            add(f"D{i + 1}.{k + 1}", side["position"], [*side["sources"], *_cited(side["position"])])
    if raw.get("opposing_view"):
        ov = raw["opposing_view"]
        add("O1", ov["position"], [*ov["sources"], *_cited(ov["position"])])
    return out


# -- the passages ----------------------------------------------------------------------------------------

def _plain(text: str) -> str:
    """For comparing quotes: case, spacing, quote marks and dashes don't matter."""
    text = text.lower().translate(str.maketrans("“”‘’–—−", "\"\"''---"))
    return re.sub(r"\s+", " ", text).strip(" .\"'…")


def is_verbatim(quote: str, text: str) -> bool:
    return len(_plain(quote)) >= 15 and _plain(quote) in _plain(text)


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{4,}|\d+(?:\.\d+)?", text.lower())}


def _likeness(claim: str, text: str) -> float:
    """Shared words, with numbers counting double: a figure is what most needs checking."""
    return sum(2.0 if w[0].isdigit() else 1.0 for w in _words(claim) & _words(text))


def _chunks(text: str) -> list[str]:
    out = [""]
    for s in re.split(r"(?<=[.!?])\s+|\n", text):
        if out[-1] and len(out[-1]) + len(s) > CHUNK:
            out.append("")
        out[-1] = f"{out[-1]} {s[:CHUNK * 2]}".strip()
    return [c for c in out if c]


def passages(claim: str, text: str, quotes: list[str]) -> list[str]:
    """What the checker sees of one source: the writer's closest quote if it's really in the text, and the parts of the
    text closest to the claim, so a badly chosen quote doesn't sink a sound claim or prop up a weak one."""
    if len(text) <= WHOLE:
        return [text] if text.strip() else []
    real = sorted((q for q in quotes if is_verbatim(q, text)), key=lambda q: _likeness(claim, q), reverse=True)
    near = sorted(_chunks(text), key=lambda c: _likeness(claim, c), reverse=True)[:2]
    return [q[:QUOTE] for q in real[:1] if not any(is_verbatim(q, c) for c in near)] + near


# -- asking ----------------------------------------------------------------------------------------------

def check(items: list[dict[str, Any]], texts: Texts, quotes: list[dict[str, str]],
          ask: Callable[[str], prompts.ClaimChecks]) -> dict[str, dict[str, Any]]:
    """id -> verdict. `ask` makes the Claude call; claims it leaves out are asked about once more."""
    by_source: dict[str, list[str]] = {}
    for q in quotes:
        by_source.setdefault(q["source"].strip().upper(), []).append(q["text"])
    shown = {c["id"]: {"text": c["text"], "passages": {
        s: p for s in c["sources"][:MAX_SOURCES] if (p := passages(c["text"], texts.get(s, ""), by_source.get(s, [])))}}
        for c in items}
    out: dict[str, dict[str, Any]] = {}
    for _ in range(2):
        left = {k: v for k, v in shown.items() if k not in out and v["passages"]}
        if not left:
            break
        for v in ask(prompts.claims_user(left)).model_dump()["claims"]:
            cid = v["id"].strip().upper()
            if cid in left:
                out[cid] = {**v, "supported_by": study._keep_ids(v["supported_by"], set(left[cid]["passages"]))}
    return out


# -- acting on it ------------------------------------------------------------------------------------------

def _without(text: str, gone: set[str]) -> str:
    """`text` with these ids taken out of its citations. Unknown ids stay: check_report counts and removes them."""
    def fix(m: re.Match[str]) -> str:
        ids = [i.strip() for i in m.group(1).split(",") if i.strip().upper() not in gone]
        return f"[{', '.join(ids)}]" if ids else ""
    return re.sub(r"\s+([.,;])", r"\1", study._CITE_RX.sub(fix, text)).strip()


def _cite(text: str, ids: list[str]) -> str:
    text = _bare(text)
    end = text[-1] if text[-1] in ".!?" else "."
    return f"{text.rstrip('.!?')} [{', '.join(ids)}]{end}"


def apply(raw: dict[str, Any], items: list[dict[str, Any]], verdicts: dict[str, dict[str, Any]], known: set[str]) -> dict[str, Any]:
    """Edit `raw` in place. Returns the tally: {checked, supported, reworded, removed, changes: [...]}."""
    tally: dict[str, Any] = {"checked": len(items), "supported": 0, "reworded": 0, "removed": 0, "changes": []}
    kept: dict[str, dict[str, Any] | None] = {}
    for c in items:
        v = verdicts.get(c["id"]) or {"verdict": "not_supported", "supported_by": [], "reworded": "",
                                      "why": "It couldn't be checked against the text."}
        by, new = v["supported_by"], _bare(v["reworded"])
        if v["verdict"] == "supported" and by:
            kept[c["id"]] = {"gone": set(c["sources"]) - set(by), "by": by, "text": None}
            tally["supported"] += 1
            continue
        reworded = v["verdict"] == "partly" and by and len(new) >= 10
        kept[c["id"]] = {"gone": set(c["sources"]) - set(by), "by": by, "text": new} if reworded else None
        tally["reworded" if reworded else "removed"] += 1
        tally["changes"].append({"action": "reworded" if reworded else "removed", "was": c["text"], "now": new if reworded else "",
                                 "why": _bare(v["why"]), "sources": c["sources"]})

    def settle(cid: str, holder: dict[str, Any], field: str) -> bool:
        """Put the outcome into a claim that has its own source list; False = remove it."""
        if cid not in kept:
            return True  # it cited nothing known: check_synthesis deals with it
        k = kept[cid]
        if k is None:
            return False
        holder["sources"] = [i for i in holder["sources"] if i.strip().upper() not in k["gone"]]
        holder["sources"] += [i for i in k["by"] if i not in holder["sources"]]
        holder[field] = k["text"] if k["text"] is not None else _without(holder[field], k["gone"])
        return True

    parts = sentences(raw.get("short_answer") or "")
    answer, basis = [], []
    for i, p in enumerate(parts):
        cid = f"A{i + 1}"
        if cid not in kept:
            answer.append(p)
        elif (k := kept[cid]) is not None:
            answer.append(_without(p, k["gone"]) if k["text"] is None else _cite(k["text"], k["by"]))
            basis += k["by"]
    if any(c["id"].startswith("A") for c in items):
        raw["short_answer"] = " ".join(answer)
        raw["answer_sources"] = [i for i in raw["answer_sources"] if i.strip().upper() in basis or i.strip().upper() not in known]
        raw["answer_sources"] = raw["answer_sources"] or list(dict.fromkeys(basis))
    raw["findings"] = [f for i, f in enumerate(raw.get("findings") or []) if settle(f"F{i + 1}", f, "claim")]
    for i, d in enumerate(raw.get("disagreements") or []):
        d["sides"] = [s for k, s in enumerate(d["sides"]) if settle(f"D{i + 1}.{k + 1}", s, "position")]
    if raw.get("opposing_view") and not settle("O1", raw["opposing_view"], "position"):
        raw["opposing_view"] = None
    return tally
