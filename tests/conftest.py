from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from scholar import prompts
from scholar.api.app import create_app
from scholar.claude import Result
from scholar.jobs import Jobs
from scholar.sources.net import Fetcher
from scholar.store import Store

TOKEN = "test-token-0123456789"  # the hub contract requires at least 16 characters
AUTH = {"X-Hub-Token": TOKEN}
TODAY = date(2026, 12, 7)
FIXTURES = Path(__file__).parent / "fixtures"
RETRACTED_DOI = "10.1016/s0140-6736(97)11096-0"


def sample_plan() -> prompts.ResearchPlan:
    return prompts.ResearchPlan(
        domains=["biomedical"],
        queries=[prompts.SearchQuery(text="nap caffeine afternoon alertness", angle="core"),
                 prompts.SearchQuery(text="napping no effect cognitive performance", angle="contrasting"),
                 prompts.SearchQuery(text="napping systematic review meta-analysis", angle="review")],
        orientation="Nap")


def sample_synthesis() -> prompts.Synthesis:
    return prompts.Synthesis(
        summary="Short naps improved alertness in several studies [S1, S2]. One claim cites a source that doesn't exist [S99].",
        consensus="moderate",
        findings=[prompts.Finding(claim="Naps and caffeine both improve night-time performance.", sources=["S1"], strength="moderate"),
                  prompts.Finding(claim="An invented finding.", sources=["S42"], strength="strong")],
        disagreements=[prompts.Disagreement(point="Nap length", sides=[prompts.Side(position="Short is better", sources=["S2"]),
                                                                         prompts.Side(position="Long is better", sources=["S77"])],
                                            why="Different measures.")],
        opposing_view=prompts.OpposingView(position="Naps don't help", sources=["S3"], why_it_matters="Balance."),
        gaps=["Women were rarely studied."],
        reading_list=[prompts.ReadingItem(source="S50", role="start_here", why="Made up.", minutes=10),
                      prompts.ReadingItem(source="S2", role="core", why="Directly relevant.", minutes=20)],
        appraisals=[prompts.Appraisal(source="S1", design="trial", who="12 healthy adults", relevance=3, caveat="Small sample")],
        claims_vs_evidence="")


def sample_frame() -> prompts.Frame:
    return prompts.Frame(
        question_type="cause_effect",
        wordings=[prompts.Wording(text="Does a 20-minute nap after lunch change afternoon focus in healthy adults?",
                                  why="Names the dose, the time and the outcome."),
                  prompts.Wording(text="How does napping affect attention later in the day?", why="Broader.")],
        sub_questions=["What counts as a nap?", "How is focus measured?", "Does nap length matter?"],
        scope_note="Healthy adults; leave shift work for later.",
        hooks=[prompts.Hook(known="Coffee wakes me up", link="Another way of changing alertness to compare against.")],
        key_terms=[prompts.Term(term="sleep inertia", meaning="Grogginess just after waking.")],
        predictions=["Does a short nap raise, lower or not change afternoon focus?", "Is a 90-minute nap better than 20?"],
        warm_up=prompts.WarmUp(title="Notice your afternoon dip", kind="observe",
                               steps=["Rate your focus 1-10 at 2pm and 4pm for three days."], minutes=5,
                               why="You'll have your own data to compare with the studies."),
        encouragement="It's specific and you can test it on yourself.")


def sample_exercises() -> prompts.ExerciseSet:
    return prompts.ExerciseSet(exercises=[
        prompts.Exercise(kind="observe", title="Rate your afternoon focus", why="Your baseline, as in [S1] and [S99].",
                         steps=["Rate focus 1-10 at 2pm and 4pm.", "Do it for three workdays."], materials=["A notebook"],
                         minutes=5, difficulty="easy", check="You have six ratings and can see whether 4pm is lower.",
                         sources=["S1", "S42"]),
        prompts.Exercise(kind="experiment", title="Nap vs no nap for a week",
                         why="Tests the main finding [S2] on you.",
                         steps=["Nap 20 minutes after lunch on Mon, Wed, Fri.", "Skip it on Tue and Thu.",
                                "Rate focus at 4pm each day."],
                         materials=["A timer"], minutes=25, difficulty="medium",
                         check="If naps help you as in [S2], nap days score higher. One week can't rule out chance.",
                         sources=["S2"]),
        prompts.Exercise(kind="problem", title="  ", why="Blank title: dropped.", steps=["x"], materials=[], minutes=5,
                         difficulty="easy", check="", sources=[]),
    ], note="Start with the first.")


