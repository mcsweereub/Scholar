import { useMemo, useState } from "react";
import { useApi } from "../api";
import { Cites, CitedText, SourcePanel } from "../sources";
import type { Attempt, Card, Correction, Point, RecallMarking, Source, TeachCritique } from "../types";
import { AutoText, ErrorNote, JobPanel, timeAgo } from "../ui";
import type { QCtx } from "./QuestionView";

const PERSONAS = ["A curious 12-year-old", "A friend who's never heard of it", "A sceptical expert", "Someone who has to decide today"];

/** "today", "tomorrow", "in 5 days", "3 days ago". */
export function dueLabel(due: string, today: string): string {
  const days = Math.round((Date.parse(due) - Date.parse(today)) / 86400000);
  if (days === 0) return "due today";
  if (days < 0) return `due ${-days} day${days === -1 ? "" : "s"} ago`;
  if (days === 1) return "due tomorrow";
  return `due in ${days} days`;
}

function useSources(ctx: QCtx) {
  const byLabel = useMemo(() => new Map(ctx.d.sources.filter((s) => s.label).map((s) => [s.label!, s])), [ctx.d.sources]);
  const [open, setOpen] = useState<Source | null>(null);
  const thisYear = Number((ctx.shell.status?.today ?? "2026").slice(0, 4));
  const panel = open && <SourcePanel s={open} thisYear={thisYear} onClose={() => setOpen(null)} />;
  return { byLabel, setOpen, panel };
}

function NeedSources({ ctx }: { ctx: QCtx }) {
  return (
    <section className="sch-card sch-empty">
      <h2>Find sources first</h2>
      <p>What you write here is checked against what the evidence says, so Scholar needs the sources first.</p>
      <button className="sch-primary" onClick={() => ctx.goTab("research")}>
        Go to Sources
      </button>
    </section>
  );
}

function Unmarked({ a, ctx, running }: { a: Attempt; ctx: QCtx; running: boolean }) {
  const api = useApi();
  if (running) return null;
  return (
    <div className="sch-banner">
      <span>Not marked yet (Claude may have been busy). Your writing is saved.</span>
      <button className="sch-small sch-push" onClick={() => ctx.startJob(api.markAttempt(a.id))}>
        Mark it
      </button>
    </div>
  );
}

function History({ attempts, render }: { attempts: Attempt[]; render: (a: Attempt) => React.ReactNode }) {
  if (!attempts.length) return null;
  return (
    <section className="sch-card">
      <details>
        <summary>
          <strong>Earlier attempts</strong> <span className="sch-muted sch-small">{attempts.length}</span>
        </summary>
        {attempts.map((a) => (
          <div key={a.id} className="sch-attempt-old">
            <div className="sch-muted sch-small">
              {timeAgo(a.created_at)}
              {a.persona ? ` · for ${a.persona}` : ""} · {render(a)}
            </div>
            <p className="sch-small sch-prewrap">{a.text}</p>
          </div>
        ))}
      </details>
    </section>
  );
}

// -- Recall ------------------------------------------------------------------------------------

