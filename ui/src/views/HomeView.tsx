import { useEffect, useState } from "react";
import { useApi } from "../api";
import type { Shell } from "../App";
import type { Question } from "../types";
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
  useEffect(() => {
    api.questions().then((r) => setQuestions(r.questions), () => undefined);
  }, [api, shell.version]);

  const going = questions.filter((q) => q.stage !== "answered");

  return (
    <>
      <PageHead title="What do you want to understand?" sub="Pick something you're genuinely curious about. Scholar helps you study it properly: credible sources, things to do, and practice remembering it." />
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