def sample_feedback() -> prompts.Feedback:
    return prompts.Feedback(verdict="partly", summary="You napped twice and rated focus [S7].",
                            went_well=["You kept the times fixed."],
                            against_evidence="Your nap days scored a little higher, in line with [S2, S88].",
                            next_step="Run a second week.", takeaway="A short nap helped me a little.")


def sample_recall() -> prompts.RecallMarking:
    return prompts.RecallMarking(
        score=140, summary="Good start [S1]. Fix the nap length [S99].",
        covered=[prompts.Point(point="Naps help alertness.", sources=["S1"])],
        missed=[prompts.Point(point="Grogginess after long naps.", sources=["S2"]),
                prompts.Point(point="An invented idea.", sources=["S42"])],
        wrong=[prompts.Correction(you_said="Naps are proven", correction="The evidence is limited [S2, S77].", sources=["S2"])],
        cards=[prompts.CardDraft(front="How long does grogginess last after a long nap?", back="About 30 minutes [S2].",
                                 sources=["S2"]),
               prompts.CardDraft(front="An invented card?", back="Made up [S50].", sources=["S50"]),
               prompts.CardDraft(front="What do short naps do to alertness?", back="Raise it a little [S1].", sources=["S1"])])


def sample_teach() -> prompts.TeachCritique:
    return prompts.TeachCritique(
        clarity=9, summary="Clear for a child.", worked=["The coffee comparison."], gaps=["What sleep inertia is."],
        errors=[prompts.Correction(you_said="Any nap helps", correction="Long naps can make you groggy [S2].", sources=["S2"]),
                prompts.Correction(you_said="X", correction="Invented [S9].", sources=["S9"])],
        jargon=["sleep inertia"], questions=["Why do I feel worse after a long nap?"], tip="Use one example.",
        cards=[prompts.CardDraft(front="Why can a long nap leave you groggy?", back="Sleep inertia [S2].", sources=["S2"])])


def sample_answer() -> prompts.AnswerReview:
    return prompts.AnswerReview(
        predictions=[prompts.PredictionCheck(id="P1", verdict="partly", evidence="A small boost [S1, S77].", note="Right direction."),
                     prompts.PredictionCheck(id="P9", verdict="wrong", evidence="Invented prediction.", note="")],
        answer_verdict="overstated", answer_feedback="You say naps always work; the evidence is limited [S2].",
        missing=["Sleep inertia [S2, S66]."], biggest_shift="You thought naps help a lot; the evidence says a little [S1].",
        follow_ups=[prompts.FollowUp(question="Does nap timing matter?", why="Naps before 1pm did better.", angle="deeper"),
                    prompts.FollowUp(question="Is caffeine plus a nap better than either?", why="No source tested it.", angle="gap"),
                    prompts.FollowUp(question="  ", why="blank", angle="sideways")])


def sample_report_plan(**over) -> prompts.ReportPlan:
    return prompts.ReportPlan(**{**sample_plan().model_dump(), "neutral_question": "How do short naps affect afternoon focus in adults?",
                                 "leading": False, "leading_why": "", "coverage": "covered", "coverage_note": "", **over})


def sample_report(**over) -> prompts.Report:
    base = sample_synthesis().model_dump()
    base["appraisals"] = [{"source": x, "design": "trial", "who": "12 healthy adults", "relevance": 3, "caveat": "",
                           "company_funded": False} for x in ("S1", "S2", "S3")]
    return prompts.Report(**{**base, "short_answer": "Short naps help alertness a little [S1, S2, S99].", "answer_sources": ["S1", "S2"],
                             "confidence": "high", "confidence_reason": "Two trials agree.",
                             "would_change": ["A large trial finding no difference."], "same_data": [], "quotes": [], **over})