export function RecallTab({ ctx }: { ctx: QCtx }) {
  const api = useApi();
  const q = ctx.d.question;
  const { byLabel, setOpen, panel } = useSources(ctx);
  const attempts = ctx.d.attempts.filter((a) => a.kind === "recall");
  const [text, setText] = useState("");
  const [writing, setWriting] = useState(attempts.length === 0);
  const [error, setError] = useState<string | null>(null);
  const job = ctx.job && ctx.job.kind === "recall" ? ctx.job : null;
  const running = !!job && (job.state === "queued" || job.state === "running");

  if (!q.synthesis) return <NeedSources ctx={ctx} />;
  const latest = attempts[0];
  const m = latest?.marking as RecallMarking | null | undefined;

  const submit = () => {
    setError(null);
    api.recall(q.id, text.trim()).then(
      (r) => {
        setText("");
        setWriting(false);
        ctx.startJob(Promise.resolve({ job: r.job }));
        ctx.reload();
      },
      (e) => setError(String(e.message)),
    );
  };
  const words = text.trim() ? text.trim().split(/\s+/).length : 0;

  return (
    <>
      {job && <JobPanel job={job} onEnd={ctx.reload} />}
      <ErrorNote error={error} onClose={() => setError(null)} />
      <div className="sch-grid-2">
        <div>
          {writing ? (
            <section className="sch-card">
              <h2>Write what you remember</h2>
              <p>
                <strong>Close the sources and don't look.</strong> Write everything you can remember about your question: what the evidence found, how strong it is, the caveats, what your exercises showed. Struggling to remember is the part that builds memory, so a messy, partial answer is fine.
              </p>
              <ul className="sch-tight sch-small sch-muted">
                <li>What's the short answer to your question?</li>
                <li>What did the main studies find, and how sure can you be?</li>
                <li>Where do the sources disagree, and what don't they tell you?</li>
                <li>What surprised you compared with your prediction?</li>
              </ul>
              <AutoText minRows={9} value={text} maxLength={20000} placeholder="Start anywhere…" onChange={(e) => setText(e.target.value)} />
              <div className="sch-row sch-mt">
                <button className="sch-primary" disabled={text.trim().length < 20 || running} onClick={submit}>
                  Mark it
                </button>
                {attempts.length > 0 && (
                  <button className="sch-quiet" onClick={() => setWriting(false)}>
                    Cancel
                  </button>
                )}
                <span className="sch-muted sch-small sch-push">{words} words</span>
              </div>
            </section>
          ) : (
            latest && (
              <section className="sch-card">
                <div className="sch-row sch-label-row">
                  <h2>Your recall</h2>
                  <span className="sch-muted sch-small">{timeAgo(latest.created_at)}</span>
                </div>
                {!m && <Unmarked a={latest} ctx={ctx} running={running} />}
                {m && <RecallView m={m} sources={byLabel} onOpen={setOpen} />}
                <details className="sch-mt">
                  <summary className="sch-small">What you wrote</summary>
                  <p className="sch-small sch-prewrap">{latest.text}</p>
                </details>
                <div className="sch-row sch-mt">
                  <button className="sch-primary" disabled={running} onClick={() => setWriting(true)}>
                    Recall again
                  </button>
                  <span className="sch-muted sch-small">Best after a day or two: spacing it out is what makes it last.</span>
                </div>
              </section>
            )
          )}
          <History attempts={writing ? attempts : attempts.slice(1)} render={(a) => (a.marking ? `${(a.marking as RecallMarking).score}%` : "not marked")} />
        </div>
        <div>
          <CardList ctx={ctx} cards={ctx.d.cards} sources={byLabel} onOpen={setOpen} />
        </div>
      </div>
      {panel}
    </>
  );
}

function PointList({ title, items, tone, sources, onOpen }: { title: string; items: Point[]; tone: string; sources: Map<string, Source>; onOpen: (s: Source) => void }) {
  if (!items.length) return null;
  return (
    <div className={`sch-mark sch-mark-${tone}`}>
      <h4>{title}</h4>
      <ul className="sch-tight">
        {items.map((p, i) => (
          <li key={i}>
            {p.point} <Cites ids={p.sources} sources={sources} onOpen={onOpen} />
          </li>
        ))}
      </ul>
    </div>
  );
}

function Corrections({ title, items, sources, onOpen }: { title: string; items: Correction[]; sources: Map<string, Source>; onOpen: (s: Source) => void }) {
  if (!items.length) return null;
  return (
    <div className="sch-mark sch-mark-wrong">
      <h4>{title}</h4>
      <ul className="sch-tight">
        {items.map((c, i) => (
          <li key={i}>
            <span className="sch-muted">You said:</span> <s>{c.you_said}</s>
            <br />
            <CitedText text={c.correction} sources={sources} onOpen={onOpen} /> <Cites ids={c.sources.filter((id) => !c.correction.includes(id))} sources={sources} onOpen={onOpen} />
          </li>
        ))}
      </ul>
    </div>
  );
}

