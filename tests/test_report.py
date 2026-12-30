"""Research mode: the rules that don't depend on Claude (neutral wording, balance, caps), and the report end to end."""
from __future__ import annotations

import copy
import json
import subprocess
import sys
import threading
import time
from typing import Any

import pytest

from scholar import claude, cli, prompts, report
from scholar.jobs import JobError
from scholar.sources import model

from .conftest import RETRACTED_DOI, new_question, sample_report, sample_report_plan


def src(tier="trial", **over) -> dict[str, Any]:
    return {"tier": tier, "venue_type": "journal", "abstract": "We studied something.", "tldr": "", "flags": [], "author_keys": [],
            "year": 2020, "published": "", "title": "A paper", "appraisal": None, **over}


def limits(sources: dict[str, dict[str, Any]], *, basis=None, same=(), **kw) -> tuple[str, set[str]]:
    lines = report.evidence_lines(sources, list(same))
    out = report.confidence_limits(basis if basis is not None else list(sources), sources, lines, **kw)
    return report.capped("high", out), {x["code"] for x in out}


INDUSTRY = [{"code": "industry", "kind": "warning", "label": "Funded by a company"}]


# -- confidence caps -----------------------------------------------------------------------------------

def test_abstracts_cap_at_medium_until_a_full_paper_is_read():
    two = {"S1": src(), "S2": src()}
    assert limits(two) == ("medium", {"abstracts"})
    two["S2"]["full_text"] = "The whole paper."
    assert limits(two) == ("high", set())


def test_one_study_is_low_and_one_review_is_medium():
    full = {"full_text": "x"}
    assert limits({"S1": src(**full)}) == ("low", {"one_study"})
    assert limits({"S1": src("synthesis", **full)}) == ("medium", {"one_review"})
    # what counts is what the answer rests on, not how many papers were found
    assert limits({"S1": src(**full), "S2": src(**full), "S3": src(**full)}, basis=["S1"]) == ("low", {"one_study"})


def test_same_authors_or_data_count_once():
    team = {"author_keys": ["lee|ji", "park|min", "cho|ara"], "full_text": "x"}
    other = {"author_keys": ["novak|eva", "horak|jan", "maly|petr"], "full_text": "x"}
    assert limits({"S1": src(**team), "S2": src(**team)}) == ("low", {"one_study"})
    assert limits({"S1": src(**team), "S2": src(**other)}) == ("high", set())
    level, codes = limits({"S1": src(**team), "S2": src(**other)}, same=[{"sources": ["S1", "S2", "S9"], "why": "same cohort"}])
    assert level == "low" and codes == {"one_study"}


@pytest.mark.parametrize("over,code", [
    ({"tier": "preprint"}, "preprints"),
    ({"tier": "synthesis", "venue_type": "preprint-server"}, "preprints"),  # a review posted as a preprint still is one
    ({"flags": INDUSTRY}, "industry"),
    ({"appraisal": {"company_funded": True}}, "industry"),
    ({"tier": "opinion"}, "weak_design"),
    ({"abstract": ""}, "titles"),
])
def test_only_weak_kinds_are_low_but_one_better_source_lifts_it(over, code):
    level, codes = limits({"S1": src(**over), "S2": src(**over)})
    assert level == "low" and code in codes
    level, codes = limits({"S1": src(**over), "S2": src()})
    assert level == "medium" and code not in codes


def test_unusable_sources_support_nothing():
    danger = [{"code": "concern", "kind": "danger", "label": "Expression of concern"}]
    for bad in (src("web"), src(flags=danger), src(appraisal={"relevance": 1})):
        assert limits({"S1": bad, "S2": bad}) == ("none", {"no_support"})
    assert limits({"S1": src()}, basis=[]) == ("none", {"no_support"})


def test_conflict_and_a_failed_contrary_search_cap_it():
    two = {"S1": src(full_text="x"), "S2": src(full_text="x")}
    assert limits(two, consensus="mixed")[0] == "medium"
    assert limits(two, consensus="weak")[0] == "low"
    assert limits(two, consensus="none")[0] == "none"
    assert limits(two, contrary_ran=False) == ("low", {"no_contrary"})


def test_caps_never_raise_confidence():
    assert report.capped("low", [{"code": "abstracts", "max": "medium", "text": ""}]) == "low"


