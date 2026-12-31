import { useEffect, useRef, useState, type ReactNode } from "react";
import { useApi } from "./api";
import type { Job, Question, Stage } from "./types";

export function PageHead({ title, sub, children }: { title: ReactNode; sub?: ReactNode; children?: ReactNode }) {
  return (
    <header className="sch-page-head">
      <div>
        <h1>{title}</h1>
        {sub && <p className="sch-muted">{sub}</p>}
      </div>
      {children && <div className="sch-row">{children}</div>}
    </header>
  );
}

export function ErrorNote({ error, onClose }: { error?: string | null; onClose?: () => void }) {
  if (!error) return null;
  return (
    <div className="sch-banner sch-banner-error" role="alert">
      <span>{error}</span>
      {onClose && (
        <button className="sch-link sch-push" onClick={onClose}>
          Dismiss
        </button>
      )}
    </div>
  );
}

export function timeAgo(iso: string | null | undefined): string {
  if (!iso) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  const d = Math.round(s / 86400);
  return d < 14 ? `${d} day${d === 1 ? "" : "s"} ago` : new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export function Spinner() {
  return <span className="sch-spinner" aria-hidden="true" />;
}

/** The study stages in order. `ready` = built so far (the rest show as coming). */
export const STAGES: { key: Stage; label: string; hint: string; ready: boolean }[] = [
  { key: "frame", label: "Frame", hint: "Sharpen the question and connect it to what you know", ready: true },
  { key: "predict", label: "Predict", hint: "Guess before you read", ready: true },
  { key: "research", label: "Sources", hint: "Credible sources and what the evidence says", ready: true },
  { key: "do", label: "Do", hint: "Practical exercises: use what you found", ready: true },
  { key: "recall", label: "Recall", hint: "Rebuild it from memory", ready: true },
  { key: "teach", label: "Teach", hint: "Explain it to someone new", ready: true },
  { key: "answered", label: "Answer", hint: "Your answer vs your prediction", ready: true },
];

export const stageIndex = (s: Stage) => STAGES.findIndex((x) => x.key === s);

export function StageBadge({ stage }: { stage: Stage }) {
  const s = STAGES[stageIndex(stage)];
  return <span className={`sch-badge sch-stage-${stage}`}>{s?.label ?? stage}</span>;
}

/** A question's place in a list: its study stage, or that it's a report. */
export function QuestionBadge({ q }: { q: Pick<Question, "mode" | "stage"> }) {
  return q.mode === "research" ? <span className="sch-badge sch-badge-report">Report</span> : <StageBadge stage={q.stage} />;
}

/** Follows one job until it ends: its latest message (or every step so far) and its error. */
export function JobPanel({ job, onEnd, stoppable, steps }: { job: Job; onEnd?: (j: Job) => void; stoppable?: boolean; steps?: boolean }) {
  const api = useApi();
  const [stopping, setStopping] = useState(false);
  const [j, setJ] = useState<Job>(job);
  const ended = useRef(false);
  useEffect(() => {
    setJ(job);
    ended.current = false;
  }, [job]);
  useEffect(() => setStopping(false), [job.id]);
  useEffect(() => {
    if (j.state !== "queued" && j.state !== "running") return;
    const t = window.setInterval(() => {
      api.job(j.id).then(
        (r) => {
          setJ(r.job);
          if (r.job.state !== "queued" && r.job.state !== "running" && !ended.current) {
            ended.current = true;
            onEnd?.(r.job);
          }
        },
        () => undefined,
      );
    }, 1200);
    return () => window.clearInterval(t);
  }, [api, j.id, j.state, onEnd]);
  const running = j.state === "queued" || j.state === "running";
  if (!running && j.state === "done") return null;
  return (
    <div className={`sch-job ${running ? "" : "sch-job-" + j.state}`} role="status" aria-live="polite">
      <div className="sch-row sch-job-head">
        {running && <Spinner />}
        <strong>{j.label}</strong>
        <span className="sch-muted">{j.state === "queued" ? "waiting…" : running ? (stopping ? "stopping…" : "working…") : j.state === "cancelled" ? "stopped" : j.state}</span>
        {running && stoppable && (
          <button
            className="sch-small sch-push"
            disabled={stopping}
            onClick={() => {
              setStopping(true);
              api.cancelJob(j.id).catch(() => setStopping(false));
            }}
          >
            Stop
          </button>
        )}
      </div>
      {steps && running && (
        <ol className="sch-plain-list sch-steps">
          {j.messages.map((m, i) => (
            <li key={i} className={i < j.messages.length - 1 ? "sch-muted" : ""}>
              {i < j.messages.length - 1 ? "✓ " : ""}
              {m}
            </li>
          ))}
        </ol>
      )}
      {!steps && j.messages.length > 0 && running && <div className="sch-job-msg">{j.messages[j.messages.length - 1]}</div>}
      {j.error && j.state !== "cancelled" && <div className="sch-error-text">{j.error}</div>}
      {running && <div className="sch-muted sch-small">{steps ? "Usually several minutes: papers are fetched slowly, as their sites ask." : "Claude usually takes 20 seconds to a minute."} You can keep working meanwhile.</div>}
    </div>
  );
}

/** A text area that grows with its content. */
export function AutoText(props: React.TextareaHTMLAttributes<HTMLTextAreaElement> & { minRows?: number }) {
  const { minRows = 2, ...rest } = props;
  const ref = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight + 2, 900)}px`;
  }, [props.value]);
  return <textarea ref={ref} rows={minRows} {...rest} />;
}

/** A list of short lines the user can tick, edit and add to. */
export function PickList({ items, picked, onChange, placeholder }: { items: string[]; picked: boolean[]; onChange: (items: string[], picked: boolean[]) => void; placeholder: string }) {
  const [draft, setDraft] = useState("");
  const add = () => {
    const t = draft.trim();
    if (!t || items.includes(t)) return;
    onChange([...items, t], [...picked, true]);
    setDraft("");
  };
  return (
    <div className="sch-picklist">
      {items.map((it, i) => (
        <label key={i} className={`sch-check sch-pick ${picked[i] ? "" : "off"}`}>
          <input type="checkbox" checked={picked[i]} onChange={(e) => onChange(items, picked.map((p, k) => (k === i ? e.target.checked : p)))} />
          <span>{it}</span>
        </label>
      ))}
      <div className="sch-row sch-add">
        <input className="sch-grow" value={draft} placeholder={placeholder} onChange={(e) => setDraft(e.target.value)} onKeyDown={(e) => e.key === "Enter" && add()} maxLength={500} />
        <button className="sch-small" disabled={!draft.trim()} onClick={add}>
          Add
        </button>
      </div>
    </div>
  );
}
