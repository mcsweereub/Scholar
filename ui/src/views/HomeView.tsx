import { useEffect, useState } from "react";
import { useApi } from "../api";
import type { Shell } from "../App";
import type { Calibration, CardCounts, Question, TodayExercise } from "../types";
import { calibrationText } from "./AnswerTab";
import { KIND } from "./DoTab";
import { PageHead, StageBadge, timeAgo } from "../ui";
import { NewQuestion } from "./NewQuestion";

const PRINCIPLES = [
  ["Start with a question", "Not a course. A question you care about gives every new fact a place to go."],
  ["Guess first", "Predict before you read. Finding out you were wrong is memorable."],
  ["Do something with it", "Every source turns into an exercise: try it, build it, notice it, use it."],
  ["Rebuild from memory", "Close the source and write what you remember, then check it."],
  ["Teach it", "Explaining it simply shows you exactly where the gaps are."],
];

export function HomeView({ shell }: { shell: Shell }) {
  const api = useApi();
  const [questions, setQuestions] = useState<Question[]>([]);
  const [today, setToday] = useState<{ today: string; cards: CardCounts; reviewed_today: number; exercises: TodayExercise[]; calibration: Calibration | null; answered: number } | null>(null);
  useEffect(() => {
    api.questions().then((r) => setQuestions(r.questions), () => undefined);
    api.today().then(setToday, () => undefined);
  }, [api, shell.version]);

  const going = questions.filter((q) => q.mode === "study" && q.stage !== "answered");
  const reports = questions.filter((q) => q.mode === "research");

  return (
    <>
      <PageHead title="What do you want to understand?" sub="Pick something you're genuinely curious about. Scholar helps you study it properly: credible sources, things to do, and practice remembering it. Or just ask for a report." />
      {today && (today.cards.due > 0 || today.exercises.length > 0 || today.reviewed_today > 0) && (
        <section className="sch-card sch-today">
          <h2>Today</h2>
          <div className="sch-today-grid">
            <div>
              <h4>Review</h4>
              {today.cards.due > 0 ? (
                <>
                  <p className="sch-small">
                    {today.cards.due} recall card{today.cards.due === 1 ? "" : "s"} due
                    {today.cards.new ? ` (${today.cards.new} new)` : ""}, about {Math.max(1, Math.round(today.cards.due * 0.4))} min.
                  </p>
                  <button className="sch-primary" onClick={() => shell.go("review")}>
                    Start review
                  </button>
                </>
              ) : (
                <p className="sch-small sch-muted">
                  {today.reviewed_today > 0 ? `Done: ${today.reviewed_today} reviewed today.` : "Nothing due."}
                </p>
              )}
            </div>
            <div>
              <h4>Things to do</h4>
              {today.exercises.length ? (
                <ul className="sch-plain-list sch-small">
                  {today.exercises.slice(0, 6).map((e) => (
                    <li key={e.id}>
                      <button className="sch-link-plain sch-today-ex" onClick={() => shell.go("question", e.question_id)}>
                        <span className={`sch-badge sch-kind-${e.kind}`}>{KIND[e.kind].label}</span> <strong>{e.title}</strong>
                        <span className={`sch-muted ${e.planned_for && e.planned_for < today.today ? "sch-danger-text" : ""}`}>
                          {" "}
                          {e.planned_for === today.today ? "· today" : e.planned_for && e.planned_for < today.today ? `· planned ${e.planned_for}` : "· in progress"}
                          {e.minutes ? ` · ${e.minutes} min` : ""}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="sch-small sch-muted">Nothing planned. Exercises you start or plan for a day show up here.</p>
              )}
            </div>
          </div>
        </section>
      )}
      <div className="sch-grid-2">
        <section className="sch-card">
          <NewQuestion shell={shell} />
        </section>
        <div>
          {going.length > 0 && (
            <section className="sch-card">
              <h2>Carry on</h2>
              <ul className="sch-q-list">
                {going.slice(0, 8).map((q) => (
                  <li key={q.id}>
                    <button className="sch-link-plain sch-q-item" onClick={() => shell.go("question", q.id)}>
                      <span className="sch-grow">
                        <strong>{q.title}</strong>
                        <span className="sch-muted sch-small">
                          {q.topic_name} · {timeAgo(q.updated_at)}
                        </span>
                      </span>
                      <StageBadge stage={q.stage} />
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {reports.length > 0 && (
            <section className="sch-card">
              <h2>Your reports</h2>
              <ul className="sch-q-list">
                {reports.slice(0, 5).map((q) => (
                  <li key={q.id}>
                    <button className="sch-link-plain sch-q-item" onClick={() => shell.go("question", q.id)}>
                      <span className="sch-grow">
                        <strong>{q.title}</strong>
                        <span className="sch-muted sch-small">
                          {q.topic_name} · {q.report ? timeAgo(q.report.checked_at) : "not written yet"}
                        </span>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {today?.calibration && (
            <section className="sch-card">
              <h2>How good are your guesses?</h2>
              <p className="sch-small">{calibrationText(today.calibration)}</p>
              <p className="sch-muted sch-small">
                From {today.calibration.n} prediction{today.calibration.n === 1 ? "" : "s"} across {today.answered} answered question{today.answered === 1 ? "" : "s"}. It sharpens as you answer more.
              </p>
            </section>
          )}
          <section className="sch-card sch-principles">
            <h2>How Scholar works</h2>
            <ol>
              {PRINCIPLES.map(([h, p]) => (
                <li key={h}>
                  <strong>{h}.</strong> <span className="sch-muted">{p}</span>
                </li>
              ))}
            </ol>
          </section>
        </div>
      </div>
    </>
  );
}