def sample_first_reading(**over) -> prompts.FirstReading:
    return prompts.FirstReading(**{"gaps": ["Nothing on people over 65."], "best_review": "", "read_in_full": [], "searches": [
        prompts.SearchQuery(text="napping older adults cognition", angle="technical")], **over})


class FakeClaude:
    """Stands in for claude.complete: records each call and returns canned answers by schema."""

    def __init__(self):
        self.calls: list[dict[str, Any]] = []
        self.fail: str | None = None
        self.report_plan = sample_report_plan()
        self.report = sample_report()
        self.first_reading = sample_first_reading()
        self.verdicts: dict[str, dict[str, Any]] = {}  # claim id -> what to answer instead of "supported by every source shown"
        self.skips: set[str] = set()                   # claim ids the check leaves out
        self.usage = {"input_tokens": 100, "cache_read_input_tokens": 20, "cache_creation_input_tokens": 3, "output_tokens": 10}

    def _check(self, user: str) -> prompts.ClaimChecks:
        out = []
        for block in re.split(r"\n\n(?=\[)", user):
            m = re.search(r"^\[([AFDO][\d.]+)\]", block, re.M)
            if m and m.group(1) not in self.skips:
                out.append({"id": m.group(1), "why": "The passage says so.", "verdict": "supported",
                            "supported_by": re.findall(r"^  From (S\d+):", block, re.M), **self.verdicts.get(m.group(1), {})})
        return prompts.ClaimChecks(claims=out)

    def __call__(self, system, user, schema, *, model, feature="scholar", cancelled=None):
        self.calls.append({"system": system, "user": user, "schema": schema, "model": model, "feature": feature})
        if self.fail:
            return Result(None, model, self.fail)
        if schema is prompts.Frame:
            return Result(sample_frame(), model, None, 1.0)
        if schema is prompts.ResearchPlan:
            return Result(sample_plan(), model, None, 1.0)
        if schema is prompts.ReportPlan:
            return Result(self.report_plan, model, None, 1.0, self.usage)
        if schema is prompts.FirstReading:
            return Result(self.first_reading, model, None, 1.0, self.usage)
        if schema is prompts.ClaimChecks:
            return Result(self._check(user), model, None, 1.0, self.usage)
        if schema is prompts.Report:
            return Result(self.report, model, None, 1.0, self.usage)
        if schema is prompts.Synthesis:
            return Result(sample_synthesis(), model, None, 1.0)
        if schema is prompts.ExerciseSet:
            return Result(sample_exercises(), model, None, 1.0)
        if schema is prompts.Feedback:
            return Result(sample_feedback(), model, None, 1.0)
        if schema is prompts.RecallMarking:
            return Result(sample_recall(), model, None, 1.0)
        if schema is prompts.TeachCritique:
            return Result(sample_teach(), model, None, 1.0)
        if schema is prompts.AnswerReview:
            return Result(sample_answer(), model, None, 1.0)
        if schema is prompts.CardCheck:
            return Result(prompts.CardCheck(verdict="partly", feedback="Close [S2, S5].", rating=7), model, None, 1.0)
        raise AssertionError(f"unexpected schema {schema}")


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHOLAR_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("HUB_CLAUDE_MODEL", raising=False)
    monkeypatch.delenv("HUB_USAGE_FILE", raising=False)


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "t.sqlite3")
    yield s
    s.close()


@pytest.fixture
def fake_claude():
    return FakeClaude()


