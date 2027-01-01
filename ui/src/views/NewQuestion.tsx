import { useState } from "react";
import { useApi } from "../api";
import type { Shell } from "../App";
import type { Level } from "../types";
import { AutoText, ErrorNote } from "../ui";

const EXAMPLES = [
  "Does a 20-minute nap actually improve afternoon focus?",
  "How do I keep pH stable in a deep-water hydroponics system?",
  "Why do some habits stick and others fade after a week?",
  "What makes an index make a SQL query faster?",
];

/** Asking a question, one of two ways. Study: the question, its topic, and three short reflections that make it
 *  yours; creating it starts Claude's framing. Research: just the question; creating it starts the report. */
export function NewQuestion({ shell, topicId, parentId, compact }: { shell: Shell; topicId?: number; parentId?: number; compact?: boolean }) {
  const api = useApi();
  const [mode, setMode] = useState<"study" | "research">("study");
  const [text, setText] = useState("");
  const [topic, setTopic] = useState("");
  const [level, setLevel] = useState<Level>("new");
  const [why, setWhy] = useState("");
  const [known, setKnown] = useState("");
  const [goal, setGoal] = useState("");
  const [open, setOpen] = useState(!compact);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const existing = shell.topics.find((t) => t.name.toLowerCase() === topic.trim().toLowerCase());
  const research = mode === "research";
  const ready = text.trim().length >= 3 && (research || topicId != null || topic.trim().length > 0);

  async function start() {
    setBusy(true);
    setError(null);
    try {
      if (research) {
        const r = await api.addReport({ text: text.trim(), ...(topicId != null ? { topic_id: topicId } : { topic_name: topic.trim() }) });
        shell.changed();
        shell.go("question", r.question.id);
        return;
      }
      const r = await api.addQuestion({
        ...(topicId != null ? { topic_id: topicId } : { topic_name: topic.trim(), level }),
        text: text.trim(),
        why,
        known,
        goal,
        parent_id: parentId ?? null,
      });
      await api.frame(r.question.id).catch(() => undefined); // the Frame tab offers it again if this fails
      shell.changed();
      shell.go("question", r.question.id);
    } catch (e) {
      setError(String((e as Error).message));
      setBusy(false);
    }
  }

  return (
    <div className="sch-ask">
      <ErrorNote error={error} onClose={() => setError(null)} />
      {!parentId && (
        <div className="sch-modes">
          <div className="sch-seg" role="group" aria-label="What to do with it">
            <button className={research ? "" : "on"} aria-pressed={!research} onClick={() => setMode("study")}>
              Study
            </button>
            <button className={research ? "on" : ""} aria-pressed={research} onClick={() => setMode("research")}>
              Research
            </button>
          </div>
          <span className="sch-muted sch-small">{research ? "Get a balanced, cited report. No other steps." : "Predict, read, practise and remember it."}</span>
        </div>
      )}
      <label>
        {parentId ? "Your follow-up question" : research ? "Your question or subject" : "Your question"}
        <AutoText className="sch-ask-q" minRows={2} value={text} maxLength={500} placeholder={EXAMPLES[Math.floor(Date.now() / 86_400_000) % EXAMPLES.length]} onChange={(e) => setText(e.target.value)} />
      </label>
      {topicId == null && (
        <div className="sch-row">
          <label className="sch-grow">
            {research ? "Topic (optional)" : "Topic"}
            <input list="sch-topic-names" value={topic} maxLength={80} placeholder={research ? "Filed under Research if you leave it blank" : "e.g. Sleep, Hydroponics, SQL"} onChange={(e) => setTopic(e.target.value)} />
            <datalist id="sch-topic-names">
              {shell.topics.map((t) => (
                <option key={t.id} value={t.name} />
              ))}
            </datalist>
          </label>
          {!research && !existing && topic.trim() && (
            <label>
              How well do you know it?
              <select value={level} onChange={(e) => setLevel(e.target.value as Level)}>
                <option value="new">New to me</option>
                <option value="some">I know the basics</option>
                <option value="solid">I know it well</option>
              </select>
            </label>
          )}
        </div>
      )}
      {research ? null : compact && !open ? (
        <button className="sch-link sch-small" onClick={() => setOpen(true)}>
          + Make it yours (why it matters, what you know)
        </button>
      ) : (
        <div className="sch-reflect">
          <p className="sch-muted sch-small">Optional, but they make a big difference: curiosity and what you already know are what new facts stick to.</p>
          <label>
            Why does it matter to you?
            <AutoText minRows={1} value={why} maxLength={4000} placeholder="What made you wonder? What's at stake for you?" onChange={(e) => setWhy(e.target.value)} />
          </label>
          <label>
            What do you already know or believe about it?
            <AutoText minRows={1} value={known} maxLength={4000} placeholder="Even half-remembered things or hunches" onChange={(e) => setKnown(e.target.value)} />
          </label>
          <label>
            What would a good answer let you do?
            <AutoText minRows={1} value={goal} maxLength={4000} placeholder="Decide something, build something, explain it to someone…" onChange={(e) => setGoal(e.target.value)} />
          </label>
        </div>
      )}
      <div className="sch-row">
        <button className="sch-primary" disabled={!ready || busy} onClick={start}>
          {busy ? "Starting…" : research ? "Write the report" : "Start studying"}
        </button>
        <span className="sch-muted sch-small">{research ? "Takes several minutes, and carries on while you do something else. If your wording leans one way, it's put neutrally first." : "Claude sharpens the question first. It won't give you the answer yet."}</span>
      </div>
    </div>
  );
}