function RecallView({ m, sources, onOpen }: { m: RecallMarking; sources: Map<string, Source>; onOpen: (s: Source) => void }) {
  return (
    <div className="sch-marking">
      <div className="sch-row">
        <span className="sch-score">{m.score}%</span>
        <div className="sch-progress sch-grow" aria-label={`${m.score}% recalled`}>
          <div style={{ width: `${m.score}%` }} />
        </div>
      </div>
      <p>
        <CitedText text={m.summary} sources={sources} onOpen={onOpen} />
      </p>
      <PointList title="You remembered" items={m.covered} tone="covered" sources={sources} onOpen={onOpen} />
      <PointList title="You missed" items={m.missed} tone="missed" sources={sources} onOpen={onOpen} />
      <Corrections title="Not quite right" items={m.wrong} sources={sources} onOpen={onOpen} />
      {m.card_ids.length > 0 && (
        <p className="sch-small sch-muted">
          {m.card_ids.length} recall card{m.card_ids.length === 1 ? "" : "s"} added to your review, gaps first.
        </p>
      )}
    </div>
  );
}

// -- Teach -------------------------------------------------------------------------------------

export function TeachTab({ ctx }: { ctx: QCtx }) {
  const api = useApi();
  const q = ctx.d.question;
  const { byLabel, setOpen, panel } = useSources(ctx);
  const attempts = ctx.d.attempts.filter((a) => a.kind === "teach");
  const [persona, setPersona] = useState(attempts[0]?.persona ?? PERSONAS[0]);
  const [text, setText] = useState("");
  const [writing, setWriting] = useState(attempts.length === 0);
  const [error, setError] = useState<string | null>(null);
  const job = ctx.job && ctx.job.kind === "teach" ? ctx.job : null;
  const running = !!job && (job.state === "queued" || job.state === "running");

  if (!q.synthesis) return <NeedSources ctx={ctx} />;
  const latest = attempts[0];
  const m = latest?.marking as TeachCritique | null | undefined;
  const custom = !PERSONAS.includes(persona);

  const submit = () => {
    setError(null);
    api.teach(q.id, text.trim(), persona.trim()).then(
      (r) => {
        setText("");
        setWriting(false);
        ctx.startJob(Promise.resolve({ job: r.job }));
        ctx.reload();
      },
      (e) => setError(String(e.message)),
    );
  };

  return (
    <>
      {job && <JobPanel job={job} onEnd={ctx.reload} />}
      <ErrorNote error={error} onClose={() => setError(null)} />
      <div className="sch-grid-2">
        <div>
          {writing ? (
            <section className="sch-card">
              <h2>Explain it to someone</h2>
              <p>If you can explain it simply, you understand it. Pick who you're talking to, then explain your answer in plain words, as if they were in front of you. Claude plays them and asks what they'd ask next.</p>
              <div className="sch-chips" role="group" aria-label="Who you're explaining to">
                {PERSONAS.map((p) => (
                  <button key={p} className={`sch-chip ${persona === p ? "on" : ""}`} aria-pressed={persona === p} onClick={() => setPersona(p)}>
                    {p}
                  </button>
                ))}
                <button className={`sch-chip ${custom ? "on" : ""}`} aria-pressed={custom} onClick={() => setPersona(custom ? persona : "")}>
                  Someone else…
                </button>
              </div>
              {custom && <input className="sch-mt" value={persona} maxLength={200} placeholder="e.g. my gran, who loves her afternoon nap" onChange={(e) => setPersona(e.target.value)} />}
              <label className="sch-mt">
                <span>Your explanation, for {persona.trim() || "them"}</span>
                <AutoText minRows={9} value={text} maxLength={20000} placeholder="So, here's the thing…" onChange={(e) => setText(e.target.value)} />
              </label>
              <div className="sch-row sch-mt">
                <button className="sch-primary" disabled={text.trim().length < 20 || !persona.trim() || running} onClick={submit}>
                  Get feedback
                </button>
                {attempts.length > 0 && (
                  <button className="sch-quiet" onClick={() => setWriting(false)}>
                    Cancel
                  </button>
                )}
              </div>
            </section>
          ) : (
            latest && (
              <section className="sch-card">
                <div className="sch-row sch-label-row">
                  <h2>For {latest.persona.charAt(0).toLowerCase() + latest.persona.slice(1)}</h2>
                  <span className="sch-muted sch-small">{timeAgo(latest.created_at)}</span>
                </div>
                {!m && <Unmarked a={latest} ctx={ctx} running={running} />}
                {m && <TeachView m={m} persona={latest.persona} sources={byLabel} onOpen={setOpen} />}
                <details className="sch-mt">
                  <summary className="sch-small">Your explanation</summary>
                  <p className="sch-small sch-prewrap">{latest.text}</p>
                </details>
                <div className="sch-row sch-mt">
                  <button className="sch-primary" disabled={running} onClick={() => setWriting(true)}>
                    Explain again
                  </button>
                  <span className="sch-muted sch-small">Try answering their questions, or explain it to someone new.</span>
                </div>
              </section>
            )
          )}
          <History attempts={writing ? attempts : attempts.slice(1)} render={(a) => (a.marking ? `clarity ${(a.marking as TeachCritique).clarity}/5` : "not marked")} />
        </div>
        <div>
          <CardList ctx={ctx} cards={ctx.d.cards} sources={byLabel} onOpen={setOpen} />
        </div>
      </div>
      {panel}
    </>
  );
}

