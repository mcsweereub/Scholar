import { useEffect, useState } from "react";
import { useApi, type MomentumLog } from "../api";
import type { Shell } from "../App";
import type { Day, StudyPlan, Topic } from "../types";

const DAYS: { v: Day; label: string }[] = [
  { v: "mon", label: "Mon" },
  { v: "tue", label: "Tue" },
  { v: "wed", label: "Wed" },
  { v: "thu", label: "Thu" },
  { v: "fri", label: "Fri" },
  { v: "sat", label: "Sat" },
  { v: "sun", label: "Sun" },
];

type Draft = Pick<StudyPlan, "when" | "where" | "minutes" | "days">;
const EMPTY: Draft = { when: "", where: "", minutes: 20, days: ["mon", "tue", "wed", "thu", "fri"] };

function daysText(days: Day[]): string {
  if (days.length === 7) return "every day";
  if (days.join() === "mon,tue,wed,thu,fri") return "on weekdays";
  if (days.join() === "sat,sun") return "at weekends";
  return "on " + DAYS.filter((d) => days.includes(d.v)).map((d) => d.label).join(", ");
}

/** A topic's study plan (when, where, how long, which days) and, if you use it, its habit in Momentum. */
export function PlanCard({ shell, topic, onError }: { shell: Shell; topic: Topic; onError: (e: string) => void }) {
  const api = useApi();
  const plan = topic.plan;
  const [draft, setDraft] = useState<Draft | null>(null);
  const [minutes, setMinutes] = useState(plan?.minutes ?? 20);
  const [busy, setBusy] = useState(false);
  const [logged, setLogged] = useState<MomentumLog | null>(null);
  const momentum = !!shell.status?.settings?.momentum_dir;

  useEffect(() => setMinutes(topic.plan?.minutes ?? 20), [topic.plan?.minutes]);

  async function run(work: () => Promise<unknown>) {
    setBusy(true);
    try {
      await work();
      shell.changed();
    } catch (e) {
      onError(String((e as Error).message));
    } finally {
      setBusy(false);
    }
  }

  const save = () =>
    run(async () => {
      await api.savePlan(topic.id, { ...draft!, when: draft!.when.trim(), where: draft!.where.trim() });
      setDraft(null);
    });

  if (draft) {
    const toggle = (d: Day) => setDraft({ ...draft, days: draft.days.includes(d) ? draft.days.filter((x) => x !== d) : DAYS.map((x) => x.v).filter((x) => x === d || draft.days.includes(x)) });
    return (
      <section className="sch-card">
        <h2>Study plan</h2>
        <div className="sch-reflect">
          <label>
            When
            <input value={draft.when} maxLength={120} placeholder="After my morning coffee" onChange={(e) => setDraft({ ...draft, when: e.target.value })} />
          </label>
          <label>
            Where
            <input value={draft.where} maxLength={120} placeholder="At the kitchen table" onChange={(e) => setDraft({ ...draft, where: e.target.value })} />
          </label>
          <label>
            Minutes each time
            <input type="number" min={5} max={240} step={5} value={draft.minutes} onChange={(e) => setDraft({ ...draft, minutes: Number(e.target.value) })} />
          </label>
        </div>
        <div className="sch-chips" role="group" aria-label="Days">
          {DAYS.map((d) => (
            <button key={d.v} className={`sch-chip ${draft.days.includes(d.v) ? "on" : ""}`} aria-pressed={draft.days.includes(d.v)} onClick={() => toggle(d.v)}>
              {d.label}
            </button>
          ))}
        </div>
        <div className="sch-row sch-mt">
          <button className="sch-primary" disabled={busy || draft.days.length === 0 || !(draft.minutes >= 5 && draft.minutes <= 240)} onClick={save}>
            Save plan
          </button>
          <button className="sch-quiet" onClick={() => setDraft(null)}>
            Cancel
          </button>
        </div>
      </section>
    );
  }

  return (
    <section className="sch-card">
      <h2>Study plan</h2>
      {!plan ? (
        <>
          <p className="sch-muted sch-small">Decide when and where you'll study this, and for how long. A plan made in advance ("after lunch, at my desk") is far easier to keep than a good intention.</p>
          <button onClick={() => setDraft(EMPTY)}>Make a plan</button>
        </>
      ) : (
        <>
          <p>
            {plan.minutes} min {daysText(plan.days)}
            {plan.when && <>, {plan.when}</>}
            {plan.where && <>, {plan.where}</>}.
          </p>
          <div className="sch-row">
            <button className="sch-small" onClick={() => setDraft({ when: plan.when, where: plan.where, minutes: plan.minutes, days: plan.days })}>
              Change plan
            </button>
          </div>
          <h3 className="sch-mt">Momentum</h3>
          {!momentum ? (
            <p className="sch-muted sch-small">
              Track it as a habit in Momentum: set Momentum's folder in{" "}
              <button className="sch-link" onClick={() => shell.go("settings")}>
                Settings
              </button>
              .
            </p>
          ) : !plan.habit_id ? (
            <>
              <p className="sch-muted sch-small">Creates a habit “Study {topic.name}” in Momentum with this plan's minutes and days, through Momentum's own command line.</p>
              <button disabled={busy} onClick={() => run(() => api.planHabit(topic.id))}>
                {busy ? "Creating…" : "Create the habit in Momentum"}
              </button>
            </>
          ) : (
            <>
              <p className="sch-small">
                Habit: <strong>{plan.habit_name}</strong> <span className="sch-muted">(#{plan.habit_id})</span>
                {shell.status?.settings?.momentum_auto && <span className="sch-muted"> · finished exercises are logged to it</span>}
              </p>
              <div className="sch-row">
                <input type="number" min={1} max={600} value={minutes} aria-label="Minutes studied" style={{ width: 80 }} onChange={(e) => setMinutes(Number(e.target.value))} />
                <span className="sch-muted sch-small">min</span>
                <button
                  className="sch-small"
                  disabled={busy || !(minutes >= 1 && minutes <= 600)}
                  onClick={() => run(async () => setLogged((await api.planLog(topic.id, minutes)).logged))}
                >
                  Log to Momentum
                </button>
                <button className="sch-quiet sch-small" title="Forget the link: the habit and its history stay in Momentum" onClick={() => run(() => api.unlinkHabit(topic.id))}>
                  Unlink
                </button>
              </div>
              {logged && (
                <p className="sch-muted sch-small">
                  Logged {logged.minutes} min{logged.progress && <>: {logged.progress}</>}
                  {logged.streak ? <> · streak {logged.streak}</> : null}.
                </p>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}
