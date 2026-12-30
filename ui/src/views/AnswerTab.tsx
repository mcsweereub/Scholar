import { useMemo, useState } from "react";
import { useApi } from "../api";
import { CitedText, SourcePanel } from "../sources";
import type { AnswerReview, Calibration, FollowUp, PredictionCheck, Source } from "../types";
import { AutoText, ErrorNote, JobPanel, StageBadge, timeAgo } from "../ui";
import type { QCtx } from "./QuestionView";

const VERDICT: Record<PredictionCheck["verdict"], string> = { right: "You were right", partly: "Partly right", wrong: "The evidence says otherwise", unclear: "The evidence can't tell" };
const ANSWER_VERDICT: Record<AnswerReview["answer_verdict"], string> = { solid: "Solid", mostly: "Mostly there", overstated: "Too sure", off: "Off track" };
const ANGLE: Record<FollowUp["angle"], string> = { deeper: "Deeper", sideways: "Sideways", practical: "Practical", gap: "A gap", contrary: "The other side" };

/** One line on how well confidence matched outcomes. */
export function calibrationText(c: Calibration): string {
  const diff = c.mean_confidence - c.hit_rate;
  const how = Math.abs(diff) <= 10 ? "well calibrated" : diff > 0 ? "a little overconfident" : "underconfident: you knew more than you thought";
  return `You were ${c.mean_confidence}% sure on average and right ${c.hit_rate}% of the time: ${how}.`;
}

export function AnswerTab({ ctx }: { ctx: QCtx }) {
  const api = useApi();
  const q = ctx.d.question;
  const byLabel = useMemo(() => new Map(ctx.d.sources.filter((s) => s.label).map((s) => [s.label!, s])), [ctx.d.sources]);
  const [open, setOpen] = useState<Source | null>(null);
  const [answer, setAnswer] = useState(q.answer);
  const [editing, setEditing] = useState(!q.answer_review);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const thisYear = Number((ctx.shell.status?.today ?? "2026").slice(0, 4));
  const job = ctx.job && ctx.job.kind === "answer" ? ctx.job : null;
  const running = !!job && (job.state === "queued" || job.state === "running");
  const rv = q.answer_review;

  if (!q.synthesis) {
    return (
      <section className="sch-card sch-empty">
        <h2>Find sources first</h2>
        <p>Your answer is compared with what the evidence says, and with the predictions you locked in at the start.</p>
        <button className="sch-primary" onClick={() => ctx.goTab("research")}>
          Go to Sources
        </button>
      </section>
    );
  }

  const save = (review: boolean) => {
    setError(null);
    api.saveAnswer(q.id, answer, review).then(
      (r) => {
        if (r.job) {
          setEditing(false);
          ctx.startJob(Promise.resolve({ job: r.job }));
        } else setSaved(true);
        ctx.reload();
      },
      (e) => setError(String(e.message)),
    );
  };
  const guesses = q.predictions.filter((p) => p.guess.trim());

  return (
    <>
      {job && <JobPanel job={job} onEnd={ctx.reload} />}
      <ErrorNote error={error} onClose={() => setError(null)} />
      <div className="sch-grid-2">
        <div>
          {editing || !rv ? (
            <section className="sch-card">
              <h2>Your answer</h2>
              <p>
                Answer your question in your own words, as if a friend asked you tomorrow. Say how sure the evidence lets you be. Then see how it compares with what you predicted
                {q.predicted_at ? ` on ${new Date(q.predicted_at).toLocaleDateString("en-GB", { day: "numeric", month: "short" })}` : ""}.
              </p>
              <AutoText
                minRows={8}
                value={answer}
                maxLength={20000}
                placeholder="My answer is…"
                onChange={(e) => {
                  setAnswer(e.target.value);
                  setSaved(false);
                }}
              />
              <div className="sch-row sch-mt">
                <button className="sch-primary" disabled={answer.trim().length < 20 || running} onClick={() => save(true)}>
                  {running ? "Comparing…" : "Compare with my predictions"}
                </button>
                <button className="sch-quiet" disabled={running || answer.trim() === q.answer} onClick={() => save(false)}>
                  Save draft
                </button>
                {saved && <span className="sch-muted sch-small">Saved</span>}
                {rv && (
                  <button className="sch-quiet sch-push" onClick={() => setEditing(false)}>
                    Cancel
                  </button>
                )}
              </div>
            </section>
          ) : (
            <Reveal rv={rv} seen={!!q.answer_seen_at} answer={q.answer} sources={byLabel} onOpen={setOpen} onEdit={() => setEditing(true)} running={running} />
          )}
          {!rv && (
            <section className="sch-card">
              <h2>What you predicted</h2>
              {guesses.length === 0 && !q.overall_guess ? (
                <p className="sch-muted sch-small">You searched without predicting, so there's nothing to compare. Next time, a rough guess first makes the answer stick.</p>
              ) : (
                <>
                  <p className="sch-muted sch-small">Locked {timeAgo(q.predicted_at)}, {q.answer_seen_at ? "after you'd read the report, so they don't count towards your calibration" : "before you read anything"}. They can't change now.</p>
                  <ul className="sch-plain-list">
                    {guesses.map((p, i) => (
                      <li key={i} className="sch-small">
                        <strong>{p.prompt}</strong>
                        <br />
                        {p.guess} {p.confidence ? <span className="sch-muted">({p.confidence}% sure)</span> : null}
                      </li>
                    ))}
                    {q.overall_guess && (
                      <li className="sch-small">
                        <strong>Overall</strong>
                        <br />
                        {q.overall_guess} {q.overall_confidence ? <span className="sch-muted">({q.overall_confidence}% sure)</span> : null}
                      </li>
                    )}
                  </ul>
                </>
              )}
            </section>
          )}
        </div>
        <div>
          {rv && <FollowUps ctx={ctx} rv={rv} sources={byLabel} onOpen={setOpen} />}
          <Tree ctx={ctx} />
        </div>
      </div>
      {open && <SourcePanel s={open} thisYear={thisYear} onClose={() => setOpen(null)} />}
    </>
  );
}