class FakeWeb:
    """The scholarly APIs, answered from recorded responses. Records every request made."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.fail: dict[str, int] = {}  # host -> status to return instead
        self.robots: dict[str, str] = {}  # host -> robots.txt (404 without one)
        self.pages: dict[str, tuple[int, str, bytes]] = {}  # url -> (status, content type, body): papers
        self.cited: list[dict[str, Any]] = []   # OpenAlex records the followed review cites
        self.citing: list[dict[str, Any]] = []  # and those that cite it
        oa = json.loads((FIXTURES / "openalex_search.json").read_text(encoding="utf-8"))
        # Make one result retracted per OpenAlex, and one retracted per Crossref only.
        oa["results"][4]["is_retracted"] = True
        oa["results"][3]["doi"] = "https://doi.org/" + RETRACTED_DOI
        self.openalex = oa
        self.fetcher = Fetcher(None, httpx.Client(transport=httpx.MockTransport(self.handle)))
        self.fetcher.pace = lambda *_: None  # nobody real to be polite to
        self.fetcher.resolve = lambda _host: ["93.184.215.14"]

    def handle(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(req)
        host, path = req.url.host, req.url.path
        if host in self.fail:
            return httpx.Response(self.fail[host], text="no")
        if path == "/robots.txt":
            return httpx.Response(200, text=self.robots[host]) if host in self.robots else httpx.Response(404)
        if str(req.url) in self.pages:
            status, content_type, body = self.pages[str(req.url)]
            return httpx.Response(status, headers={"content-type": content_type}, content=body)
        if path.endswith("/fullTextXML"):
            return httpx.Response(404)
        if host == "api.openalex.org" and path != "/works":
            work = next((w for w in [*self.openalex["results"], *self.cited, *self.citing]
                         if path.endswith(w["id"].rsplit("/", 1)[-1]) or w["doi"].split("doi.org/")[1] in path), None)
            return httpx.Response(200, json=work) if work else httpx.Response(404)
        if host == "api.openalex.org" and "filter" in req.url.params:
            return httpx.Response(200, json={"results": self.citing if req.url.params["filter"].startswith("cites:") else self.cited})
        if host == "api.openalex.org":
            return httpx.Response(200, json=self.openalex)
        if host == "www.ebi.ac.uk":
            return httpx.Response(200, text=(FIXTURES / "europepmc_search.json").read_text(encoding="utf-8"))
        if host == "api.semanticscholar.org":
            return httpx.Response(200, text=(FIXTURES / "s2_search.json").read_text(encoding="utf-8"))
        if host == "export.arxiv.org":
            return httpx.Response(200, text=(FIXTURES / "arxiv_search.xml").read_text(encoding="utf-8"))
        if host == "api.crossref.org":
            if RETRACTED_DOI in path.lower():
                return httpx.Response(200, text=(FIXTURES / "crossref_retracted.json").read_text(encoding="utf-8"))
            return httpx.Response(200, json={"message": {}})
        if host == "api.tavily.com":
            return httpx.Response(200, text=(FIXTURES / "tavily_search.json").read_text(encoding="utf-8"))
        if host == "en.wikipedia.org":
            name = "wiki_search.json" if path.endswith("api.php") else "wiki_summary.json"
            return httpx.Response(200, text=(FIXTURES / name).read_text(encoding="utf-8"))
        return httpx.Response(404)


@pytest.fixture
def web():
    return FakeWeb()


@pytest.fixture
def client(store, fake_claude, web):
    app = create_app(store, token=TOKEN, complete=fake_claude, jobs=Jobs(synchronous=True), today=lambda: TODAY,
                     fetcher=web.fetcher)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        c.headers.update(AUTH)
        yield c


def new_question(client, **extra) -> dict[str, Any]:
    body = {"topic_name": "Sleep", "text": "Do naps help focus?", "why": "I crash every afternoon at work.",
            "known": "Coffee wakes me up", **extra}
    r = client.post("/api/questions", json=body)
    assert r.status_code == 200, r.text
    return r.json()["question"]


def researched_question(client, store) -> dict[str, Any]:
    """A question with locked predictions and three sources (S1-S3) plus a synthesis, without searching."""
    q = new_question(client)
    client.put(f"/api/questions/{q['id']}/predictions",
               json={"predictions": [{"prompt": "Does a nap help?", "guess": "Yes, a bit", "confidence": 70}]})
    client.post(f"/api/questions/{q['id']}/predictions/lock")
    links = []
    for i in range(3):
        sid = store.upsert_source({"key": f"test:{i}", "title": f"Nap study {i + 1}", "year": 2020 + i, "tier": "trial"})
        links.append({"source_id": sid, "label": f"S{i + 1}", "rank": i, "queries": [0]})
    store.link_sources(q["id"], links)
    syn = sample_synthesis().model_dump()
    syn["summary"] = "Short naps improved alertness [S1, S2]."
    syn["findings"] = syn["findings"][:1]
    store.update_question(q["id"], {"synthesis": syn, "research": {"queries": []}})
    return store.question(q["id"])  # type: ignore[return-value]
