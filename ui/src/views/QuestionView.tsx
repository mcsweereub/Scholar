import { useCallback, useEffect, useState } from "react";
import { useApi, type QuestionDetail } from "../api";
import type { Shell } from "../App";
import type { Job, Stage } from "../types";
import { ErrorNote, STAGES, stageIndex, timeAgo } from "../ui";
import { FrameTab } from "./FrameTab";
import { AnswerTab } from "./AnswerTab";
import { DoTab } from "./DoTab";
import { PredictTab } from "./PredictTab";
import { ReportView } from "./ReportView";
import { RecallTab, TeachTab } from "./RememberTabs";
import { SourcesTab } from "./SourcesTab";

export interface QCtx {
  d: QuestionDetail;
  shell: Shell;
  reload: () => void;
  job: Job | null;
  startJob: (p: Promise<{ job: Job }>) => void;
  goTab: (s: Stage) => void;
}

export function QuestionView({ shell, questionId, initialTab }: { shell: Shell; questionId: number; initialTab?: string }) {
  const api = useApi();
  const [d, setD] = useState<QuestionDetail | null>(null);
  const [tab, setTab] = useState<Stage | null>((["frame", "predict", "research", "do", "recall", "teach", "answered"] as const).find((t) => t === initialTab) ?? null);
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api.question(questionId).then(
      (r) => {
        setD(r);
        const running = r.jobs.find((j) => j.state === "queued" || j.state === "running") ?? null;
        setJob((cur) => {
          // The job as it is now, not as it was when it started: a stopped or failed one is no longer running.
          const latest = running ?? (cur && (r.jobs.find((j) => j.id === cur.id) ?? cur));
          return latest && latest.state !== "done" ? latest : null;
        });
      },
      (e) => setError(String(e.message)),
    );
  }, [api, questionId]);
  useEffect(load, [load, shell.version]);

  const reload = useCallback(() => {
    load();
    shell.changed();
  }, [load, shell]);

  if (error && !d) return <ErrorNote error={error} />;
  if (!d) return null;
  const q = d.question;
  const current = stageIndex(q.stage);
  // Default tab: the furthest built stage you've reached.
  const shown: Stage = tab ?? (STAGES[Math.min(current, STAGES.filter((s) => s.ready).length - 1)].key);

  const ctx: QCtx = {
    d,
    shell,
    reload,
    job,
    startJob: (p) =>
      p.then(
        (r) => {
          setJob(r.job);
          shell.changed();
        },
        (e) => setError(String(e.message)),
      ),
    goTab: setTab,
  };

  async function remove() {
    if (!window.confirm("Delete this question and everything in it?")) return;
    await api.deleteQuestion(q.id);
    shell.changed();
    shell.go("topic", q.topic_id);
  }

  return (
    <>
      <div className="sch-crumbs">
        <button className="sch-link" onClick={() => shell.go("topic", q.topic_id)}>
          {q.topic_name}
        </button>
        {d.parent && (
          <>
            <span className="sch-muted">›</span>
            <button className="sch-link" onClick={() => shell.go("question", d.parent!.id)}>
              {d.parent.title}
            </button>
          </>
        )}
        {q.from_report && (
          <button className="sch-link sch-push" onClick={() => shell.go("question", q.from_report!)}>
            Your report on this
          </button>
        )}
      </div>
      <header className="sch-page-head">
        <div className="sch-grow">
          <h1 className="sch-q-title">{q.title}</h1>
          {q.title !== q.text && q.mode === "study" && <p className="sch-muted sch-small">You first asked: “{q.text}”</p>}
        </div>
        <div className="sch-row">
          <span className="sch-muted sch-small">Started {timeAgo(q.created_at)}</span>
          <button className="sch-quiet sch-small" onClick={remove}>
            Delete
          </button>
        </div>
      </header>
      <ErrorNote error={error} onClose={() => setError(null)} />
      {q.mode === "research" ? <ReportView ctx={ctx} /> : (
      <>
      <nav className="sch-stepper" aria-label="Stages">
        {STAGES.map((s, i) => (
          <button
            key={s.key}
            className={`${shown === s.key ? "on" : ""} ${i < current ? "done" : ""}`}
            disabled={!s.ready}
            title={s.ready ? s.hint : `${s.hint} (coming soon)`}
            onClick={() => setTab(s.key)}
          >
            <span className="sch-step-n">{i < current ? "✓" : i + 1}</span>
            {s.label}
            {!s.ready && <span className="sch-soon">soon</span>}
          </button>
        ))}
      </nav>
      {shown === "frame" && <FrameTab ctx={ctx} />}
      {shown === "predict" && <PredictTab ctx={ctx} />}
      {shown === "research" && <SourcesTab ctx={ctx} />}
      {shown === "do" && <DoTab ctx={ctx} />}
      {shown === "recall" && <RecallTab ctx={ctx} />}
      {shown === "teach" && <TeachTab ctx={ctx} />}
      {shown === "answered" && <AnswerTab ctx={ctx} />}
      </>
      )}
    </>
  );
}
