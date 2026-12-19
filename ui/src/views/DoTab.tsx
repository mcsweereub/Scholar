import { useMemo, useState } from "react";
import { useApi } from "../api";
import { Cites, CitedText, SourcePanel } from "../sources";
import type { Exercise, ExerciseKind, ExerciseStatus, Feedback, Source } from "../types";
import { AutoText, ErrorNote, JobPanel, timeAgo } from "../ui";
import type { QCtx } from "./QuestionView";

export const KIND: Record<ExerciseKind, { label: string; hint: string }> = {
  experiment: { label: "Experiment", hint: "Test it on yourself or the world" },
  build: { label: "Build", hint: "Make something small that uses the idea" },
  observe: { label: "Observe", hint: "Notice it in daily life" },
  apply: { label: "Apply", hint: "Use it in a real decision or task" },
  explain: { label: "Explain", hint: "An explainer, a diagram, or teaching a friend" },
  claim_check: { label: "Claim check", hint: "Judge a real claim against the evidence" },
  problem: { label: "Problem", hint: "Worked problems with answers" },
};
const KINDS = Object.keys(KIND) as ExerciseKind[];

const VERDICT: Record<Feedback["verdict"], string> = {
  met: "Check met",
  partly: "Partly met",
  not_met: "Not met yet",
  unclear: "Hard to tell",
};

const GROUPS: { status: ExerciseStatus; title: string }[] = [
  { status: "doing", title: "Doing" },
  { status: "suggested", title: "Suggested" },
  { status: "done", title: "Done" },
  { status: "skipped", title: "Skipped" },
];

const lines = (s: string) => s.split("\n").map((x) => x.trim()).filter(Boolean);

