import { useCallback, useEffect, useRef, useState } from "react";
import { useApi } from "../api";
import type { Shell } from "../App";
import { TIER_LABEL } from "../sources";
import type { Card, CardCounts } from "../types";
import { AutoText, ErrorNote, PageHead, Spinner } from "../ui";

const RATINGS: { n: number; label: string; hint: string }[] = [
  { n: 1, label: "Again", hint: "Didn't remember it" },
  { n: 2, label: "Hard", hint: "Remembered with real effort, or only partly" },
  { n: 3, label: "Good", hint: "Remembered it" },
  { n: 4, label: "Easy", hint: "Instantly, completely" },
];

interface Check {
  verdict: "correct" | "partly" | "incorrect";
  feedback: string;
  rating: number;
}

function days(n: number | undefined): string {
  if (n === undefined) return "";
  if (n <= 0) return "today";
  if (n === 1) return "1 day";
  if (n < 31) return `${n} days`;
  if (n < 365) return `${Math.round(n / 30)} mo`;
  return "1 yr";
}

/** Spaced review: the cards due today, one at a time. Recall first (typing helps), then rate how it went. */
export function ReviewView({ shell }: { shell: Shell }) {
  const api = useApi();
  const [queue, setQueue] = useState<Card[] | null>(null);
  const [counts, setCounts] = useState<CardCounts | null>(null);
  const [doneToday, setDoneToday] = useState(0);
  const [session, setSession] = useState(0);
  const [shown, setShown] = useState(false);
  const [answer, setAnswer] = useState("");
  const [check, setCheck] = useState<Check | null>(null);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const poll = useRef<number | null>(null);

  const load = useCallback(() => {
    api.reviewQueue().then(
      (r) => {
        setQueue(r.cards);
        setCounts(r.counts);
        setDoneToday(r.reviewed_today);
      },
      (e) => setError(String(e.message)),
    );
  }, [api]);
  useEffect(load, [load]);
  useEffect(() => () => {
    if (poll.current) window.clearInterval(poll.current);
  }, []);

  const card = queue?.[0];

  const reset = () => {
    setShown(false);
    setAnswer("");
    setCheck(null);
    setChecking(false);
    if (poll.current) window.clearInterval(poll.current);
  };

  const rate = useCallback(
    (n: number) => {
      if (!card || busy) return;
      setBusy(true);
      api.reviewCard(card.id, n, answer.trim()).then(
        () => {
          setBusy(false);
          setSession((s) => s + 1);
          reset();
          const rest = queue!.slice(1);
          // "Again" cards are due today; they come back when the queue is reloaded at the end.
          if (rest.length) setQueue(rest);
          else load();
          shell.changed();
        },
        (e) => {
          setBusy(false);
          setError(String(e.message));
        },
      );
    },
    [card, busy, answer, queue],
  );

  const askClaude = () => {
    if (!card || !answer.trim()) return;
    setChecking(true);
    setShown(true);
    api.checkCard(card.id, answer.trim()).then(
      ({ job }) => {
        const id = job.id;
        const finish = (j: typeof job) => {
          if (j.state === "done" && j.result) setCheck(j.result as unknown as Check);
          if (j.state === "failed") setError(j.error ?? "Claude couldn't check it.");
          if (j.state !== "queued" && j.state !== "running") {
            setChecking(false);
            if (poll.current) window.clearInterval(poll.current);
          }
        };
        finish(job);
        if (job.state === "queued" || job.state === "running") {
          poll.current = window.setInterval(() => api.job(id).then((r) => finish(r.job), () => undefined), 1000);
        }
      },
      (e) => {
        setChecking(false);
        setError(String(e.message));
      },
    );
  };

  // Keyboard: Enter (outside the answer box) shows the answer; 1-4 rate once it's shown.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement)?.tagName === "TEXTAREA" || (e.target as HTMLElement)?.tagName === "INPUT") return;
      if (!shown && (e.key === " " || e.key === "Enter")) {
        e.preventDefault();
        setShown(true);
      } else if (shown && ["1", "2", "3", "4"].includes(e.key)) rate(Number(e.key));
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [shown, rate]);

  if (!queue) return error ? <ErrorNote error={error} /> : null;

  if (!card) {
    return (
      <>
        <PageHead title="Review" sub="Recall cards come back just before you'd forget them." />
        <section className="sch-card sch-empty">
          <h2>{session > 0 ? "All done for today" : "Nothing due"}</h2>
          <p>
            {doneToday > 0 ? `You reviewed ${doneToday} card${doneToday === 1 ? "" : "s"} today. ` : ""}
            {counts && counts.total > 0
              ? `${counts.total} card${counts.total === 1 ? "" : "s"} in all; each one comes back when it's due.`
              : "Cards come from the Recall and Teach steps of a question: the parts you missed become cards."}
          </p>
          <button onClick={() => shell.go("home")}>Back to Today</button>
        </section>
      </>
    );
  }

  const total = session + queue.length;
  return (
    <>
      <PageHead title="Review" sub={`${session + 1} of ${total}${card.reps === 0 ? " · new card" : ""}`}>
        <div className="sch-progress" style={{ width: 160 }} aria-hidden="true">
          <div style={{ width: `${(100 * session) / Math.max(1, total)}%` }} />
        </div>
      </PageHead>
      <ErrorNote error={error} onClose={() => setError(null)} />
      <section className="sch-card sch-review-card">
        <button className="sch-link sch-small sch-left" onClick={() => shell.go("question", card.question_id)}>
          {card.topic_name} · {card.question_title}
        </button>
        <p className="sch-review-front">{card.front}</p>
        <label>
          <span>
            Your answer <span className="sch-muted">(optional: typing it makes you really recall it)</span>
          </span>
          <AutoText value={answer} maxLength={4000} disabled={shown && !!check} onChange={(e) => setAnswer(e.target.value)} />
        </label>
        {!shown ? (
          <div className="sch-row">
            <button className="sch-primary" onClick={() => setShown(true)}>
              Show answer
            </button>
            {answer.trim() && <button onClick={askClaude}>Check with Claude</button>}
            <span className="sch-muted sch-small sch-push">Enter to show, then 1-4 to rate</span>
          </div>
        ) : (
          <>
            <div className="sch-review-back">
              <p>{card.back.replace(/\s*\[S\d+(?:\s*,\s*S\d+)*\]/g, "")}</p>
              {card.source_info && card.source_info.length > 0 && (
                <ul className="sch-plain-list sch-small sch-muted">
                  {card.source_info.map((s) => (
                    <li key={s.label}>
                      <span className="sch-badge">{s.label}</span> {s.title}
                      {s.year ? ` (${s.year})` : ""} · {TIER_LABEL[s.tier]}
                    </li>
                  ))}
                </ul>
              )}
            </div>
            {checking && (
              <div className="sch-row sch-small">
                <Spinner /> Claude is checking your answer…
              </div>
            )}
            {check && (
              <div className={`sch-check sch-check-${check.verdict}`}>
                <strong>{check.verdict === "correct" ? "Correct" : check.verdict === "partly" ? "Partly right" : "Not quite"}</strong> {check.feedback}
              </div>
            )}
            {!answer.trim() || check || checking ? null : (
              <button className="sch-small" onClick={askClaude}>
                Check with Claude
              </button>
            )}
            <div className="sch-ratings" role="group" aria-label="How well did you remember it?">
              {RATINGS.map((r) => (
                <button key={r.n} className={`sch-rating sch-rating-${r.n} ${check?.rating === r.n ? "suggested" : ""}`} disabled={busy} title={r.hint} onClick={() => rate(r.n)}>
                  <strong>{r.label}</strong>
                  <span className="sch-small sch-muted">{days(card.preview?.[String(r.n)])}</span>
                </button>
              ))}
            </div>
            {check && <p className="sch-muted sch-small">Claude suggests “{RATINGS[check.rating - 1].label}”. The choice is yours.</p>}
          </>
        )}
      </section>
    </>
  );
}
