import { useEffect, useState } from "react";
import { useApi } from "../api";
import { AutoText, ErrorNote, JobPanel, PickList } from "../ui";
import type { QCtx } from "./QuestionView";

const TYPE_LABEL: Record<string, string> = {
  fact: "What's true",
  cause_effect: "Cause and effect",
  how_to: "How to do it",
  skill: "A skill to practise",
  compare: "A comparison",
  explain: "How or why it works",
  decide: "A decision",
};

const union = (a: string[], b: string[]) => [...a, ...b.filter((x) => !a.includes(x))];

export function FrameTab({ ctx }: { ctx: QCtx }) {
  const api = useApi();
  const q = ctx.d.question;
  const f = q.frame;
  const locked = !!q.predicted_at;
  const applied = q.stage !== "frame";

  const [choice, setChoice] = useState(0); // index into wordings, or -1 = your own
  const [own, setOwn] = useState(q.title);
  const [subs, setSubs] = useState<string[]>([]);
  const [subPick, setSubPick] = useState<boolean[]>([]);
  const [preds, setPreds] = useState<string[]>([]);
  const [predPick, setPredPick] = useState<boolean[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!f) return;
    const at = f.wordings.findIndex((w) => w.text === q.title);
    setChoice(applied ? at : 0);
    setOwn(q.title);
    const s = union(applied ? q.sub_questions : [], f.sub_questions);
    setSubs(s);
    setSubPick(s.map((x) => !applied || q.sub_questions.includes(x)));
    const keptPrompts = q.predictions.map((p) => p.prompt);
    const p = union(applied ? keptPrompts : [], f.predictions);
    setPreds(p);
    setPredPick(p.map((x) => !applied || keptPrompts.includes(x)));
  }, [q.updated_at, f]); // eslint-disable-line react-hooks/exhaustive-deps

  const title = choice >= 0 && f ? f.wordings[choice]?.text ?? own : own;

  async function apply() {
    setBusy(true);
    setError(null);
    try {
      await api.applyFrame(q.id, { title: title.trim(), sub_questions: subs.filter((_, i) => subPick[i]), predictions: preds.filter((_, i) => predPick[i]) });
      ctx.reload();
      ctx.goTab("predict");
    } catch (e) {
      setError(String((e as Error).message));
    } finally {
      setBusy(false);
    }
  }

  const running = ctx.job && (ctx.job.state === "queued" || ctx.job.state === "running");

  return (
    <div className="sch-grid-2">
      <div>
        {ctx.job && <JobPanel job={ctx.job} onEnd={ctx.reload} />}
        <ErrorNote error={error} onClose={() => setError(null)} />
        {!f ? (
          <section className="sch-card sch-empty">
            <h2>Sharpen the question</h2>
            <p>
              Claude rewords your question so it's specific and answerable, splits it into smaller questions, links it to what you already know and suggests what to predict. It won't tell you the
              answer: you'll guess first.
            </p>
            <button className="sch-primary" disabled={!!running} onClick={() => ctx.startJob(api.frame(q.id))}>
              {running ? "Working…" : "Sharpen with Claude"}
            </button>
          </section>
        ) : (
          <>
            <section className="sch-card">
              <div className="sch-row sch-label-row">
                <h2>Choose your wording</h2>
                <span className="sch-badge">{TYPE_LABEL[f.question_type] ?? f.question_type}</span>
              </div>
              {f.encouragement && <p className="sch-encourage">{f.encouragement}</p>}
              <div className="sch-choices" role="radiogroup">
                {f.wordings.map((w, i) => (
                  <label key={i} className={`sch-choice ${choice === i ? "on" : ""}`}>
                    <input type="radio" name="wording" checked={choice === i} disabled={locked} onChange={() => setChoice(i)} />
                    <span>
                      <strong>{w.text}</strong>
                      <span className="sch-muted sch-small">{i === 0 ? "Suggested. " : ""}{w.why}</span>
                    </span>
                  </label>
                ))}
                <label className={`sch-choice ${choice === -1 ? "on" : ""}`}>
                  <input type="radio" name="wording" checked={choice === -1} disabled={locked} onChange={() => setChoice(-1)} />
                  <span>
                    <strong>My own wording</strong>
                    {choice === -1 && <AutoText minRows={1} value={own} maxLength={500} disabled={locked} onChange={(e) => setOwn(e.target.value)} />}
                  </span>
                </label>
              </div>
              {f.scope_note && (
                <p className="sch-muted sch-small sch-mt">
                  <strong>Scope:</strong> {f.scope_note}
                </p>
              )}
            </section>

            <section className="sch-card">
              <h2>Smaller questions to work through</h2>
              <p className="sch-muted sch-small">Untick any you don't care about; add your own.</p>
              {locked ? (
                <ol className="sch-tight">{q.sub_questions.map((s) => <li key={s}>{s}</li>)}</ol>
              ) : (
                <PickList items={subs} picked={subPick} onChange={(i, p) => (setSubs(i), setSubPick(p))} placeholder="Another question you'd like answered" />
              )}
            </section>

            <section className="sch-card">
              <h2>Things to predict</h2>
              <p className="sch-muted sch-small">Next you'll guess the answers to these, before reading anything, and check them against the evidence later.</p>
              {locked ? (
                <ul className="sch-tight">{q.predictions.map((p) => <li key={p.prompt}>{p.prompt}</li>)}</ul>
              ) : (
                <PickList items={preds} picked={predPick} onChange={(i, p) => (setPreds(i), setPredPick(p))} placeholder="Something else you could guess now" />
              )}
            </section>

            {!locked && (
              <div className="sch-row sch-sticky-save">
                <button className="sch-primary" disabled={busy || title.trim().length < 3} onClick={apply}>
                  {applied ? "Save framing" : "Use this framing"} → Predict
                </button>
                <button className="sch-quiet" disabled={!!running} onClick={() => ctx.startJob(api.frame(q.id))}>
                  Sharpen again
                </button>
              </div>
            )}
            {locked && <p className="sch-muted sch-small">Your predictions are locked in, so the framing is fixed for this question. Ask a follow-up to explore a different angle.</p>}
          </>
        )}
      </div>

      <div>
        {f?.warm_up && (
          <section className="sch-card sch-do">
            <div className="sch-do-head">
              <span className="sch-badge sch-badge-do">Do this today</span>
              <span className="sch-muted sch-small">about {f.warm_up.minutes} min</span>
            </div>
            <h2>{f.warm_up.title}</h2>
            <ol className="sch-tight">{f.warm_up.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
            <p className="sch-muted sch-small">{f.warm_up.why}</p>
          </section>
        )}
        {f && f.hooks.length > 0 && (
          <section className="sch-card">
            <h2>Connections to what you know</h2>
            <ul className="sch-hooks">
              {f.hooks.map((h, i) => (
                <li key={i}>
                  <strong>{h.known}</strong>
                  <span>{h.link}</span>
                </li>
              ))}
            </ul>
          </section>
        )}
        {f && f.key_terms.length > 0 && (
          <section className="sch-card">
            <h2>Words you'll meet</h2>
            <dl className="sch-terms">
              {f.key_terms.map((t) => (
                <div key={t.term}>
                  <dt>{t.term}</dt>
                  <dd>{t.meaning}</dd>
                </div>
              ))}
            </dl>
          </section>
        )}
        <Reflections ctx={ctx} />
      </div>
    </div>
  );
}

