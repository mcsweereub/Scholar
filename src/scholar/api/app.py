"""Scholar's local API (hub backend contract v1: loopback only, /health open, token on the rest)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date
from importlib.metadata import version
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from .. import APP_ID, claude, srs, study
from .. import momentum as mo
from .. import report as reports
from .. import settings as paths
from ..hubcontract import HubGuard, SecurityHeaders
from ..jobs import Job, JobError, Jobs, QueueFull
from ..sources.model import TIERS
from ..sources.net import Fetcher
from ..store import SECRET_SETTINGS, Store, now

Level = Literal["new", "some", "solid"]
Kind = Literal["experiment", "build", "observe", "apply", "explain", "claim_check", "problem"]  # store.EXERCISE_KINDS
Status = Literal["suggested", "doing", "done", "skipped"]
Difficulty = Literal["easy", "medium", "stretch"]
DATE_RX = r"^\d{4}-\d{2}-\d{2}$"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


KEY_RX = r"^[A-Za-z0-9_.-]{0,120}$"


class SettingsIn(Strict):
    model: str | None = Field(default=None, pattern=r"^([A-Za-z0-9._:\[\]-]{1,100})?$")
    spelling: Literal["british", "american"] | None = None
    openalex_key: str | None = Field(default=None, pattern=KEY_RX)  # "" clears it
    s2_key: str | None = Field(default=None, pattern=KEY_RX)
    tavily_key: str | None = Field(default=None, pattern=KEY_RX)
    web_sources: bool | None = None
    momentum_dir: str | None = Field(default=None, max_length=400)  # checked: must hold Momentum's pyproject.toml
    momentum_auto: bool | None = None


Day = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


class PlanIn(Strict):
    """A topic's study plan (implementation intention): when and where you'll study, for how long, on which days."""
    when: str = Field(default="", max_length=120)    # "after my morning coffee", "7:30"
    where: str = Field(default="", max_length=120)   # "at the kitchen table"
    minutes: int = Field(default=20, ge=5, le=240)
    days: list[Day] = Field(default_factory=lambda: ["mon", "tue", "wed", "thu", "fri"], max_length=7)


class PlanLogIn(Strict):
    minutes: int = Field(ge=1, le=600)
    note: str = Field(default="", max_length=200)


class ResearchIn(Strict):
    skip_prediction: bool = False  # search without locking any guesses (they're locked empty)


class ReportIn(Strict):
    """Research mode: a question (or just a subject) in, a report out."""
    text: str = Field(min_length=3, max_length=500)
    topic_id: int | None = None
    topic_name: str | None = Field(default=None, max_length=80)  # blank: filed under DEFAULT_REPORT_TOPIC


class ReportRunIn(Strict):
    update: bool = False  # repeat the same searches and list what's new since last time
    anyway: bool = False  # search even though the subject looks outside what research papers cover


class TopicIn(Strict):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=2_000)
    prior_knowledge: str = Field(default="", max_length=10_000)
    level: Level = "new"


class TopicPatch(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=2_000)
    prior_knowledge: str | None = Field(default=None, max_length=10_000)
    level: Level | None = None


class QuestionIn(Strict):
    topic_id: int | None = None
    topic_name: str | None = Field(default=None, min_length=1, max_length=80)  # an existing name, or a new topic
    level: Level | None = None  # for a new topic
    text: str = Field(min_length=3, max_length=500)
    why: str = Field(default="", max_length=4_000)
    known: str = Field(default="", max_length=4_000)
    goal: str = Field(default="", max_length=4_000)
    parent_id: int | None = None


class QuestionPatch(Strict):
    title: str | None = Field(default=None, min_length=3, max_length=500)
    why: str | None = Field(default=None, max_length=4_000)
    known: str | None = Field(default=None, max_length=4_000)
    goal: str | None = Field(default=None, max_length=4_000)
    topic_id: int | None = None


class ApplyFrameIn(Strict):
    title: str = Field(min_length=3, max_length=500)
    sub_questions: list[str] = Field(default_factory=list, max_length=10)
    predictions: list[str] = Field(default_factory=list, max_length=8)


class PredictionIn(Strict):
    prompt: str = Field(min_length=1, max_length=500)
    guess: str = Field(default="", max_length=2_000)
    confidence: int | None = Field(default=None, ge=50, le=100)


class PredictionsIn(Strict):
    predictions: list[PredictionIn] = Field(default_factory=list, max_length=8)
    overall_guess: str = Field(default="", max_length=4_000)
    overall_confidence: int | None = Field(default=None, ge=50, le=100)


class GenerateIn(Strict):
    wishes: str = Field(default="", max_length=1_000)  # "no garden", "15 minutes a day", "something with code"
    kinds: list[Kind] = Field(default_factory=list, max_length=7)
    count: int = Field(default=4, ge=1, le=6)
    replace: bool = True  # replace Claude's suggestions you haven't started


class ExerciseIn(Strict):
    """An exercise you write yourself."""
    kind: Kind
    title: str = Field(min_length=3, max_length=200)
    why: str = Field(default="", max_length=2_000)
    steps: list[str] = Field(min_length=1, max_length=12)
    materials: list[str] = Field(default_factory=list, max_length=12)
    minutes: int | None = Field(default=None, ge=1, le=600)
    check_text: str = Field(default="", max_length=2_000)
    planned_for: str | None = Field(default=None, pattern=DATE_RX)


class ExercisePatch(Strict):
    title: str | None = Field(default=None, min_length=3, max_length=200)
    why: str | None = Field(default=None, max_length=2_000)
    steps: list[str] | None = Field(default=None, min_length=1, max_length=12)
    materials: list[str] | None = Field(default=None, max_length=12)
    minutes: int | None = Field(default=None, ge=1, le=600)
    difficulty: Difficulty | None = None
    check_text: str | None = Field(default=None, max_length=2_000)
    status: Status | None = None
    planned_for: str | None = Field(default=None, pattern=r"^(\d{4}-\d{2}-\d{2})?$")  # "" clears it


class LogIn(Strict):
    did: str = Field(default="", max_length=6_000)
    result: str = Field(default="", max_length=6_000)
    feedback: bool = True  # ask Claude for feedback straight away
    minutes: int | None = Field(default=None, ge=1, le=600)  # time it took (logged to Momentum when that's on)


class AttemptIn(Strict):
    text: str = Field(min_length=20, max_length=20_000)
    persona: str = Field(default="", max_length=200)  # teach only: who you're explaining it to


class CardIn(Strict):
    front: str = Field(min_length=3, max_length=500)
    back: str = Field(min_length=1, max_length=1_000)


class CardPatch(Strict):
    front: str | None = Field(default=None, min_length=3, max_length=500)
    back: str | None = Field(default=None, min_length=1, max_length=1_000)
    suspended: bool | None = None


class ReviewIn(Strict):
    rating: int = Field(ge=1, le=4)  # 1 again, 2 hard, 3 good, 4 easy
    answer: str = Field(default="", max_length=4_000)


class CheckIn(Strict):
    answer: str = Field(min_length=1, max_length=4_000)


class AnswerIn(Strict):
    answer: str = Field(max_length=20_000)
    review: bool = False  # also ask Claude to compare it with your predictions


class FollowUpIn(Strict):
    text: str = Field(min_length=3, max_length=500)
    why: str = Field(default="", max_length=4_000)


class FollowUpsIn(Strict):
    questions: list[FollowUpIn] = Field(min_length=1, max_length=6)


def _clean(items: list[str], limit: int = 500) -> list[str]:
    out: list[str] = []
    for s in items:
        s = s.strip()[:limit]
        if s and s not in out:
            out.append(s)
    return out


def public_settings(s: dict[str, Any]) -> dict[str, Any]:
    """Settings for the UI: API keys never leave the backend, only whether one is set."""
    out = {k: v for k, v in s.items() if k not in SECRET_SETTINGS}
    out.update({f"has_{k}": bool(s.get(k)) for k in SECRET_SETTINGS})
    return out


def create_app(store: Store, *, token: str, origins: list[str] | None = None, docs: bool = False,
               static_dir: Path | None = None, complete=None, jobs: Jobs | None = None, today=None,
               fetcher: Fetcher | None = None, momentum=None):
    """`complete`: the Claude call (claude.complete; tests pass a fake). `today`: a date function.
    `fetcher`: HTTP for the source searches (tests pass one over recorded responses).
    `momentum`: momentum_dir -> runner for Momentum's CLI (momentum.cli_runner; tests pass a fake)."""
    complete_fn = complete or claude.complete
    fetcher_ = fetcher or Fetcher(paths.data_dir() / "cache")
    job_runner = jobs or Jobs()
    today_fn = today or date.today
    momentum_fn = momentum or mo.cli_runner

    def momentum_run():
        d = store.settings().get("momentum_dir", "")
        if not d:
            raise HTTPException(409, "Set Momentum's folder in Settings first.")
        try:
            return momentum_fn(d)
        except mo.MomentumError as e:
            raise HTTPException(409, str(e)) from e

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        store.close()

    app = FastAPI(title="Scholar API", version=version("scholar"), lifespan=lifespan,
                  docs_url="/docs" if docs else None, redoc_url=None, openapi_url="/openapi.json" if docs else None)

    def topic_or_404(topic_id: int) -> dict[str, Any]:
        t = store.topic(topic_id)
        if not t:
            raise HTTPException(404, "No such topic.")
        return t

    def question_or_404(qid: int) -> dict[str, Any]:
        q = store.question(qid)
        if not q:
            raise HTTPException(404, "No such question.")
        return q

    def study_or_409(qid: int) -> dict[str, Any]:
        """A question on the study path. A report has no stages until "Study this" makes a study question from it."""
        q = question_or_404(qid)
        if q["mode"] != "study":
            raise HTTPException(409, "This is a research report. Choose “Study this” to work through it.")
        return q

    def submit(kind: str, label: str, work, *, lane: str = "think", question_id: int | None = None) -> dict[str, Any]:
        try:
            return {"job": job_runner.submit(kind, label, work, lane=lane, question_id=question_id)}
        except QueueFull as e:
            raise HTTPException(429, str(e)) from e

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "app": APP_ID, "version": version("scholar")}

    # -- status & settings ---------------------------------------------------------------------
    @app.get("/api/status")
    def status() -> dict[str, Any]:
        """Cheap: the UI polls it to notice changes made by background jobs."""
        s = store.settings()
        counts = store.one("SELECT (SELECT COUNT(*) FROM topics) AS topics, (SELECT COUNT(*) FROM questions) AS questions,"
                           " (SELECT COUNT(*) FROM questions WHERE stage = 'answered') AS answered,"
                           " (SELECT COUNT(DISTINCT source_id) FROM question_sources) AS sources") or {}
        counts["cards"] = store.card_counts(today_fn().isoformat())
        return {"app": APP_ID, "version": version("scholar"), "revision": store.revision(), "today": today_fn().isoformat(),
                "counts": counts, "jobs": job_runner.active(), "settings": public_settings(s),
                "model": claude.choose_model(s.get("model")), "hub_model": claude.hub_model()}

    @app.get("/api/system")
    def system() -> dict[str, Any]:
        """Slower checks for Settings: is Claude Code installed."""
        return {"claude_cli": claude.find_cli(), "models": [{"id": m, "label": label} for m, label in claude.MODELS],
                "data_dir": str(paths.data_dir())}

    @app.post("/api/cache/clear")
    def clear_cache() -> dict[str, Any]:
        """Forget cached search responses (they're kept a week), so the next search asks the APIs afresh."""
        n = 0
        if fetcher_.cache_dir and fetcher_.cache_dir.is_dir():
            for f in fetcher_.cache_dir.glob("*.cache"):
                f.unlink(missing_ok=True)
                n += 1
        return {"removed": n}

    @app.get("/api/settings")
    def get_settings() -> dict[str, Any]:
        return {"settings": public_settings(store.settings())}

    @app.put("/api/settings")
    def put_settings(body: SettingsIn) -> dict[str, Any]:
        if body.momentum_dir:
            try:
                body.momentum_dir = str(mo.check_dir(body.momentum_dir.strip()))
            except mo.MomentumError as e:
                raise HTTPException(422, str(e)) from e
        return {"settings": public_settings(store.save_settings(body.model_dump(exclude_none=True)))}

    # -- topics --------------------------------------------------------------------------------
    @app.get("/api/topics")
    def topics() -> dict[str, Any]:
        return {"topics": store.topics()}

    @app.post("/api/topics")
    def add_topic(body: TopicIn) -> dict[str, Any]:
        if store.topic_by_name(body.name):
            raise HTTPException(409, "You already have a topic with that name.")
        return {"topic": store.add_topic(body.name, body.description.strip(), body.prior_knowledge.strip(), body.level)}

    @app.get("/api/topics/{topic_id}")
    def get_topic(topic_id: int) -> dict[str, Any]:
        return {"topic": topic_or_404(topic_id), "questions": store.questions(topic_id)}

    @app.put("/api/topics/{topic_id}")
    def update_topic(topic_id: int, body: TopicPatch) -> dict[str, Any]:
        topic_or_404(topic_id)
        patch = body.model_dump(exclude_none=True)
        if "name" in patch:
            other = store.topic_by_name(patch["name"])
            if other and other["id"] != topic_id:
                raise HTTPException(409, "You already have a topic with that name.")
            patch["name"] = patch["name"].strip()
        return {"topic": store.update_topic(topic_id, patch)}

    # -- study plan + Momentum ------------------------------------------------------------------
    @app.put("/api/topics/{topic_id}/plan")
    def put_plan(topic_id: int, body: PlanIn) -> dict[str, Any]:
        t = topic_or_404(topic_id)
        old = t.get("plan") or {}
        plan = {**body.model_dump(), "when": body.when.strip(), "where": body.where.strip(),
                "habit_id": old.get("habit_id"), "habit_name": old.get("habit_name", "")}
        return {"topic": store.update_topic(topic_id, {"plan": plan})}

    @app.post("/api/topics/{topic_id}/plan/habit")
    def plan_habit(topic_id: int) -> dict[str, Any]:
        """Create the plan's habit in Momentum ('Study <topic>', a duration target on the plan's days)."""
        t = topic_or_404(topic_id)
        plan = t.get("plan") or {}
        if not plan:
            raise HTTPException(409, "Save a study plan first.")
        if plan.get("habit_id"):
            raise HTTPException(409, "This plan already has a habit in Momentum.")
        run = momentum_run()
        try:
            link = mo.add_habit(run, t, plan)
        except mo.MomentumError as e:
            raise HTTPException(502, str(e)) from e
        return {"topic": store.update_topic(topic_id, {"plan": {**plan, **link}})}

    @app.delete("/api/topics/{topic_id}/plan/habit")
    def unlink_habit(topic_id: int) -> dict[str, Any]:
        """Forget the link (the habit and its history stay in Momentum)."""
        t = topic_or_404(topic_id)
        plan = t.get("plan") or {}
        return {"topic": store.update_topic(topic_id, {"plan": {**plan, "habit_id": None, "habit_name": ""}} if plan else {})}

    @app.post("/api/topics/{topic_id}/plan/log")
    def plan_log(topic_id: int, body: PlanLogIn) -> dict[str, Any]:
        t = topic_or_404(topic_id)
        hid = (t.get("plan") or {}).get("habit_id")
        if not hid:
            raise HTTPException(409, "Create the plan's habit in Momentum first.")
        run = momentum_run()
        try:
            return {"logged": mo.log_minutes(run, hid, body.minutes, body.note.strip())}
        except mo.MomentumError as e:
            raise HTTPException(502, str(e)) from e

    @app.delete("/api/topics/{topic_id}")
    def delete_topic(topic_id: int) -> dict[str, Any]:
        store.delete_topic(topic_id)
        return {"ok": True}

    # -- questions -----------------------------------------------------------------------------
    @app.get("/api/questions")
    def questions(topic_id: int | None = None) -> dict[str, Any]:
        return {"questions": store.questions(topic_id)}

    @app.post("/api/questions")
    def add_question(body: QuestionIn) -> dict[str, Any]:
        if body.topic_id is not None:
            topic = topic_or_404(body.topic_id)
        elif body.topic_name and body.topic_name.strip():
            topic = store.topic_by_name(body.topic_name) or store.add_topic(body.topic_name, level=body.level or "new")
        else:
            raise HTTPException(422, "Pick a topic or name a new one.")
        parent = None
        if body.parent_id is not None:
            parent = question_or_404(body.parent_id)
            if parent["topic_id"] != topic["id"]:
                raise HTTPException(422, "A follow-up question belongs to the same topic as its parent.")
        q = store.add_question(topic["id"], body.text, why=body.why.strip(), known=body.known.strip(),
                               goal=body.goal.strip(), parent_id=parent["id"] if parent else None)
        return {"question": q, "topic": store.topic(topic["id"])}

    @app.get("/api/questions/{qid}")
    def get_question(qid: int) -> dict[str, Any]:
        q = question_or_404(qid)
        children = [c for c in store.questions(q["topic_id"]) if c["parent_id"] == qid]
        return {"question": q, "topic": store.topic(q["topic_id"]),
                "parent": store.question(q["parent_id"]) if q["parent_id"] else None,
                "study_id": (store.one("SELECT id FROM questions WHERE from_report = ?", (qid,)) or {}).get("id"),
                "children": children, "sources": store.question_sources(qid), "exercises": store.exercises(qid),
                "attempts": store.attempts(qid), "cards": store.cards(qid), "jobs": job_runner.recent(qid)[:10]}

    @app.put("/api/questions/{qid}")
    def update_question(qid: int, body: QuestionPatch) -> dict[str, Any]:
        question_or_404(qid)
        patch = body.model_dump(exclude_none=True)
        if "topic_id" in patch:
            topic_or_404(patch["topic_id"])
        for k in ("title", "why", "known", "goal"):
            if k in patch:
                patch[k] = patch[k].strip()
        return {"question": store.update_question(qid, patch)}

    @app.delete("/api/questions/{qid}")
    def delete_question(qid: int) -> dict[str, Any]:
        store.delete_question(qid)
        return {"ok": True}

    @app.post("/api/questions/{qid}/frame")
    def frame(qid: int) -> dict[str, Any]:
        study_or_409(qid)

        def work(job: Job):
            return study.frame(store, qid, complete_fn, job.note)

        return submit("frame", "Sharpening your question", work, question_id=qid)

    @app.post("/api/questions/{qid}/frame/apply")
    def apply_frame(qid: int, body: ApplyFrameIn) -> dict[str, Any]:
        """Keep a wording, the sub-questions and the prediction prompts you chose. Guesses you've
        already written for a prompt that's still there are kept."""
        q = study_or_409(qid)
        if q["predicted_at"]:
            raise HTTPException(409, "Your predictions are locked in, so the framing can't change now.")
        old = {p["prompt"]: p for p in q["predictions"]}
        predictions = [old.get(p, {"prompt": p, "guess": "", "confidence": None}) for p in _clean(body.predictions)]
        stage = "predict" if q["stage"] == "frame" else q["stage"]
        return {"question": store.update_question(qid, {"title": body.title.strip(), "sub_questions": _clean(body.sub_questions),
                                                        "predictions": predictions, "stage": stage})}

    @app.put("/api/questions/{qid}/predictions")
    def save_predictions(qid: int, body: PredictionsIn) -> dict[str, Any]:
        q = study_or_409(qid)
        if q["predicted_at"]:
            raise HTTPException(409, "Your predictions are locked in.")
        preds = [{"prompt": p.prompt.strip(), "guess": p.guess.strip(), "confidence": p.confidence} for p in body.predictions]
        return {"question": store.update_question(qid, {
            "predictions": preds, "overall_guess": body.overall_guess.strip(),
            "overall_confidence": body.overall_confidence,
            **({"stage": "predict"} if q["stage"] == "frame" else {})})}

    @app.post("/api/questions/{qid}/predictions/lock")
    def lock_predictions(qid: int) -> dict[str, Any]:
        """Commit to your guesses before reading anything. They can't be edited afterwards, which is
        what makes comparing them with the evidence worth doing."""
        q = study_or_409(qid)
        if q["predicted_at"]:
            return {"question": q}
        if not q["overall_guess"].strip() and not any(p.get("guess", "").strip() for p in q["predictions"]):
            raise HTTPException(422, "Write at least one guess first. A rough one is fine.")
        stage = "research" if q["stage"] in ("frame", "predict") else q["stage"]
        return {"question": store.update_question(qid, {"predicted_at": now(), "stage": stage})}

    @app.post("/api/questions/{qid}/research")
    def research(qid: int, body: ResearchIn) -> dict[str, Any]:
        """Find sources: Claude plans the searches, the backend runs them, Claude reads the abstracts.
        Predictions come first: you can't un-read the evidence."""
        q = study_or_409(qid)
        if not q["predicted_at"]:
            if not body.skip_prediction:
                raise HTTPException(409, "Lock in your predictions first, or choose to search without predicting.")
            store.update_question(qid, {"predicted_at": now(), "stage": "research"})
        if any(j["question_id"] == qid and j["kind"] == "research" for j in job_runner.active()):
            raise HTTPException(409, "Already searching for this question.")
        this_year = today_fn().year

        def work(job: Job):
            try:
                return study.research(store, qid, complete_fn, fetcher_, this_year=this_year, note=job.note,
                                      cancelled=job.cancel.is_set)
            except JobError:
                raise
            except Exception as e:  # noqa: BLE001 - a provider or parsing surprise: say what, keep the worker
                raise JobError(f"The search failed: {e.__class__.__name__}: {e}") from e

        return submit("research", "Finding sources", work, lane="research", question_id=qid)

    # -- research reports ----------------------------------------------------------------------
    def report_job(qid: int, *, update: bool = False, anyway: bool = False) -> dict[str, Any]:
        this_year = today_fn().year

        def work(job: Job):
            try:
                return reports.write(store, qid, complete_fn, fetcher_, this_year=this_year, update=update, anyway=anyway,
                                     note=job.note, cancelled=job.cancel.is_set)
            except JobError:
                raise
            except Exception as e:  # noqa: BLE001 - a provider or parsing surprise: say what, keep the worker
                raise JobError(f"The report failed: {e.__class__.__name__}: {e}") from e

        return submit("report", "Updating your report" if update else "Writing your report", work, lane="research", question_id=qid)

    @app.post("/api/reports")
    def add_report(body: ReportIn) -> dict[str, Any]:
        """Ask for a report: creates the question and starts writing straight away."""
        if body.topic_id is not None:
            topic = topic_or_404(body.topic_id)
        else:
            topic = store.report_topic(body.topic_name or "")
        q = store.add_question(topic["id"], body.text, mode="research")
        try:
            job = report_job(q["id"])
        except HTTPException:  # too many jobs waiting: don't leave an empty report behind
            store.delete_question(q["id"])
            raise
        return {"question": store.question(q["id"]), **job}

    @app.post("/api/questions/{qid}/report")
    def rerun_report(qid: int, body: ReportRunIn) -> dict[str, Any]:
        """Write it (again), or update it."""
        q = question_or_404(qid)
        if q["mode"] != "research":
            raise HTTPException(409, "This question is on the study path: search again from its Sources.")
        if busy("report", qid):
            raise HTTPException(409, "Already working on this report.")
        if body.update and not q["report"]:
            raise HTTPException(409, "There's no report to update yet.")
        return report_job(qid, update=body.update, anyway=body.anyway)

    @app.post("/api/questions/{qid}/study")
    def study_report(qid: int) -> dict[str, Any]:
        """Take a finished report into the study path (a linked question with the same evidence)."""
        q = question_or_404(qid)
        if q["mode"] != "research":
            raise HTTPException(409, "This question is already on the study path.")
        if not q["synthesis"]:
            raise HTTPException(409, "There's no evidence in this report to study.")
        return {"question": store.study_from_report(qid)}

    # -- exercises (Do) ------------------------------------------------------------------------
    def exercise_or_404(eid: int) -> dict[str, Any]:
        e = store.exercise(eid)
        if not e:
            raise HTTPException(404, "No such exercise.")
        return e

    def busy(kind: str, question_id: int) -> bool:
        return any(j["question_id"] == question_id and j["kind"] == kind for j in job_runner.active())

    @app.post("/api/questions/{qid}/exercises/generate")
    def generate_exercises(qid: int, body: GenerateIn) -> dict[str, Any]:
        """Claude designs practical exercises from what the sources found."""
        q = study_or_409(qid)
        if not q["synthesis"]:
            raise HTTPException(409, "Find sources first: exercises are built from what they say.")
        if busy("exercises", qid):
            raise HTTPException(409, "Already designing exercises for this question.")

        def work(job: Job):
            return study.exercises(store, qid, complete_fn, wishes=body.wishes, kinds=list(body.kinds), count=body.count,
                                   replace=body.replace, note=job.note)

        return submit("exercises", "Designing exercises", work, question_id=qid)

    @app.post("/api/questions/{qid}/exercises")
    def add_exercise(qid: int, body: ExerciseIn) -> dict[str, Any]:
        q = study_or_409(qid)
        if len(store.exercises(qid)) >= study.MAX_EXERCISES:
            raise HTTPException(409, "This question has as many exercises as it can hold. Remove some first.")
        values = body.model_dump()
        values.update(origin="you", status="doing", difficulty="medium", title=body.title.strip(), why=body.why.strip(),
                      check_text=body.check_text.strip(), steps=_clean(body.steps, 1_000),
                      materials=_clean(body.materials, 1_000))
        if not values["steps"]:
            raise HTTPException(422, "Write at least one step.")
        [eid] = store.add_exercises(qid, [values])
        if q["stage"] in ("frame", "predict", "research"):
            store.update_question(qid, {"stage": "do"})
        return {"exercise": store.exercise(eid)}

    @app.put("/api/exercises/{eid}")
    def update_exercise(eid: int, body: ExercisePatch) -> dict[str, Any]:
        exercise_or_404(eid)
        patch = body.model_dump(exclude_none=True)
        for k in ("title", "why", "check_text"):
            if k in patch:
                patch[k] = patch[k].strip()
        for k in ("steps", "materials"):
            if k in patch:
                patch[k] = _clean(patch[k], 1_000)
        if "steps" in patch and not patch["steps"]:
            raise HTTPException(422, "Write at least one step.")
        if patch.get("planned_for") == "":
            patch["planned_for"] = None
        return {"exercise": store.update_exercise(eid, patch)}

    @app.delete("/api/exercises/{eid}")
    def delete_exercise(eid: int) -> dict[str, Any]:
        store.delete_exercise(eid)
        return {"ok": True}

    def feedback_job(e: dict[str, Any]) -> dict[str, Any]:
        def work(job: Job):
            return study.feedback(store, e["id"], complete_fn, job.note)

        return submit("feedback", "Reading what you did", work, question_id=e["question_id"])

    @app.post("/api/exercises/{eid}/log")
    def log_exercise(eid: int, body: LogIn) -> dict[str, Any]:
        """What you did and what happened. Marks the exercise done; Claude's feedback follows as a job."""
        exercise_or_404(eid)
        did, result = body.did.strip(), body.result.strip()
        if not (did or result):
            raise HTTPException(422, "Write what you did or what happened.")
        e = store.update_exercise(eid, {"did": did, "result": result, "status": "done", "logged_at": now(), "feedback": None})
        out: dict[str, Any] = {"exercise": e}
        if body.minutes and e:
            out.update(auto_log(e, body.minutes))
        if body.feedback and e:
            out.update(feedback_job(e))
        return out

    def auto_log(e: dict[str, Any], minutes: int) -> dict[str, Any]:
        """With momentum_auto on, a finished exercise's minutes go to its topic's habit. Never fails the log."""
        s = store.settings()
        q = store.question(e["question_id"])
        hid = ((store.topic(q["topic_id"]) or {}).get("plan") or {}).get("habit_id") if q else None
        if not (s.get("momentum_auto") and s.get("momentum_dir") and hid):
            return {}
        try:
            return {"momentum": mo.log_minutes(momentum_fn(s["momentum_dir"]), hid, minutes, f"Scholar: {e['title']}")}
        except mo.MomentumError as err:
            return {"momentum_error": str(err)}

    @app.post("/api/exercises/{eid}/feedback")
    def exercise_feedback(eid: int) -> dict[str, Any]:
        e = exercise_or_404(eid)
        if not (e["did"].strip() or e["result"].strip()):
            raise HTTPException(409, "Log what you did first.")
        return feedback_job(e)

    # -- remember: recall, teach, cards, review --------------------------------------------------
    def attempt_or_404(aid: int) -> dict[str, Any]:
        a = store.attempt(aid)
        if not a:
            raise HTTPException(404, "No such attempt.")
        return a

    def card_or_404(cid: int) -> dict[str, Any]:
        c = store.card(cid)
        if not c:
            raise HTTPException(404, "No such card.")
        return c

    def mark_job(a: dict[str, Any]) -> dict[str, Any]:
        today = today_fn().isoformat()

        def work(job: Job):
            return study.mark_attempt(store, a["id"], complete_fn, today=today, note=job.note)

        label = "Marking what you remembered" if a["kind"] == "recall" else "Reading your explanation"
        return submit(a["kind"], label, work, question_id=a["question_id"])

    def new_attempt(qid: int, kind: str, body: AttemptIn) -> dict[str, Any]:
        q = study_or_409(qid)
        if not q["synthesis"]:
            raise HTTPException(409, "Find sources first: your writing is checked against what they say.")
        if busy(kind, qid):
            raise HTTPException(409, "Claude is still reading your last one.")
        persona = body.persona.strip() if kind == "teach" else ""
        if kind == "teach" and not persona:
            raise HTTPException(422, "Say who you're explaining it to.")
        a = store.add_attempt(qid, kind, body.text.strip(), persona)  # saved first: a failed call never loses it
        return {"attempt": a, **mark_job(a)}

    @app.post("/api/questions/{qid}/recall")
    def recall(qid: int, body: AttemptIn) -> dict[str, Any]:
        """What you remember with the sources closed. Claude marks it; the gaps become recall cards."""
        return new_attempt(qid, "recall", body)

    @app.post("/api/questions/{qid}/teach")
    def teach(qid: int, body: AttemptIn) -> dict[str, Any]:
        """Your explanation for a persona (a 12-year-old, a sceptical friend). Claude critiques it."""
        return new_attempt(qid, "teach", body)

    @app.post("/api/attempts/{aid}/mark")
    def mark(aid: int) -> dict[str, Any]:
        a = attempt_or_404(aid)
        if busy(a["kind"], a["question_id"]):
            raise HTTPException(409, "Claude is already reading this.")
        return mark_job(a)

    @app.delete("/api/attempts/{aid}")
    def delete_attempt(aid: int) -> dict[str, Any]:
        store.delete_attempt(aid)  # its cards stay: they're yours now
        return {"ok": True}

    @app.post("/api/questions/{qid}/cards")
    def add_card(qid: int, body: CardIn) -> dict[str, Any]:
        question_or_404(qid)
        [cid] = store.add_cards(qid, [{"front": body.front.strip(), "back": body.back.strip(), "origin": "you"}],
                                today_fn().isoformat())
        return {"card": store.card(cid)}

    @app.put("/api/cards/{cid}")
    def update_card(cid: int, body: CardPatch) -> dict[str, Any]:
        card_or_404(cid)
        patch = body.model_dump(exclude_none=True)
        for k in ("front", "back"):
            if k in patch:
                patch[k] = patch[k].strip()
        return {"card": store.update_card(cid, patch)}

    @app.delete("/api/cards/{cid}")
    def delete_card(cid: int) -> dict[str, Any]:
        store.delete_card(cid)
        return {"ok": True}

    def with_preview(c: dict[str, Any], today: date) -> dict[str, Any]:
        return {**c, "preview": srs.intervals(c, today)}

    @app.get("/api/review")
    def review_queue(topic_id: int | None = None, question_id: int | None = None) -> dict[str, Any]:
        """Cards due today or earlier, each with the days until it's next due for each rating."""
        today = today_fn()
        cards = store.due_cards(today.isoformat(), topic_id=topic_id, question_id=question_id)
        labels: dict[int, dict[str, Any]] = {}
        for c in cards:
            if c["question_id"] not in labels:
                labels[c["question_id"]] = {s["label"]: {"id": s["id"], "title": s["title"], "year": s["year"], "tier": s["tier"]}
                                            for s in store.question_sources(c["question_id"]) if s.get("label")}
            c["source_info"] = [{"label": lab, **labels[c["question_id"]][lab]} for lab in c["sources"]
                                if lab in labels[c["question_id"]]]
        return {"cards": [with_preview(c, today) for c in cards], "counts": store.card_counts(today.isoformat()),
                "reviewed_today": store.reviewed_on(today.isoformat())}

    @app.post("/api/cards/{cid}/review")
    def review_card(cid: int, body: ReviewIn) -> dict[str, Any]:
        c = card_or_404(cid)
        today = today_fn()
        sched = srs.review(c, body.rating, today)
        return {"card": store.record_review(cid, body.rating, body.answer.strip(), sched), "next_in_days": sched["scheduled_days"]}

    @app.post("/api/cards/{cid}/check")
    def check_card(cid: int, body: CheckIn) -> dict[str, Any]:
        """Claude compares your typed answer with the card's; you still choose the rating."""
        c = card_or_404(cid)

        def work(job: Job):
            return study.check_card(store, cid, body.answer.strip(), complete_fn, job.note)

        return submit("check", "Checking your answer", work, question_id=c["question_id"])

    # -- answer & follow-ups -----------------------------------------------------------------------
    @app.put("/api/questions/{qid}/answer")
    def save_answer(qid: int, body: AnswerIn) -> dict[str, Any]:
        """Your answer in your own words. With review: Claude compares it and your locked predictions with
        the evidence (the reveal), and suggests follow-up questions."""
        q = study_or_409(qid)
        answer = body.answer.strip()
        if body.review:
            if not q["synthesis"]:
                raise HTTPException(409, "Find sources first: your answer is compared with what they say.")
            if len(answer) < 20:
                raise HTTPException(422, "Write a few sentences first.")
            if busy("answer", qid):
                raise HTTPException(409, "Claude is already reading your answer.")
        q = store.update_question(qid, {"answer": answer})
        if not body.review:
            return {"question": q}

        def work(job: Job):
            return study.review_answer(store, qid, complete_fn, job.note)

        return {"question": q, **submit("answer", "Comparing with your predictions", work, question_id=qid)}

    @app.post("/api/questions/{qid}/followups")
    def add_followups(qid: int, body: FollowUpsIn) -> dict[str, Any]:
        """Add follow-up questions under this one (same topic). Ones suggested by the reveal are marked added."""
        q = study_or_409(qid)
        added = []
        for f in body.questions:
            child = store.add_question(q["topic_id"], f.text, why=f.why.strip(), parent_id=qid)
            added.append(child)
        review = q.get("answer_review")
        if review:
            by_text = {c["text"].strip().lower(): c["id"] for c in added}
            for f in review.get("follow_ups") or []:
                f["added_id"] = f.get("added_id") or by_text.get(f["question"].strip().lower())
            store.update_question(qid, {"answer_review": review})
        return {"questions": added}

    # -- today & notifications -------------------------------------------------------------------
    @app.get("/api/today")
    def today_view() -> dict[str, Any]:
        """What to do today: reviews due, exercises planned or in progress."""
        today = today_fn().isoformat()
        ex = store.planned_exercises(today)
        for e in ex:
            e["question_title"] = e["question_title"] or e["question_text"]
        return {"today": today, "cards": store.card_counts(today), "reviewed_today": store.reviewed_on(today), "exercises": ex,
                "calibration": study.calibration(study.all_checks(store)),
                "answered": sum(1 for q in store.questions() if q["stage"] == "answered")}

    @app.get("/api/notifications")
    def notifications(after: int = 0, limit: int = 50) -> dict[str, Any]:
        """Polled by MyHub every minute (?after=<last id>). Reviews due and exercises planned for today are
        each announced once a day."""
        today = today_fn().isoformat()
        due = store.card_counts(today)["due"]
        if due:
            store.notify(f"due:{today}", f"{due} recall card{'s' if due != 1 else ''} to review",
                         f"About {max(1, round(due * 0.4))} min in Scholar's Review.")
        for e in store.planned_exercises(today):
            if e["planned_for"] == today:
                store.notify(f"ex:{e['id']}:{today}", f"Planned for today: {e['title']}",
                             f"{e['minutes']} min" if e["minutes"] else "An exercise in Scholar.")
        return {"notifications": store.notifications(max(0, after), min(max(limit, 1), 200))}

    # -- sources -------------------------------------------------------------------------------
    @app.get("/api/sources")
    def library(topic_id: int | None = None, tier: str | None = None, q: str = "") -> dict[str, Any]:
        if tier is not None and tier not in TIERS:
            raise HTTPException(422, "Unknown evidence tier.")
        return {"sources": store.library(topic_id, tier, q[:100])}

    @app.get("/api/sources/{source_id}")
    def get_source(source_id: int) -> dict[str, Any]:
        s = store.source(source_id)
        if not s:
            raise HTTPException(404, "No such source.")
        return {"source": s, "questions": store.source_questions(source_id)}

    # -- jobs ----------------------------------------------------------------------------------
    @app.get("/api/jobs")
    def list_jobs(question_id: int | None = None) -> dict[str, Any]:
        return {"jobs": job_runner.recent(question_id)[:20]}

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str) -> dict[str, Any]:
        j = job_runner.get(job_id)
        if not j:
            raise HTTPException(404, "No such job (Scholar may have restarted).")
        return {"job": j}

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel_job(job_id: str) -> dict[str, Any]:
        return {"ok": job_runner.cancel(job_id)}

    # The page shell and assets hold no data and must load before the UI can send the token.
    if static_dir and (static_dir / "index.html").is_file():
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="ui")
    guarded = HubGuard(app, token, open_paths={"/", "/index.html", "/favicon.svg"}, open_prefixes=("/assets/",))
    origins = list(origins or [])
    secured = SecurityHeaders(guarded, origins=origins)
    if not origins:
        return secured  # same origin only (the desktop window loads the UI from this server)
    # The hub (or Vite dev server) is another loopback origin. CORS sits outside the guard so
    # preflights, which never carry the token, are answered.
    return CORSMiddleware(secured, allow_origins=origins, allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                          allow_headers=["X-Hub-Token", "Content-Type"])