export function DoTab({ ctx }: { ctx: QCtx }) {
  const api = useApi();
  const q = ctx.d.question;
  const exercises = ctx.d.exercises;
  const byLabel = useMemo(() => new Map(ctx.d.sources.filter((s) => s.label).map((s) => [s.label!, s])), [ctx.d.sources]);
  const [open, setOpen] = useState<Source | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [wishes, setWishes] = useState("");
  const [kinds, setKinds] = useState<ExerciseKind[]>([]);
  const [adding, setAdding] = useState(false);
  const thisYear = Number((ctx.shell.status?.today ?? "2026").slice(0, 4));
  const job = ctx.job && (ctx.job.kind === "exercises" || ctx.job.kind === "feedback") ? ctx.job : null;
  const designing = !!job && job.kind === "exercises" && (job.state === "queued" || job.state === "running");
  const reading = !!job && job.kind === "feedback" && (job.state === "queued" || job.state === "running");

  if (!q.synthesis) {
    return (
      <section className="sch-card sch-empty">
        <h2>Find sources first</h2>
        <p>Exercises are built from what the evidence says, so each one puts a real finding to work.</p>
        <button className="sch-primary" onClick={() => ctx.goTab("research")}>
          Go to Sources
        </button>
      </section>
    );
  }

  const generate = (replace: boolean) => {
    setError(null);
    ctx.startJob(api.generateExercises(q.id, { wishes: wishes.trim(), kinds, replace }));
  };
  const act = (p: Promise<unknown>) =>
    p.then(
      () => ctx.reload(),
      (e) => setError(String(e.message)),
    );

  const wishesForm = (
    <>
      <label>
        <span>
          Anything to work around? <span className="sch-muted">(optional)</span>
        </span>
        <input value={wishes} maxLength={1000} placeholder="e.g. 15 minutes a day, no garden, I'd like something with code" onChange={(e) => setWishes(e.target.value)} />
      </label>
      <div className="sch-chips" role="group" aria-label="Kinds of exercise">
        {KINDS.map((k) => (
          <button
            key={k}
            className={`sch-chip ${kinds.includes(k) ? "on" : ""}`}
            aria-pressed={kinds.includes(k)}
            title={KIND[k].hint}
            onClick={() => setKinds(kinds.includes(k) ? kinds.filter((x) => x !== k) : [...kinds, k])}
          >
            {KIND[k].label}
          </button>
        ))}
      </div>
      <p className="sch-muted sch-small">Pick kinds you'd like, or none for a mix.</p>
    </>
  );

  const header = job && <JobPanel job={job} onEnd={ctx.reload} />;
  const adder = adding && (
    <ExerciseEditor
      title="Your own exercise"
      onCancel={() => setAdding(false)}
      onSave={(e) =>
        api.addExercise(q.id, e).then(
          () => {
            setAdding(false);
            ctx.reload();
          },
          (err) => setError(String(err.message)),
        )
      }
    />
  );

  if (exercises.length === 0) {
    return (
      <>
        {header}
        <ErrorNote error={error} onClose={() => setError(null)} />
        <section className="sch-card sch-empty">
          <h2>Put it to work</h2>
          <p>Reading feels like learning; using it is what makes it stick. Claude designs a few practical exercises from the findings, each with steps, what you'll need, and a <strong>check</strong>: how you'll know what it showed.</p>
          <ul className="sch-tight sch-small">
            {KINDS.map((k) => (
              <li key={k}>
                <strong>{KIND[k].label}</strong>: {KIND[k].hint.toLowerCase()}
              </li>
            ))}
          </ul>
          {wishesForm}
          <div className="sch-row sch-mt">
            <button className="sch-primary" disabled={designing} onClick={() => generate(true)}>
              {designing ? "Designing…" : "Design exercises"}
            </button>
            <button className="sch-quiet" onClick={() => setAdding(true)}>
              Write my own
            </button>
          </div>
        </section>
        {adder}
      </>
    );
  }

  const done = exercises.filter((e) => e.status === "done").length;
  // Open what you're doing; if nothing yet, the first suggestion, so there's always something to start on.
  const firstOpen = exercises.some((e) => e.status === "doing") ? null : (exercises.find((e) => e.status === "suggested")?.id ?? null);
  const today = ctx.shell.status?.today ?? "";

  return (
    <>
      {header}
      <ErrorNote error={error} onClose={() => setError(null)} />
      <div className="sch-grid-2">
        <div>
          {GROUPS.map(({ status, title }) => {
            const items = exercises.filter((e) => e.status === status);
            if (!items.length) return null;
            return (
              <section key={status} className="sch-ex-group">
                <h2 className="sch-ex-group-title">
                  {title} <span className="sch-muted">{items.length}</span>
                </h2>
                {items.map((e) => (
                  <ExerciseCard key={e.id} e={e} startOpen={e.status === "doing" || (e.id === firstOpen)} today={today} sources={byLabel} onOpen={setOpen} reading={reading} act={act} reload={ctx.reload} startJob={ctx.startJob} setError={setError} askMinutes={!!ctx.shell.status?.settings?.momentum_auto && !!ctx.shell.status?.settings?.momentum_dir} />
                ))}
              </section>
            );
          })}
        </div>
        <div>
          <section className="sch-card">
            <h2>Progress</h2>
            <div className="sch-progress" aria-label={`${done} of ${exercises.length} done`}>
              <div style={{ width: `${(100 * done) / Math.max(1, exercises.length)}%` }} />
            </div>
            <p className="sch-small sch-mt">
              {done} of {exercises.length} done.{" "}
              {done === 0 ? "Start with the easiest: doing one beats planning five." : "Each one you log gets feedback against its check."}
            </p>
            {exercises.some((e) => e.feedback?.takeaway) && (
              <>
                <h4>What you've found</h4>
                <ul className="sch-tight sch-small">
                  {exercises.filter((e) => e.feedback?.takeaway).map((e) => (
                    <li key={e.id}>{e.feedback!.takeaway}</li>
                  ))}
                </ul>
              </>
            )}
          </section>
          <section className="sch-card">
            <h2>More exercises</h2>
            {wishesForm}
            <div className="sch-row sch-mt">
              <button disabled={designing} onClick={() => generate(false)}>
                {designing ? "Designing…" : "Suggest more"}
              </button>
              {exercises.some((e) => e.status === "suggested" && e.origin === "claude") && (
                <button className="sch-quiet" disabled={designing} onClick={() => generate(true)} title="Replaces suggestions you haven't started. Anything you've started, done or written stays.">
                  Replace suggestions
                </button>
              )}
              <button className="sch-quiet" onClick={() => setAdding(true)}>
                Write my own
              </button>
            </div>
          </section>
          {adder}
        </div>
      </div>
      {open && <SourcePanel s={open} thisYear={thisYear} onClose={() => setOpen(null)} />}
    </>
  );
}