def test_author_matching():
    k = model.author_key
    assert k("Jane Q. Smith") == "smith|jane" and k("Smith JQ", surname_first=True) == "smith|j."
    assert k("José Núñez") == k("Jose Nunez") and k("WHO") == ""
    assert model.same_author("smith|jane", "smith|j.") and not model.same_author("smith|jane", "smith|john")
    wang = ["a|a", "wang|yi", "b|b"]
    assert not model.same_team(wang, ["c|c", "wang|yi", "d|d"])  # one common name in the middle proves nothing
    assert model.same_team(wang, ["a|a", "c|c", "d|d"]) and model.same_team(wang, ["wang|yi"])
    assert not model.same_team([], wang)


# -- neutral wording and balance -------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "Why is sugar so bad for you?", "Isn’t it true that coffee is dangerous?", "Naps are great, right?",
    "Prove that vitamin C cures colds", "How harmful are vaccines?", "Why sugar is poison",
    "Why don't doctors tell you about fasting?", "Is the ketogenic diet a scam?", "What's the truth about seed oils?"])
def test_leading_wording_is_spotted(text):
    assert report.leading_signs(text)


@pytest.mark.parametrize("text", [
    "How does sugar affect health in adults?", "Is there evidence that naps improve focus?", "Do naps beat coffee for focus?",
    "Why do some habits stick?", "Why is the sky blue?", "How do seed oils affect heart disease risk?"])
def test_neutral_wording_passes(text):
    assert report.leading_signs(text) == []


def test_neutral_question_never_keeps_leading_words():
    asked = "Why is sugar so bad for you?"
    ok = sample_report_plan(neutral_question="How does sugar affect health?", leading=True)
    assert report.neutral_question(asked, ok) == "How does sugar affect health?"
    slipped = sample_report_plan(neutral_question=asked, leading=False)
    assert report.neutral_question(asked, slipped) == "What does research show, for and against, about nap caffeine afternoon alertness?"
    assert report.neutral_question("Do naps help?", sample_report_plan(neutral_question="")) == "Do naps help?"
    assert not report.leading_signs(report.neutral_question(asked, sample_report_plan(neutral_question="")))


def test_there_is_always_a_contrary_and_a_review_search():
    q = prompts.SearchQuery
    out = report.balanced_queries([q(text="nap focus adults", angle="core")])
    assert [x.angle for x in out] == ["core", "contrasting", "review"]
    assert "no effect" in out[1].text and "systematic review" in out[2].text
    many = [*(q(text=f"nap {i}", angle="core") for i in range(8)), q(text="nap harms", angle="contrasting"),
            q(text="nap overview", angle="review")]
    out = report.balanced_queries(many)
    assert len(out) == 6 and out[-2].text == "nap harms" and out[-1].text == "nap overview systematic review"
    assert report.balanced_queries([q(text="  ", angle="core")]) == []


# -- end to end --------------------------------------------------------------------------------------------

LEADING = "Why are naps so good for you?"


