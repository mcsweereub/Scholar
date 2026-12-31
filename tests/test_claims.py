"""The claim check: what the checker sees, and what code does with its verdicts."""
from __future__ import annotations

from typing import Any

from scholar import claims, prompts, report

from .conftest import FakeClaude, sample_report

KNOWN = {"S1", "S2", "S3"}
TEXTS = {"S1": "Naps of 20 minutes cut reaction time by 11 ms in 40 adults.", "S2": "Night workers felt less sleepy after a nap.",
         "S3": "We found no change in mood."}


def raw(**over) -> dict[str, Any]:
    return sample_report(**{"short_answer": "Naps help a little [S1, S2]. They cure tiredness [S3].", "answer_sources": ["S1", "S2", "S3"],
                            "findings": [{"claim": "Naps speed reactions by 11 ms.", "sources": ["S1", "S2"], "strength": "strong"},
                                         {"claim": "Naps lift mood.", "sources": ["S3"], "strength": "moderate"}],
                            "disagreements": [], "opposing_view": None, **over}).model_dump()


def run(r: dict[str, Any], fake: FakeClaude, quotes=()) -> dict[str, Any]:
    items = claims.collect(r, KNOWN)
    verdicts = claims.check(items, TEXTS, list(quotes), lambda user: fake("", user, prompts.ClaimChecks, model="m").value)
    return claims.apply(r, items, verdicts, KNOWN)


def test_sentences_keep_their_citations():
    assert claims.sentences("Naps help. [S1] Coffee does too [S2, S3]. More in the U.S. Army, e.g. Rangers.") == [
        "Naps help [S1].", "Coffee does too [S2, S3].", "More in the U.S. Army, e.g. Rangers."]


def test_the_checker_sees_only_claims_and_passages(fake_claude):
    r = raw()
    run(r, fake_claude)
    user = fake_claude.calls[0]["user"]
    assert "[F1] Naps speed reactions by 11 ms.\n  From S1: Naps of 20 minutes" in user
    assert "strong" not in user and "Two trials agree" not in user and "question" not in user.lower()
    assert "Night workers" in user.split("[F1]")[1].split("[F2]")[0] and "mood" not in user.split("[F1]")[1].split("[F2]")[0]


def test_unsupported_goes_and_partly_is_reworded(fake_claude):
    fake_claude.verdicts = {
        "A2": {"verdict": "not_supported", "supported_by": [], "why": "It says nothing about a cure."},
        "F1": {"supported_by": ["S1"]},
        "F2": {"verdict": "partly", "supported_by": ["S3"], "reworded": "One study found no change in mood [S1]."}}
    r = raw()
    tally = run(r, fake_claude)
    assert r["short_answer"] == "Naps help a little [S1, S2]." and r["answer_sources"] == ["S1", "S2"]
    assert r["findings"][0]["sources"] == ["S1"]  # S2 didn't back it, so it can't count as evidence for it
    assert r["findings"][1]["claim"] == "One study found no change in mood."
    assert (tally["checked"], tally["supported"], tally["reworded"], tally["removed"]) == (4, 2, 1, 1)
    assert [c["action"] for c in tally["changes"]] == ["removed", "reworded"]


def test_verdicts_that_dont_add_up_count_as_unsupported(fake_claude):
    fake_claude.verdicts = {"F1": {"supported_by": []}, "F2": {"verdict": "partly", "reworded": ""}, "A1": {"supported_by": ["S9"]},
                            "A2": {"supported_by": ["S1"]}}  # S1 wasn't cited for it
    r = raw()
    assert run(r, fake_claude)["removed"] == 4 and r["findings"] == [] and r["short_answer"] == ""


def test_a_skipped_claim_is_asked_about_again_then_removed(fake_claude):
    fake_claude.skips = {"F2"}
    r = raw()
    tally = run(r, fake_claude)
    assert len(fake_claude.calls) == 2 and "[F2]" in fake_claude.calls[1]["user"] and "[F1]" not in fake_claude.calls[1]["user"]
    assert tally["removed"] == 1 and len(r["findings"]) == 1


def test_disagreements_and_the_opposing_view_are_checked_too(fake_claude):
    fake_claude.verdicts = {"O1": {"verdict": "not_supported", "supported_by": []}, "D1.2": {"verdict": "not_supported", "supported_by": []}}
    r = raw(disagreements=[{"point": "Length", "why": "", "sides": [{"position": "Short is best", "sources": ["S1"]},
                                                                   {"position": "Long is best", "sources": ["S2"]}]}],
            opposing_view={"position": "Naps do nothing", "sources": ["S3"], "why_it_matters": ""})
    run(r, fake_claude)
    assert r["opposing_view"] is None and len(r["disagreements"][0]["sides"]) == 1


def test_an_answer_that_fails_is_replaced_by_the_best_finding(fake_claude):
    fake_claude.verdicts = {x: {"verdict": "not_supported", "supported_by": []} for x in ("A1", "A2")}
    r = raw()
    run(r, fake_claude)
    sent = [(x, {"tier": "trial", "abstract": t, "flags": [], "title": "T"}) for x, t in TEXTS.items()]
    _, extra = report.check_report(r, sent, contrary_ran=True)
    assert "didn't hold up" in extra["answer"] and "11 ms [S1, S2]." in extra["answer"]
    assert extra["confidence"] == "low" and extra["basis"] == ["S1", "S2"]


def test_everything_failing_means_no_evidence(fake_claude):
    fake_claude.verdicts = {x: {"verdict": "not_supported", "supported_by": []} for x in ("A1", "A2", "F1", "F2")}
    r = raw()
    run(r, fake_claude)
    _, extra = report.check_report(r, [("S1", {"tier": "trial", "abstract": "x", "flags": [], "title": "T"})], contrary_ran=True)
    assert extra["answer"] == report.NO_EVIDENCE and extra["confidence"] == "none"


def test_passages_come_from_the_text_itself():
    filler = "The invented clinic opened at nine and closed at five on every weekday of the year. " * 40
    text = f"{filler}Reaction time fell by 11 ms after a nap (95% CI 4 to 18). {filler}Funding came from a bedding firm. {filler}"
    got = claims.passages("Naps cut reaction time by 11 ms", text, ["Reaction time fell by 99 ms after a nap", "Funding came from a “bedding” firm"])
    assert "11 ms" in got[0] and not any("99 ms" in p for p in got) and all(len(p) <= 2 * claims.CHUNK for p in got)
    assert claims.is_verbatim("funding  came from a bedding firm", text)
    assert claims.passages("anything", "Short text.", []) == ["Short text."] and claims.passages("x", "", []) == []