interface CardProps {
  e: Exercise;
  startOpen: boolean;
  today: string;
  sources: Map<string, Source>;
  onOpen: (s: Source) => void;
  reading: boolean;
  act: (p: Promise<unknown>) => void;
  reload: () => void;
  startJob: QCtx["startJob"];
  setError: (e: string | null) => void;
  /** Momentum auto-logging is on: ask how long it took. */
  askMinutes: boolean;
}

function ExerciseCard({ e, startOpen, today, sources, onOpen, reading, act, reload, startJob, setError, askMinutes }: CardProps) {
  const api = useApi();
  const [expanded, setExpanded] = useState(startOpen);
  const [editing, setEditing] = useState(false);
  const [logging, setLogging] = useState(false);
  const [did, setDid] = useState(e.did);
  const [result, setResult] = useState(e.result);
  const [minutes, setMinutes] = useState<string>(e.minutes ? String(e.minutes) : "");
  const [showSolution, setShowSolution] = useState(false);
  const set = (patch: Parameters<typeof api.updateExercise>[1]) => act(api.updateExercise(e.id, patch));

  if (editing) {
    return (
      <ExerciseEditor
        title="Edit exercise"
        initial={e}
        onCancel={() => setEditing(false)}
        onSave={(v) => {
          const { kind: _kind, ...patch } = v;
          return api.updateExercise(e.id, { ...patch, planned_for: v.planned_for ?? "" }).then(
            () => {
              setEditing(false);
              reload();
            },
            (err) => setError(String(err.message)),
          );
        }}
      />
    );
  }

  const log = () => {
    setError(null);
    const m = Number(minutes);
    api.logExercise(e.id, { did, result, ...(askMinutes && m >= 1 && m <= 600 ? { minutes: Math.round(m) } : {}) }).then(
      (r) => {
        setLogging(false);
        if (r.momentum_error) setError(`Logged here, but not in Momentum: ${r.momentum_error}`);
        if (r.job) startJob(Promise.resolve({ job: r.job }));
        reload();
      },
      (err) => setError(String(err.message)),
    );
  };

  const planned = e.planned_for && e.status !== "done" && e.status !== "skipped";
  const hideSolution = e.solution && e.status !== "done" && !showSolution;

  return (
    <article className={`sch-card sch-ex sch-ex-${e.status}`}>
      <div className="sch-row sch-ex-head">
        <span className={`sch-badge sch-kind-${e.kind}`} title={KIND[e.kind].hint}>
          {KIND[e.kind].label}
        </span>
        <button className="sch-link-plain sch-ex-title" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
          {e.title}
        </button>
        <span className="sch-muted sch-small sch-push sch-nowrap">
          {e.minutes ? `${e.minutes} min` : ""}
          {e.difficulty !== "easy" ? ` · ${e.difficulty}` : ""}
          {e.origin === "you" ? " · yours" : ""}
        </span>
      </div>
      {planned && (
        <div className={`sch-small ${e.planned_for! < today ? "sch-danger-text" : "sch-muted"}`}>
          {e.planned_for === today ? "Planned for today" : e.planned_for! < today ? `Planned for ${e.planned_for} (missed)` : `Planned for ${e.planned_for}`}
        </div>
      )}
      {expanded && (
        <div className="sch-ex-body">
          {e.why && (
            <p className="sch-small">
              <CitedText text={e.why} sources={sources} onOpen={onOpen} />
            </p>
          )}
          {e.materials.length > 0 && (
            <p className="sch-small">
              <strong>You'll need:</strong> {e.materials.join(", ")}
            </p>
          )}
          <ol className="sch-tight sch-ex-steps">
            {e.steps.map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ol>
          {e.check_text && (
            <div className="sch-ex-check">
              <strong>How you'll know</strong>
              <p>
                <CitedText text={e.check_text} sources={sources} onOpen={onOpen} />
              </p>
            </div>
          )}
          {e.solution &&
            (hideSolution ? (
              <button className="sch-link sch-small" onClick={() => setShowSolution(true)}>
                Show the worked answer (try it first)
              </button>
            ) : (
              <div className="sch-ex-check sch-ex-solution">
                <strong>Worked answer</strong>
                <p>
                  <CitedText text={e.solution} sources={sources} onOpen={onOpen} />
                </p>
              </div>
            ))}
          {e.sources.length > 0 && (
            <p className="sch-small sch-muted">
              Based on <Cites ids={e.sources} sources={sources} onOpen={onOpen} />
            </p>
          )}

          {(e.did || e.result) && !logging && (
            <div className="sch-ex-log">
              {e.did && (
                <p className="sch-small">
                  <strong>What you did:</strong> {e.did}
                </p>
              )}
              {e.result && (
                <p className="sch-small">
                  <strong>What happened:</strong> {e.result}
                </p>
              )}
              {e.logged_at && <p className="sch-muted sch-small">Logged {timeAgo(e.logged_at)}</p>}
            </div>
          )}
          {e.feedback && !logging && <FeedbackView f={e.feedback} sources={sources} onOpen={onOpen} />}
          {e.status === "done" && !e.feedback && !logging && (
            <div className="sch-row sch-small">
              {reading ? (
                <span className="sch-muted">Claude is reading your log…</span>
              ) : (
                <button className="sch-small" onClick={() => startJob(api.exerciseFeedback(e.id))}>
                  Get feedback
                </button>
              )}
            </div>
          )}

          {logging && (
            <div className="sch-ex-logform">
              <label>
                What did you do?
                <AutoText value={did} maxLength={6000} placeholder="e.g. Napped 20 minutes at 1pm on Monday and Wednesday, skipped Tuesday and Thursday." onChange={(x) => setDid(x.target.value)} />
              </label>
              <label>
                What happened?
                <AutoText value={result} maxLength={6000} placeholder="Numbers, what you noticed, anything that surprised you." onChange={(x) => setResult(x.target.value)} />
              </label>
              {askMinutes && (
                <label>
                  Minutes it took (logged to Momentum)
                  <input type="number" min={1} max={600} value={minutes} style={{ width: 100 }} onChange={(x) => setMinutes(x.target.value)} />
                </label>
              )}
              <div className="sch-row">
                <button className="sch-primary" disabled={!did.trim() && !result.trim()} onClick={log}>
                  Save and get feedback
                </button>
                <button className="sch-quiet" onClick={() => setLogging(false)}>
                  Cancel
                </button>
              </div>
            </div>
          )}

          {!logging && (
            <div className="sch-row sch-ex-actions">
              {e.status === "suggested" && (
                <button className="sch-primary sch-small" onClick={() => set({ status: "doing" })}>
                  I'll do this
                </button>
              )}
              {e.status !== "skipped" && (
                <button className={`sch-small ${e.status === "doing" ? "sch-primary" : ""}`} onClick={() => setLogging(true)}>
                  {e.status === "done" ? "Log again" : "Log what I did"}
                </button>
              )}
              {(e.status === "suggested" || e.status === "doing") && (
                <label className="sch-inline-date sch-small" title="Plan a day to do it">
                  <input type="date" value={e.planned_for ?? ""} min={today || undefined} onChange={(x) => set({ planned_for: x.target.value })} />
                </label>
              )}
              <span className="sch-push" />
              {e.status === "skipped" ? (
                <button className="sch-quiet sch-small" onClick={() => set({ status: "suggested" })}>
                  Restore
                </button>
              ) : (
                e.status !== "done" && (
                  <button className="sch-quiet sch-small" onClick={() => set({ status: "skipped" })}>
                    Skip
                  </button>
                )
              )}
              <button className="sch-quiet sch-small" onClick={() => setEditing(true)}>
                Edit
              </button>
              <button
                className="sch-quiet sch-small"
                onClick={() => {
                  if (window.confirm("Remove this exercise?")) act(api.deleteExercise(e.id));
                }}
              >
                Remove
              </button>
            </div>
          )}
        </div>
      )}
    </article>
  );
}

function FeedbackView({ f, sources, onOpen }: { f: Feedback; sources: Map<string, Source>; onOpen: (s: Source) => void }) {
  return (
    <div className="sch-feedback">
      <div className="sch-row">
        <strong>Feedback</strong>
        <span className={`sch-badge sch-verdict-${f.verdict}`}>{VERDICT[f.verdict]}</span>
      </div>
      <p className="sch-small">
        <CitedText text={f.summary} sources={sources} onOpen={onOpen} />
      </p>
      {f.went_well.length > 0 && (
        <ul className="sch-tight sch-small">
          {f.went_well.map((w, i) => (
            <li key={i}>{w}</li>
          ))}
        </ul>
      )}
      {f.against_evidence && (
        <p className="sch-small">
          <strong>Against the evidence: </strong>
          <CitedText text={f.against_evidence} sources={sources} onOpen={onOpen} />
        </p>
      )}
      {f.next_step && (
        <p className="sch-small">
          <strong>Next: </strong>
          <CitedText text={f.next_step} sources={sources} onOpen={onOpen} />
        </p>
      )}
      {f.takeaway && <p className="sch-takeaway">“{f.takeaway}”</p>}
    </div>
  );
}

interface EditorValue {
  kind: ExerciseKind;
  title: string;
  why: string;
  steps: string[];
  materials: string[];
  minutes: number | null;
  check_text: string;
  planned_for: string | null;
}

function ExerciseEditor({ title, initial, onSave, onCancel }: { title: string; initial?: Exercise; onSave: (v: EditorValue) => Promise<unknown>; onCancel: () => void }) {
  const [kind, setKind] = useState<ExerciseKind>(initial?.kind ?? "experiment");
  const [name, setName] = useState(initial?.title ?? "");
  const [why, setWhy] = useState(initial?.why ?? "");
  const [steps, setSteps] = useState((initial?.steps ?? []).join("\n"));
  const [materials, setMaterials] = useState((initial?.materials ?? []).join("\n"));
  const [minutes, setMinutes] = useState(initial?.minutes ? String(initial.minutes) : "");
  const [check, setCheck] = useState(initial?.check_text ?? "");
  const [planned, setPlanned] = useState(initial?.planned_for ?? "");
  const [saving, setSaving] = useState(false);
  const mins = minutes.trim() ? Math.max(1, Math.min(600, Math.round(Number(minutes)) || 0)) : null;
  const ok = name.trim().length >= 3 && lines(steps).length > 0;

  const save = () => {
    setSaving(true);
    onSave({ kind, title: name.trim(), why: why.trim(), steps: lines(steps), materials: lines(materials), minutes: mins, check_text: check.trim(), planned_for: planned || null }).finally(() => setSaving(false));
  };

  return (
    <section className="sch-card sch-ex-editor">
      <h2>{title}</h2>
      {!initial && (
        <label>
          Kind
          <select value={kind} onChange={(e) => setKind(e.target.value as ExerciseKind)}>
            {KINDS.map((k) => (
              <option key={k} value={k}>
                {KIND[k].label}: {KIND[k].hint.toLowerCase()}
              </option>
            ))}
          </select>
        </label>
      )}
      <label>
        Title
        <input value={name} maxLength={200} placeholder="e.g. Track my afternoon focus for a week" onChange={(e) => setName(e.target.value)} />
      </label>
      {initial && (
        <label>
          Why
          <AutoText value={why} maxLength={2000} onChange={(e) => setWhy(e.target.value)} />
        </label>
      )}
      <label>
        <span>
          Steps <span className="sch-muted">(one per line)</span>
        </span>
        <AutoText value={steps} minRows={3} onChange={(e) => setSteps(e.target.value)} />
      </label>
      <label>
        <span>
          You'll need <span className="sch-muted">(one per line, optional)</span>
        </span>
        <AutoText value={materials} onChange={(e) => setMaterials(e.target.value)} />
      </label>
      <label>
        <span>
          How you'll know <span className="sch-muted">(what result would tell you something)</span>
        </span>
        <AutoText value={check} maxLength={2000} onChange={(e) => setCheck(e.target.value)} />
      </label>
      <div className="sch-row">
        <label>
          Minutes
          <input type="number" min={1} max={600} value={minutes} onChange={(e) => setMinutes(e.target.value)} style={{ width: 90 }} />
        </label>
        <label>
          Planned for
          <input type="date" value={planned} onChange={(e) => setPlanned(e.target.value)} />
        </label>
      </div>
      <div className="sch-row sch-mt">
        <button className="sch-primary" disabled={!ok || saving} onClick={save}>
          Save
        </button>
        <button className="sch-quiet" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </section>
  );
}