function Reveal({ rv, seen, answer, sources, onOpen, onEdit, running }: { rv: AnswerReview; seen: boolean; answer: string; sources: Map<string, Source>; onOpen: (s: Source) => void; onEdit: () => void; running: boolean }) {
  return (
    <>
      {rv.biggest_shift && (
        <section className="sch-card sch-shift">
          <h4>The big surprise</h4>
          <p>
            <CitedText text={rv.biggest_shift} sources={sources} onOpen={onOpen} />
          </p>
        </section>
      )}
      {rv.predictions.length > 0 && (
        <section className="sch-card">
          <h2>Your predictions vs the evidence</h2>
          {seen && <p className="sch-muted sch-small">You'd read the report before you wrote these, so they don't count towards your calibration.</p>}
          {rv.calibration && <p className="sch-calibration">{calibrationText(rv.calibration)}</p>}
          <ul className="sch-reveal">
            {rv.predictions.map((p) => (
              <li key={p.id}>
                <div className="sch-row sch-label-row">
                  <strong>{p.id === "overall" ? "Your overall guess" : p.prompt}</strong>
                  <span className={`sch-badge sch-pv-${p.verdict}`}>{VERDICT[p.verdict]}</span>
                </div>
                <p className="sch-small">
                  <span className="sch-muted">You guessed:</span> {p.guess} {p.confidence ? <span className="sch-muted">({p.confidence}% sure)</span> : null}
                </p>
                <p className="sch-small">
                  <span className="sch-muted">The evidence:</span> <CitedText text={p.evidence} sources={sources} onOpen={onOpen} />
                </p>
                {p.note && (
                  <p className="sch-small sch-muted">
                    <CitedText text={p.note} sources={sources} onOpen={onOpen} />
                  </p>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
      <section className="sch-card">
        <div className="sch-row sch-label-row">
          <h2>Your answer</h2>
          <span className={`sch-badge sch-av-${rv.answer_verdict}`}>{ANSWER_VERDICT[rv.answer_verdict]}</span>
        </div>
        <blockquote className="sch-answer">{answer}</blockquote>
        <p className="sch-small">
          <CitedText text={rv.answer_feedback} sources={sources} onOpen={onOpen} />
        </p>
        {rv.missing.length > 0 && (
          <>
            <h4>Worth adding</h4>
            <ul className="sch-tight sch-small">
              {rv.missing.map((m, i) => (
                <li key={i}>
                  <CitedText text={m} sources={sources} onOpen={onOpen} />
                </li>
              ))}
            </ul>
          </>
        )}
        <div className="sch-row sch-mt">
          <button className="sch-small" disabled={running} onClick={onEdit}>
            Revise my answer
          </button>
          {rv.at && <span className="sch-muted sch-small">Compared {timeAgo(rv.at)}</span>}
        </div>
      </section>
    </>
  );
}

function FollowUps({ ctx, rv, sources, onOpen }: { ctx: QCtx; rv: AnswerReview; sources: Map<string, Source>; onOpen: (s: Source) => void }) {
  const api = useApi();
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [own, setOwn] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const toggle = (i: number) => setPicked((p) => (p.has(i) ? new Set([...p].filter((x) => x !== i)) : new Set([...p, i])));
  const add = () => {
    const items = rv.follow_ups.filter((f, i) => picked.has(i) && !f.added_id).map((f) => ({ text: f.question, why: f.why }));
    if (own.trim().length >= 3) items.push({ text: own.trim(), why: "" });
    if (!items.length) return;
    setBusy(true);
    api.addFollowups(ctx.d.question.id, items).then(
      () => {
        setBusy(false);
        setPicked(new Set());
        setOwn("");
        ctx.reload();
      },
      (e) => {
        setBusy(false);
        setError(String(e.message));
      },
    );
  };
  const count = picked.size + (own.trim().length >= 3 ? 1 : 0);
  return (
    <section className="sch-card">
      <h2>What to ask next</h2>
      <p className="sch-muted sch-small">Every answer opens new questions. Pick the ones you're curious about; they join this topic's tree, and their framing starts from your answer here.</p>
      <ErrorNote error={error} onClose={() => setError(null)} />
      <div className="sch-choices">
        {rv.follow_ups.map((f, i) =>
          f.added_id ? (
            <div key={i} className="sch-choice on">
              <span>
                <strong>{f.question}</strong>
                <button className="sch-link sch-small sch-left" onClick={() => ctx.shell.go("question", f.added_id!)}>
                  Added: open it →
                </button>
              </span>
            </div>
          ) : (
            <label key={i} className={`sch-choice ${picked.has(i) ? "on" : ""}`}>
              <input type="checkbox" checked={picked.has(i)} onChange={() => toggle(i)} />
              <span>
                <strong>{f.question}</strong>
                <span className="sch-small sch-muted">
                  <span className={`sch-badge sch-fu-${f.angle}`}>{ANGLE[f.angle]}</span> <CitedText text={f.why} sources={sources} onOpen={onOpen} />
                </span>
              </span>
            </label>
          ),
        )}
      </div>
      <div className="sch-fu-add">
        <input value={own} maxLength={500} placeholder="Or your own follow-up question" onChange={(e) => setOwn(e.target.value)} />
        <div>
          <button className="sch-primary" disabled={!count || busy} onClick={add}>
            {count ? `Add ${count} to my questions` : "Add to my questions"}
          </button>
        </div>
      </div>
    </section>
  );
}

function Tree({ ctx }: { ctx: QCtx }) {
  const { parent, children } = ctx.d;
  if (!parent && !children.length) return null;
  return (
    <section className="sch-card">
      <h2>Where this sits</h2>
      <ul className="sch-q-list">
        {parent && (
          <li>
            <button className="sch-link-plain sch-q-item" onClick={() => ctx.shell.go("question", parent.id)}>
              <span className="sch-grow">
                <span className="sch-muted sch-small">Came from</span>
                <strong>{parent.title}</strong>
              </span>
              <StageBadge stage={parent.stage} />
            </button>
          </li>
        )}
        {children.map((c) => (
          <li key={c.id}>
            <button className="sch-link-plain sch-q-item" onClick={() => ctx.shell.go("question", c.id)}>
              <span className="sch-grow">
                <span className="sch-muted sch-small">Follow-up</span>
                <strong>{c.title}</strong>
              </span>
              <StageBadge stage={c.stage} />
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