function TeachView({ m, persona, sources, onOpen }: { m: TeachCritique; persona: string; sources: Map<string, Source>; onOpen: (s: Source) => void }) {
  return (
    <div className="sch-marking">
      <div className="sch-row">
        <span className="sch-dots" aria-label={`Clarity ${m.clarity} of 5`}>
          {[1, 2, 3, 4, 5].map((i) => (
            <span key={i} className={i <= m.clarity ? "on" : ""} />
          ))}
        </span>
        <span className="sch-muted sch-small">clarity for this listener</span>
      </div>
      <p>
        <CitedText text={m.summary} sources={sources} onOpen={onOpen} />
      </p>
      {m.questions.length > 0 && (
        <div className="sch-asks">
          <h4>{persona} asks</h4>
          {m.questions.map((x, i) => (
            <p key={i} className="sch-bubble">
              {x}
            </p>
          ))}
        </div>
      )}
      {m.worked.length > 0 && (
        <div className="sch-mark sch-mark-covered">
          <h4>What worked</h4>
          <ul className="sch-tight">
            {m.worked.map((x, i) => (
              <li key={i}>
                <CitedText text={x} sources={sources} onOpen={onOpen} />
              </li>
            ))}
          </ul>
        </div>
      )}
      {m.gaps.length > 0 && (
        <div className="sch-mark sch-mark-missed">
          <h4>What they'd still need</h4>
          <ul className="sch-tight">
            {m.gaps.map((x, i) => (
              <li key={i}>
                <CitedText text={x} sources={sources} onOpen={onOpen} />
              </li>
            ))}
          </ul>
        </div>
      )}
      <Corrections title="Not quite right" items={m.errors} sources={sources} onOpen={onOpen} />
      {m.jargon.length > 0 && (
        <p className="sch-small">
          <strong>Words they wouldn't know:</strong> {m.jargon.join(", ")}
        </p>
      )}
      {m.tip && (
        <p className="sch-small">
          <strong>Next time: </strong>
          <CitedText text={m.tip} sources={sources} onOpen={onOpen} />
        </p>
      )}
      {m.card_ids.length > 0 && (
        <p className="sch-small sch-muted">
          {m.card_ids.length} recall card{m.card_ids.length === 1 ? "" : "s"} added to your review.
        </p>
      )}
    </div>
  );
}

