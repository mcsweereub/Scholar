"""Spaced repetition, FSRS-lite: the FSRS-4.5 memory model with its published default weights.

Each card has a stability S (days until recall probability falls to 90 %) and a difficulty D (1-10).
A review rated 1 again / 2 hard / 3 good / 4 easy updates both, and the next review is due when
recall is predicted to drop to 90 %, which in this model is S days. No per-user optimisation: the
defaults are fitted on millions of reviews and are good enough for a personal tool.

Dates are whole days (ISO strings), since reviews are daily, not minute by minute. "Again" is due the
same day, so the card comes back at the end of the session.
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any

W = (0.4872, 1.4003, 3.7145, 13.8206, 5.1618, 1.2298, 0.8975, 0.031, 1.6474, 0.1367, 1.0461, 2.1072, 0.0793,
     0.3246, 1.587, 0.2272, 2.8755)
DECAY = -0.5
FACTOR = 19 / 81  # so that recall is 90 % after exactly S days
MAX_DAYS = 365
RATINGS = {1: "again", 2: "hard", 3: "good", 4: "easy"}


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def recall_probability(elapsed_days: float, stability: float) -> float:
    return (1 + FACTOR * elapsed_days / max(stability, 0.01)) ** DECAY


def _d0(rating: int) -> float:
    return _clamp(W[4] - (rating - 3) * W[5], 1, 10)


def _next_difficulty(d: float, rating: int) -> float:
    d2 = d - W[6] * (rating - 3)
    return _clamp(W[7] * _d0(4) + (1 - W[7]) * d2, 1, 10)


def _next_stability(s: float, d: float, r: float, rating: int) -> float:
    if rating == 1:
        return min(s, W[11] * d ** -W[12] * ((s + 1) ** W[13] - 1) * math.exp(W[14] * (1 - r)))
    hard = W[15] if rating == 2 else 1
    easy = W[16] if rating == 4 else 1
    return s * (1 + math.exp(W[8]) * (11 - d) * s ** -W[9] * (math.exp(W[10] * (1 - r)) - 1) * hard * easy)


def _memory(card: dict[str, Any], rating: int, today: date) -> tuple[float, float]:
    """Stability and difficulty after a review with this rating."""
    if not card.get("reps") or not card.get("stability"):
        return W[rating - 1], _d0(rating)
    last = date.fromisoformat(card["last_review"][:10]) if card.get("last_review") else today
    elapsed = max(0, (today - last).days)
    s, d = float(card["stability"]), float(card["difficulty"] or _d0(3))
    r = recall_probability(elapsed, s)
    return max(0.1, _next_stability(s, d, r, rating)), _next_difficulty(d, rating)


def intervals(card: dict[str, Any], today: date) -> dict[int, int]:
    """Days until the next review for each rating, kept in order (again <= hard <= good < easy)."""
    out = {1: 0}
    for rating in (2, 3, 4):
        s, _ = _memory(card, rating, today)
        out[rating] = int(_clamp(round(s), 1, MAX_DAYS))
    out[3] = max(out[3], out[2])
    out[4] = max(out[4], out[3] + 1)
    return out


def review(card: dict[str, Any], rating: int, today: date) -> dict[str, Any]:
    """The card's new scheduling fields after a review."""
    if rating not in RATINGS:
        raise ValueError("rating must be 1-4")
    s, d = _memory(card, rating, today)
    days = intervals(card, today)[rating]
    last = date.fromisoformat(card["last_review"][:10]) if card.get("last_review") else None
    return {"stability": round(s, 4), "difficulty": round(d, 4), "due": (today + timedelta(days=days)).isoformat(),
            "reps": int(card.get("reps") or 0) + 1, "lapses": int(card.get("lapses") or 0) + (1 if rating == 1 and card.get("reps") else 0),
            "last_review": today.isoformat(), "scheduled_days": days,
            "elapsed_days": (today - last).days if last else 0}
