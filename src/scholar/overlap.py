"""How far two reviews pool the same studies.

Two meta-analyses of the same twenty trials are one piece of evidence told twice. Where both were read in full, the
studies each cites in its results and tables are compared; otherwise their whole reference lists from OpenAlex are,
which is rougher because background papers are in there too.

The measure is the corrected covered area (Pieper 2014): for two reviews, shared studies / all different studies.
Over 10% is usually called high. It stays low when a small review sits inside a big one, so sharing half of the
smaller review's studies counts too.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

HIGH_CCA = 0.10
HIGH_SHARE = 0.5     # of the smaller review
MIN_LISTED = 3       # a shorter list than this wasn't read properly


@dataclass
class Overlap:
    shared: int
    smaller: int      # studies in the smaller review
    cca: float
    from_text: bool   # the studies in their results and tables, not whole reference lists

    @property
    def high(self) -> bool:
        return self.shared >= 2 and (self.cca > HIGH_CCA or self.shared / self.smaller >= HIGH_SHARE)

    @property
    def text(self) -> str:
        what = "the studies they pool" if self.from_text else "the papers they cite"
        return f"{self.shared} of {what} are the same (the smaller one has {self.smaller})"


def _compare(a: list[list[str]], b: list[list[str]], from_text: bool) -> Overlap | None:
    if min(len(a), len(b)) < MIN_LISTED:
        return None
    small, big = sorted((a, b), key=len)
    keys = {k for ref in big for k in ref}
    shared = sum(1 for ref in small if keys & set(ref))
    return Overlap(shared, len(small), shared / (len(a) + len(b) - shared), from_text)


def compare(a: dict[str, Any], b: dict[str, Any]) -> Overlap | None:
    """None when there's nothing to go on."""
    return (_compare(a.get("studies") or [], b.get("studies") or [], True)
            or _compare([[x] for x in a.get("refs") or []], [[x] for x in b.get("refs") or []], False))
