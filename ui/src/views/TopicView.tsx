import { useCallback, useEffect, useState } from "react";
import { useApi } from "../api";
import type { Shell } from "../App";
import type { Level, Question, Topic } from "../types";
import { AutoText, ErrorNote, StageBadge, timeAgo } from "../ui";
import { NewQuestion } from "./NewQuestion";
import { PlanCard } from "./PlanCard";

const LEVELS: { v: Level; label: string }[] = [
  { v: "new", label: "New to me" },
  { v: "some", label: "I know the basics" },
  { v: "solid", label: "I know it well" },
];

export function TopicView({ shell, topicId }: { shell: Shell; topicId: number }) {
  const api = useApi();
  const [topic, setTopic] = useState<Topic | null>(null);
  const [questions, setQuestions] = useState<Question[]>([]);
  const [edit, setEdit] = useState<Pick<Topic, "name" | "description" | "prior_knowledge" | "level"> | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api.topic(topicId).then(
      (r) => {
        setTopic(r.topic);
        setQuestions(r.questions);
      },
      (e) => setError(String(e.message)),
    );
  }, [api, topicId]);
  useEffect(load, [load, shell.version]);

  if (error && !topic) return <ErrorNote error={error} />;
  if (!topic) return null;

  async function save() {
    if (!edit) return;
    try {
      await api.updateTopic(topicId, { ...edit, name: edit.name.trim() });
      setEdit(null);
      shell.changed();
    } catch (e) {
      setError(String((e as Error).message));
    }
  }

  async function remove() {
    if (!window.confirm(`Delete “${topic!.name}” and all ${questions.length} of its questions?`)) return;
    await api.deleteTopic(topicId);
    shell.changed();
    shell.go("home");
  }

  // Questions as a tree: follow-ups under the question they came from.
  const ids = new Set(questions.map((q) => q.id));
  const roots = questions.filter((q) => q.parent_id == null || !ids.has(q.parent_id));
  const kids = (id: number) => questions.filter((q) => q.parent_id === id);
  const renderQ = (q: Question) => (
    <li key={q.id}>
      <button className="sch-link-plain sch-q-item" onClick={() => shell.go("question", q.id)}>
        <span className="sch-grow">
          <strong>{q.title}</strong>
          {q.answer && q.stage === "answered" && <span className="sch-small sch-q-answer">{q.answer.length > 180 ? q.answer.slice(0, 180).trimEnd() + "…" : q.answer}</span>}
          <span className="sch-muted sch-small">{timeAgo(q.updated_at)}</span>
        </span>
        <StageBadge stage={q.stage} />
      </button>
      {kids(q.id).length > 0 && <ul className="sch-q-list sch-q-kids">{kids(q.id).map(renderQ)}</ul>}
    </li>
  );

  return (
    <>
      <header className="sch-page-head">
        <div>
          <h1>{topic.name}</h1>
          <p className="sch-muted">
            {LEVELS.find((l) => l.v === topic.level)?.label} · {questions.length} question{questions.length === 1 ? "" : "s"}
          </p>
        </div>
        <div className="sch-row">
          {!edit && (
            <button onClick={() => setEdit({ name: topic.name, description: topic.description, prior_knowledge: topic.prior_knowledge, level: topic.level })}>Edit topic</button>
          )}
          <button className="sch-quiet" onClick={remove}>
            Delete
          </button>
        </div>
      </header>
      <ErrorNote error={error} onClose={() => setError(null)} />
      <div className="sch-grid-2">
        <div>
          <section className="sch-card">
            <h2>Questions</h2>
            {questions.length === 0 ? <p className="sch-muted">None yet. Ask your first one.</p> : <ul className="sch-q-list">{roots.map(renderQ)}</ul>}
          </section>
          <section className="sch-card">
            <h2>Ask a question about {topic.name}</h2>
            <NewQuestion shell={shell} topicId={topic.id} compact />
          </section>
        </div>
        <div>
          <section className="sch-card">
            <h2>What you know about {topic.name}</h2>
            {edit ? (
              <div className="sch-reflect">
                <label>
                  Name
                  <input value={edit.name} maxLength={80} onChange={(e) => setEdit({ ...edit, name: e.target.value })} />
                </label>
                <label>
                  How well you know it
                  <select value={edit.level} onChange={(e) => setEdit({ ...edit, level: e.target.value as Level })}>
                    {LEVELS.map((l) => (
                      <option key={l.v} value={l.v}>
                        {l.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  What it's about (for you)
                  <AutoText minRows={1} value={edit.description} maxLength={2000} onChange={(e) => setEdit({ ...edit, description: e.target.value })} />
                </label>
                <label>
                  What you already know or believe
                  <AutoText minRows={3} value={edit.prior_knowledge} maxLength={10000} onChange={(e) => setEdit({ ...edit, prior_knowledge: e.target.value })} />
                </label>
                <div className="sch-row">
                  <button className="sch-primary" disabled={!edit.name.trim()} onClick={save}>
                    Save
                  </button>
                  <button className="sch-quiet" onClick={() => setEdit(null)}>
                    Cancel
                  </button>
                </div>
              </div>
            ) : (
              <>
                {topic.description && <p>{topic.description}</p>}
                {topic.prior_knowledge ? (
                  <p className="sch-pre-line">{topic.prior_knowledge}</p>
                ) : (
                  <p className="sch-muted">
                    Nothing yet. Jot down what you already know or believe, even hunches: Claude links new material to it, which is what makes it stick.
                  </p>
                )}
              </>
            )}
          </section>
          <PlanCard shell={shell} topic={topic} onError={setError} />
        </div>
      </div>
    </>
  );
}