/** Your own reflections on the question: editable any time; Claude reads them in every step. */
function Reflections({ ctx }: { ctx: QCtx }) {
  const api = useApi();
  const q = ctx.d.question;
  const [v, setV] = useState({ why: q.why, known: q.known, goal: q.goal });
  const [saved, setSaved] = useState(false);
  useEffect(() => setV({ why: q.why, known: q.known, goal: q.goal }), [q.updated_at]); // eslint-disable-line react-hooks/exhaustive-deps
  const dirty = v.why !== q.why || v.known !== q.known || v.goal !== q.goal;
  async function save() {
    await api.updateQuestion(q.id, v);
    setSaved(true);
    window.setTimeout(() => setSaved(false), 1500);
    ctx.reload();
  }
  return (
    <section className="sch-card">
      <h2>Why you're asking</h2>
      <div className="sch-reflect">
        <label>
          Why it matters to you
          <AutoText minRows={1} value={v.why} maxLength={4000} onChange={(e) => setV({ ...v, why: e.target.value })} />
        </label>
        <label>
          What you already know or believe
          <AutoText minRows={1} value={v.known} maxLength={4000} onChange={(e) => setV({ ...v, known: e.target.value })} />
        </label>
        <label>
          What a good answer would let you do
          <AutoText minRows={1} value={v.goal} maxLength={4000} onChange={(e) => setV({ ...v, goal: e.target.value })} />
        </label>
      </div>
      <div className="sch-row sch-mt">
        <button className="sch-small" disabled={!dirty} onClick={save}>
          Save
        </button>
        {saved && <span className="sch-muted sch-small">Saved</span>}
        {dirty && ctx.d.question.frame && <span className="sch-muted sch-small">Then “Sharpen again” to use the changes.</span>}
      </div>
    </section>
  );
}
