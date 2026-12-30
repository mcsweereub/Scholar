import { useEffect, useState } from "react";
import { useApi } from "../api";
import type { Prediction } from "../types";
import { AutoText, ErrorNote } from "../ui";
import type { QCtx } from "./QuestionView";

const CONF_WORDS: [number, string][] = [
  [50, "a coin toss"],
  [60, "a hunch"],
  [70, "fairly sure"],
  [85, "confident"],
  [95, "near certain"],
];
const confWord = (c: number) => [...CONF_WORDS].reverse().find(([n]) => c >= n)?.[1] ?? "";

function Confidence({ value, onChange, disabled }: { value: number | null; onChange: (v: number) => void; disabled?: boolean }) {
  const v = value ?? 50;
  if (disabled) return <p className="sch-muted sch-small sch-conf-locked">How sure: <strong>{value == null ? "not set" : `${v}% · ${confWord(v)}`}</strong></p>;
  return (
    <label className={`sch-conf ${value == null ? "unset" : ""}`}>
      <span>
        How sure? <strong>{value == null ? "not set: drag to set" : `${v}% · ${confWord(v)}`}</strong>
      </span>
      <input type="range" min={50} max={100} step={5} value={v} disabled={disabled} onPointerDown={() => value == null && onChange(50)} onChange={(e) => onChange(Number(e.target.value))} aria-label="Confidence" />
    </label>
  );
}

export function PredictTab({ ctx }: { ctx: QCtx }) {
  const api = useApi();
  const q = ctx.d.question;
  const locked = !!q.predicted_at;
  const [preds, setPreds] = useState<Prediction[]>(q.predictions);
  const [overall, setOverall] = useState(q.overall_guess);
  const [overallConf, setOverallConf] = useState<number | null>(q.overall_confidence);
  const [extra, setExtra] = useState("");
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setPreds(q.predictions);
    setOverall(q.overall_guess);
    setOverallConf(q.overall_confidence);
  }, [q.updated_at]); // eslint-disable-line react-hooks/exhaustive-deps

  const dirty = JSON.stringify(preds) !== JSON.stringify(q.predictions) || overall !== q.overall_guess || overallConf !== q.overall_confidence;
  const anyGuess = overall.trim() !== "" || preds.some((p) => p.guess.trim());

  async function save(): Promise<boolean> {
    setError(null);
    try {
      await api.savePredictions(q.id, { predictions: preds, overall_guess: overall, overall_confidence: overallConf });
      setSaved(true);
      window.setTimeout(() => setSaved(false), 1500);
      ctx.reload();
      return true;
    } catch (e) {
      setError(String((e as Error).message));
      return false;
    }
  }

  async function lock() {
    if (!window.confirm("Lock in your predictions? You won't be able to change them, which is the point: you'll compare them with the evidence later.")) return;
    setBusy(true);
    try {
      if (dirty && !(await save())) return;
      await api.lockPredictions(q.id);
      ctx.reload();
    } catch (e) {
      setError(String((e as Error).message));
    } finally {
      setBusy(false);
    }
  }

  const set = (i: number, p: Partial<Prediction>) => setPreds(preds.map((x, k) => (k === i ? { ...x, ...p } : x)));

  return (
    <div className="sch-grid-2">
      <div>
        <ErrorNote error={error} onClose={() => setError(null)} />
        {locked ? (
          <div className="sch-banner sch-banner-info">
            <span>
              <strong>Locked in</strong> {new Date(q.predicted_at!).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" })}. {q.answer_seen_at
                ? "You'd already read the report, so these don't count towards your calibration."
                : "You'll compare these with what the evidence says once you've read the sources."}
            </span>
          </div>
        ) : q.answer_seen_at ? (
          <section className="sch-card sch-lead">
            <h2>You've already seen the answer</h2>
            <p>
              You read the report on this first, so these can't be blind guesses. Write down what you remember or expect anyway: it still shows you what stuck. They won't count towards your
              calibration.
            </p>
          </section>
        ) : (
          <section className="sch-card sch-lead">
            <h2>Guess before you read</h2>
            <p className="sch-muted">
              Write your honest best guess, even if it's a wild one. Being wrong and then finding out is one of the most memorable ways to learn, and it shows you what you actually believed. Nobody
              sees this but you.
            </p>
          </section>
        )}

        {preds.map((p, i) => (
          <section key={i} className="sch-card sch-pred">
            <div className="sch-row sch-label-row">
              <h3>{p.prompt}</h3>
              {!locked && (
                <button className="sch-quiet sch-small" onClick={() => setPreds(preds.filter((_, k) => k !== i))} aria-label="Remove this prediction">
                  Remove
                </button>
              )}
            </div>
            {locked ? (
              <p className="sch-guess">{p.guess || <span className="sch-muted">No guess</span>}</p>
            ) : (
              <AutoText minRows={1} value={p.guess} maxLength={2000} placeholder="My guess…" onChange={(e) => set(i, { guess: e.target.value })} />
            )}
            <Confidence value={p.confidence} disabled={locked} onChange={(c) => set(i, { confidence: c })} />
          </section>
        ))}

        {!locked && preds.length < 8 && (
          <div className="sch-row sch-add">
            <input
              className="sch-grow"
              value={extra}
              maxLength={500}
              placeholder="Add something else to predict"
              onChange={(e) => setExtra(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && extra.trim()) {
                  setPreds([...preds, { prompt: extra.trim(), guess: "", confidence: null }]);
                  setExtra("");
                }
              }}
            />
            <button
              className="sch-small"
              disabled={!extra.trim()}
              onClick={() => {
                setPreds([...preds, { prompt: extra.trim(), guess: "", confidence: null }]);
                setExtra("");
              }}
            >
              Add
            </button>
          </div>
        )}
      </div>

      <div>
        <section className="sch-card">
          <h2>Your answer, right now</h2>
          <p className="sch-muted sch-small">In a sentence or two, what do you think the answer to your question is?</p>
          {locked ? (
            <p className="sch-guess">{q.overall_guess || <span className="sch-muted">No overall guess</span>}</p>
          ) : (
            <AutoText minRows={3} value={overall} maxLength={4000} placeholder="I think…" onChange={(e) => setOverall(e.target.value)} />
          )}
          <Confidence value={overallConf} disabled={locked} onChange={setOverallConf} />
        </section>

        {!locked ? (
          <section className="sch-card">
            <div className="sch-row">
              <button disabled={!dirty} onClick={save}>
                Save
              </button>
              <button className="sch-primary" disabled={busy || !anyGuess} onClick={lock}>
                Lock in my predictions
              </button>
              {saved && <span className="sch-muted sch-small">Saved</span>}
            </div>
            {!anyGuess && <p className="sch-muted sch-small sch-mt">Write at least one guess to lock in.</p>}
          </section>
        ) : (
          <section className="sch-card sch-next">
            <h2>{q.answer_seen_at ? "Next: the evidence" : "Next: find the evidence"}</h2>
            <p className="sch-muted">
              {q.answer_seen_at
                ? "The sources from your report are already there, with a short reading list."
                : "Scholar searches research papers, checks them for retractions, and gives you a short reading list with what the evidence says."}
            </p>
            <button className="sch-primary" onClick={() => ctx.goTab("research")}>
              Go to Sources →
            </button>
          </section>
        )}
      </div>
    </div>
  );
}