// -- cards -------------------------------------------------------------------------------------

function CardList({ ctx, cards, sources, onOpen }: { ctx: QCtx; cards: Card[]; sources: Map<string, Source>; onOpen: (s: Source) => void }) {
  const api = useApi();
  const today = ctx.shell.status?.today ?? "";
  const [editing, setEditing] = useState<number | "new" | null>(null);
  const [front, setFront] = useState("");
  const [back, setBack] = useState("");
  const [error, setError] = useState<string | null>(null);
  const due = cards.filter((c) => !c.suspended && c.due <= today).length;

  const start = (c: Card | null) => {
    setEditing(c ? c.id : "new");
    setFront(c?.front ?? "");
    setBack(c?.back ?? "");
  };
  const save = () => {
    const p = editing === "new" ? api.addCard(ctx.d.question.id, { front: front.trim(), back: back.trim() }) : api.updateCard(editing as number, { front: front.trim(), back: back.trim() });
    p.then(
      () => {
        setEditing(null);
        ctx.reload();
      },
      (e) => setError(String(e.message)),
    );
  };
  const act = (p: Promise<unknown>) => p.then(ctx.reload, (e) => setError(String(e.message)));

  const form = (
    <div className="sch-card-form">
      <label>
        Question
        <input value={front} maxLength={500} placeholder="A question that makes you remember one idea" onChange={(e) => setFront(e.target.value)} />
      </label>
      <label>
        Answer
        <AutoText value={back} maxLength={1000} onChange={(e) => setBack(e.target.value)} />
      </label>
      <div className="sch-row">
        <button className="sch-primary sch-small" disabled={front.trim().length < 3 || !back.trim()} onClick={save}>
          Save
        </button>
        <button className="sch-quiet sch-small" onClick={() => setEditing(null)}>
          Cancel
        </button>
      </div>
    </div>
  );

  return (
    <section className="sch-card">
      <div className="sch-row sch-label-row">
        <h2>Recall cards</h2>
        {due > 0 && (
          <button className="sch-primary sch-small" onClick={() => ctx.shell.go("review")}>
            Review {due} now
          </button>
        )}
      </div>
      <p className="sch-muted sch-small">Each comes back just before you'd forget it: a day later, then a few days, then weeks.</p>
      <ErrorNote error={error} onClose={() => setError(null)} />
      {cards.length === 0 && editing !== "new" && <p className="sch-small">None yet. Recall or teach it and the gaps become cards, or write your own.</p>}
      <ul className="sch-cards">
        {cards.map((c) =>
          editing === c.id ? (
            <li key={c.id}>{form}</li>
          ) : (
            <li key={c.id} className={c.suspended ? "off" : ""}>
              <strong>{c.front}</strong>
              <span className="sch-small">
                <CitedText text={c.back} sources={sources} onOpen={onOpen} />
              </span>
              <span className="sch-row sch-small sch-muted">
                <span>{c.suspended ? "paused" : dueLabel(c.due, today)}</span>
                {c.reps > 0 && <span>· reviewed {c.reps}×</span>}
                <span className="sch-push" />
                <button className="sch-link sch-small" onClick={() => start(c)}>
                  Edit
                </button>
                <button className="sch-link sch-small" onClick={() => act(api.updateCard(c.id, { suspended: !c.suspended }))}>
                  {c.suspended ? "Resume" : "Pause"}
                </button>
                <button
                  className="sch-link sch-small"
                  onClick={() => {
                    if (window.confirm("Delete this card and its review history?")) act(api.deleteCard(c.id));
                  }}
                >
                  Delete
                </button>
              </span>
            </li>
          ),
        )}
      </ul>
      {editing === "new" ? (
        form
      ) : (
        <button className="sch-small sch-mt" onClick={() => start(null)}>
          Add a card
        </button>
      )}
    </section>
  );
}