def ask(client, text=LEADING, **extra) -> dict[str, Any]:
    r = client.post("/api/reports", json={"text": text, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def detail(client, qid: int) -> dict[str, Any]:
    return client.get(f"/api/questions/{qid}").json()


def test_report_end_to_end(client, fake_claude, web):
    fake_claude.report_plan = sample_report_plan(leading=True, leading_why="It presumed naps are good.")
    r = ask(client)
    assert r["job"]["state"] == "done", r["job"]
    d = detail(client, r["question"]["id"])
    q, rep, syn = d["question"], d["question"]["report"], d["question"]["synthesis"]
    assert q["mode"] == "research" and q["topic_name"] == "Research"
    assert q["title"] == rep["question"] == fake_claude.report_plan.neutral_question
    assert rep["asked"] == LEADING and rep["leading"] and not q["predicted_at"]

    # the words as typed reach the planning call only
    plan_call, write_call = fake_claude.calls
    assert LEADING in plan_call["user"] and LEADING not in write_call["user"] + write_call["system"]
    assert "presumed naps" not in write_call["user"] and rep["question"] in write_call["user"]

    # Claude said high; the rules say otherwise, and say why. Invented ids are gone.
    assert rep["claimed"] == "high" and rep["confidence"] in ("low", "medium")
    assert "abstracts" in {x["code"] for x in rep["limits"]}
    assert rep["answer"] == "Short naps help alertness a little [S1, S2]." and syn["dropped_citations"] >= 4
    labels = {s["label"] for s in d["sources"]}
    assert set(rep["used"]) <= labels and rep["newest"]["label"] in labels
    found = q["research"]
    assert {"contrasting", "review"} <= {x["angle"] for x in found["queries"]}
    assert all(x["ran"] and x["found"] for x in found["queries"])
    assert found["used"] == len(rep["used"]) and any((e["doi"] or "").lower() == RETRACTED_DOI for e in found["excluded"])


def test_findings_are_sorted_and_capped():
    f = prompts.Finding
    raw = sample_report(findings=[f(claim="Weak", sources=["S3"], strength="strong"),
                                  f(claim="Web only", sources=["S4"], strength="strong"),
                                  f(claim="Solid", sources=["S1", "S2"], strength="strong")]).model_dump()
    sent = [("S1", src()), ("S2", src("synthesis")), ("S3", src()), ("S4", src("web"))]
    syn, extra = report.check_report(raw, sent, contrary_ran=True)
    assert [(x["claim"], x["strength"]) for x in syn["findings"]] == [("Solid", "strong"), ("Weak", "limited")]
    assert extra["confidence"] == "medium"


def test_an_answer_with_nothing_behind_it_is_replaced():
    raw = sample_report(short_answer="Naps cure everything [S77].", answer_sources=["S77"]).model_dump()
    _, extra = report.check_report(raw, [("S1", src())], contrary_ran=True)
    assert extra["confidence"] == "none" and extra["answer"] == report.NO_EVIDENCE


def test_opposing_sources_dont_prop_up_the_answer():
    raw = sample_report(answer_sources=["S1", "S3"]).model_dump()  # S3 is the opposing view
    _, extra = report.check_report(raw, [("S1", src()), ("S2", src()), ("S3", src())], contrary_ran=True)
    assert extra["basis"] == ["S1"] and extra["confidence"] == "low"


def test_subject_outside_research_says_so_and_can_be_searched_anyway(client, fake_claude, web):
    fake_claude.report_plan = sample_report_plan(coverage="not_covered", coverage_note="Prices change daily: check the shops.")
    qid = ask(client, "What's the cheapest laptop right now?")["question"]["id"]
    d = detail(client, qid)
    rep = d["question"]["report"]
    assert rep["confidence"] == "none" and rep["answer"] == report.NOT_COVERED and rep["coverage_note"] and not d["sources"]
    assert web.requests == [] and len(fake_claude.calls) == 1
    assert client.post(f"/api/questions/{qid}/study").status_code == 409
    assert client.post(f"/api/questions/{qid}/report", json={"anyway": True}).json()["job"]["state"] == "done"
    assert detail(client, qid)["sources"]


def test_nothing_found_is_an_answer_but_failed_services_are_not(client, web, monkeypatch):
    web.fail = {"api.openalex.org": 429, "www.ebi.ac.uk": 503}
    r = ask(client)
    assert r["job"]["state"] == "failed" and "rate limited" in r["job"]["error"] and r["question"]["report"] is None
    web.fail = {}
    monkeypatch.setattr("scholar.sources.search.P.openalex_search", lambda *a, **k: [])
    monkeypatch.setattr("scholar.sources.search.P.europepmc_search", lambda *a, **k: [])
    client.post(f"/api/questions/{r['question']['id']}/report", json={})
    rep = detail(client, r["question"]["id"])["question"]["report"]
    assert rep["confidence"] == "none" and rep["answer"] == report.NO_EVIDENCE


def test_partly_failed_service_is_reported(client, monkeypatch):
    from scholar.sources import search
    from scholar.sources.net import FetchError
    real = search.P.openalex_search

    def flaky(f, q, *a):
        if "no effect" in q:
            raise FetchError("HTTP 500", 500)
        return real(f, q, *a)

    def down(*a, **k):
        raise FetchError("HTTP 503", 503)

    monkeypatch.setattr(search.P, "openalex_search", flaky)
    monkeypatch.setattr(search.P, "europepmc_search", down)
    q = detail(client, ask(client)["question"]["id"])["question"]
    assert q["research"]["providers"]["openalex"]["note"].startswith("1 of 3 searches failed")
    assert q["research"]["providers"]["europepmc"]["status"] == "failed"
    assert q["report"]["confidence"] == "low" and "no_contrary" in {x["code"] for x in q["report"]["limits"]}


# -- update ------------------------------------------------------------------------------------------------

def update(client, qid) -> dict[str, Any]:
    return client.post(f"/api/questions/{qid}/report", json={"update": True}).json()["job"]


def test_update_lists_whats_new_and_leaves_a_report_alone_when_nothing_is(client, fake_claude, web):
    qid = ask(client)["question"]["id"]
    first = detail(client, qid)["question"]["report"]
    n = len(fake_claude.calls)
    assert update(client, qid)["result"]["rewritten"] is False
    assert len(fake_claude.calls) == n and detail(client, qid)["question"]["report"]["answer"] == first["answer"]

    fresh = copy.deepcopy(web.openalex["results"][0])
    fresh.update(id="https://openalex.org/W999", doi="https://doi.org/10.5555/new.1", publication_year=2026,
                 publication_date="2026-11-20", display_name="A new randomised trial of afternoon naps in office workers")
    web.openalex["results"].insert(0, fresh)
    res = update(client, qid)["result"]
    assert res["new"] == 1 and res["rewritten"] is True
    assert len(fake_claude.calls) == n + 1  # the same searches again: no new plan
    d = detail(client, qid)
    ch = d["question"]["report"]["changes"]
    titles = {s["label"]: s["title"] for s in d["sources"]}
    assert [titles[x] for x in ch["sources"]] == [fresh["display_name"]]
    assert ch["before"]["answer"] == first["answer"]
    assert d["question"]["report"]["newest"] == {"label": ch["sources"][0], "date": "2026-11-20"}


def test_update_reports_a_new_retraction(client, web):
    qid = ask(client)["question"]["id"]
    title = web.openalex["results"][0]["display_name"]
    web.openalex["results"][0]["is_retracted"] = True
    assert update(client, qid)["result"]["rewritten"] is True
    d = detail(client, qid)
    assert [a["title"] for a in d["question"]["report"]["changes"]["alerts"]] == [title]
    assert title not in [s["title"] for s in d["sources"]]


def test_failed_or_stopped_update_changes_nothing(client, store, fake_claude, web):
    qid = ask(client)["question"]["id"]
    before = detail(client, qid)
    web.fail = {"api.openalex.org": 500}
    job = update(client, qid)
    assert job["state"] == "failed" and "unchanged" in job["error"]
    web.fail = {}
    web.openalex["results"] = web.openalex["results"][1:]
    web.openalex["results"][0].update(doi="https://doi.org/10.5555/new.2",
                                      display_name="Another new paper about afternoon naps and focus")
    stop = threading.Event()

    def stopping(*a, **k):
        stop.set()
        return fake_claude(*a, **k)

    with pytest.raises(JobError, match="Stopped"):
        report.write(store, qid, stopping, web.fetcher, this_year=2026, update=True, cancelled=stop.is_set)
    after = detail(client, qid)
    assert after["question"]["report"] == before["question"]["report"]
    assert [(s["label"], s["id"]) for s in after["sources"]] == [(s["label"], s["id"]) for s in before["sources"]]


def test_update_skips_the_cache(tmp_path):
    import httpx

    from scholar.sources.net import Fetcher
    calls: list[Any] = []

    def answer(r):
        calls.append(r)
        return httpx.Response(200, json={"n": len(calls)})

    f = Fetcher(tmp_path, httpx.Client(transport=httpx.MockTransport(answer)))
    assert f.get("https://x.test/a") == f.get("https://x.test/a") == {"n": 1}
    assert f.fresh().get("https://x.test/a") == {"n": 2}
    assert f.get("https://x.test/a") == {"n": 2}  # and refreshes it for everyone


# -- study this ----------------------------------------------------------------------------------------------

def test_study_this_marks_the_answer_as_seen(client, fake_claude):
    rid = ask(client)["question"]["id"]
    report_view = detail(client, rid)
    for path, body in (("frame", None), ("research", {"skip_prediction": True}), ("predictions/lock", None)):
        assert client.post(f"/api/questions/{rid}/{path}", json=body).status_code == 409
    q = client.post(f"/api/questions/{rid}/study").json()["question"]
    assert q["mode"] == "study" and q["stage"] == "frame" and q["from_report"] == rid and q["answer_seen_at"]
    assert client.post(f"/api/questions/{rid}/study").json()["question"]["id"] == q["id"]  # only once
    assert detail(client, rid)["study_id"] == q["id"]
    d = detail(client, q["id"])
    assert [(s["label"], s["id"]) for s in d["sources"]] == [(s["label"], s["id"]) for s in report_view["sources"]]

    client.put(f"/api/questions/{q['id']}/predictions",
               json={"predictions": [{"prompt": "Do naps help?", "guess": "Yes", "confidence": 95}]})
    client.post(f"/api/questions/{q['id']}/predictions/lock")
    client.put(f"/api/questions/{q['id']}/answer", json={"answer": "Naps help alertness a little.", "review": True})
    rv = detail(client, q["id"])["question"]["answer_review"]
    assert rv["predictions"] and rv["calibration"] is None
    assert client.get("/api/today").json()["calibration"] is None
    assert "already read a report" in fake_claude.calls[-1]["user"]
    client.delete(f"/api/questions/{rid}")
    assert detail(client, q["id"])["question"]["answer_seen_at"]  # outlives the report


def test_a_normal_question_is_untouched(client):
    q = new_question(client)
    assert q["mode"] == "study" and q["answer_seen_at"] is None and q["report"] is None
    assert client.post(f"/api/questions/{q['id']}/report", json={}).status_code == 409
    assert client.post("/api/reports", json={"text": "Do naps help?", "nope": 1}).status_code == 422


# -- the CLI ---------------------------------------------------------------------------------------------------

@pytest.fixture
def cli_report(monkeypatch, fake_claude, web):
    monkeypatch.setattr(cli, "_complete", lambda: fake_claude)
    monkeypatch.setattr(cli, "_fetcher", lambda: web.fetcher)


def test_cli_research(capsys, store, cli_report):
    db = str(store.path)
    assert cli.main(["--db", db, "research", LEADING, "--topic", "Sleep", "--json"]) == 0
    io = capsys.readouterr()
    out = json.loads(io.out)
    assert out["mode"] == "research" and out["topic"] == "Sleep" and out["report"]["confidence"] in ("low", "medium")
    assert "Searching" in io.err and "found" not in out["report"]
    assert cli.main(["--db", db, "research", "--update", str(out["question_id"])]) == 0
    io = capsys.readouterr()
    assert "Nothing new since" in io.err
    order = ["SHORT ANSWER", "WHAT THE EVIDENCE SHOWS", "WHERE STUDIES DISAGREE", "WHAT ISN'T KNOWN",
             "WHAT WOULD CHANGE THE ANSWER", "SOURCES", "HOW IT WAS SEARCHED"]
    at = [io.out.index(h) for h in order]
    assert at == sorted(at) and "abstracts, not full papers" in io.out and f"You asked: {LEADING}" in io.out
    assert cli.main(["--db", db, "show", str(out["question_id"])]) == 0
    assert "SHORT ANSWER" in capsys.readouterr().out


def test_cli_research_errors(capsys, store, cli_report, fake_claude):
    db = str(store.path)
    assert cli.main(["--db", db, "research"]) == 2
    assert cli.main(["--db", db, "research", "--update", "99"]) == 2
    fake_claude.fail = "Claude Code isn't installed."
    assert cli.main(["--db", db, "research", "Do naps help?"]) == 2
    assert "is saved" in capsys.readouterr().err


# -- stopping Claude ---------------------------------------------------------------------------------------------

def test_stop_ends_a_running_call():
    started = time.monotonic()
    run = claude._cancellable_run(lambda: time.monotonic() - started > 0.5)
    with pytest.raises(claude.Cancelled):
        run([sys.executable, "-c", "import time; time.sleep(30)"], input="x", capture_output=True, timeout=60, text=True)
    assert time.monotonic() - started < 10


def test_cancellable_run_behaves_like_run():
    run = claude._cancellable_run(lambda: False)
    code = "import sys, time; t = sys.stdin.read(); time.sleep(1); print(len(t))"
    p = run([sys.executable, "-c", code], input="y" * 200_000, capture_output=True, timeout=30, text=True)
    assert p.returncode == 0 and p.stdout.strip() == "200000"
    with pytest.raises(subprocess.TimeoutExpired):
        run([sys.executable, "-c", "import time; time.sleep(30)"], input="", capture_output=True, timeout=1, text=True)
