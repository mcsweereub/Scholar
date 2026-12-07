import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useApi } from "./api";
import type { Status, Topic } from "./types";
import { HomeView } from "./views/HomeView";
import { LibraryView } from "./views/LibraryView";
import { QuestionView } from "./views/QuestionView";
import { ReviewView } from "./views/ReviewView";
import { SettingsView } from "./views/SettingsView";
import { TopicView } from "./views/TopicView";

export type View = "home" | "topic" | "question" | "review" | "library" | "settings";

/** Shared across views. `version` bumps whenever data changes (here, or when a background job
 *  finishes, noticed by polling the backend), so every view reloads. */
export interface Shell {
  status: Status | null;
  version: number;
  changed: () => void;
  go: (view: View, id?: number) => void;
  topics: Topic[];
  navigate?: (appId: string, path: string) => void;
}

const POLL_MS = 3000;

function parseView(v?: string): { view: View; id: number | null; tab?: string } {
  const m = /^(topic|question):(\d+)(?::(\w+))?$/.exec(v ?? "");
  if (m) return { view: m[1] as View, id: Number(m[2]), tab: m[3] };
  return { view: v === "settings" || v === "library" || v === "review" ? v : "home", id: null };
}

export function App({ navigate, initialView }: { navigate?: (appId: string, path: string) => void; initialView?: string }) {
  const api = useApi();
  const initial = useMemo(() => parseView(initialView), [initialView]);
  const [view, setView] = useState<View>(initial.view);
  const [id, setId] = useState<number | null>(initial.id);
  const [status, setStatus] = useState<Status | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const [topics, setTopics] = useState<Topic[]>([]);
  const rev = useRef<number | null>(null);
  const active = useRef<string>("");

  const changed = useCallback(() => {
    api.status().then((s) => {
      rev.current = s.revision;
      setStatus(s);
    }, () => undefined);
    setVersion((v) => v + 1);
  }, [api]);

  useEffect(() => {
    let alive = true;
    const poll = () =>
      api.status().then(
        (s) => {
          if (!alive) return;
          setError(null);
          setStatus(s);
          const ids = s.jobs.map((j) => j.id).sort().join(",");
          if ((rev.current !== null && s.revision !== rev.current) || (active.current && ids !== active.current)) setVersion((v) => v + 1);
          rev.current = s.revision;
          active.current = ids;
        },
        (e) => alive && setError(String(e?.message ?? e)),
      );
    poll();
    const t = window.setInterval(() => document.visibilityState !== "hidden" && poll(), POLL_MS);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, [api]);

  useEffect(() => {
    api.topics().then((r) => setTopics(r.topics), () => undefined);
  }, [api, version]);

  const shell: Shell = useMemo(
    () => ({
      status,
      version,
      changed,
      go: (v, newId) => {
        setId(newId ?? null);
        setView(v);
      },
      topics,
      navigate,
    }),
    [status, version, changed, topics, navigate],
  );

  const jobs = status?.jobs ?? [];

  return (
    <div className="sch-shell">
      <nav className="sch-nav" aria-label="Scholar">
        <div className="sch-brand">
          <span className="sch-logo" aria-hidden="true">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round">
              <path d="M22 10L12 5L2 10l10 5l10-5z" />
              <path d="M6 12v5c3 2 9 2 12 0v-5" />
            </svg>
          </span>
          Scholar
        </div>
        <button className="sch-primary sch-nav-new" onClick={() => shell.go("home")}>
          + New question
        </button>
        <div className="sch-nav-group">
          <button className={view === "home" ? "on" : ""} aria-current={view === "home" ? "page" : undefined} onClick={() => shell.go("home")}>
            Today
          </button>
          <button className={view === "review" ? "on" : ""} aria-current={view === "review" ? "page" : undefined} onClick={() => shell.go("review")}>
            Review
            {status && status.counts.cards.due > 0 ? <span className="sch-count sch-push">{status.counts.cards.due}</span> : null}
          </button>
        </div>
        {topics.length > 0 && <div className="sch-nav-section">Topics</div>}
        <ul className="sch-nav-list" aria-label="Topics">
          {topics.map((t) => (
            <li key={t.id}>
              <button className={view === "topic" && id === t.id ? "on" : ""} onClick={() => shell.go("topic", t.id)} title={t.name}>
                <span className="sch-nav-name">{t.name}</span>
                <span className="sch-nav-n">{t.questions ?? 0}</span>
              </button>
            </li>
          ))}
        </ul>
        <div className="sch-nav-group sch-mt">
          <button className={view === "library" ? "on" : ""} onClick={() => shell.go("library")}>
            Library
            {status ? <span className="sch-nav-n">{status.counts.sources}</span> : null}
          </button>
        </div>
        <div className="sch-nav-group">
          <button className={view === "settings" ? "on" : ""} onClick={() => shell.go("settings")}>
            Settings
          </button>
        </div>
        <div className="sch-nav-foot">
          {jobs.length > 0 && (
            <div className="sch-nav-jobs" role="status">
              {jobs.map((j) => (
                <button key={j.id} className="sch-link-plain" onClick={() => j.question_id && shell.go("question", j.question_id)}>
                  <span className="sch-spinner" aria-hidden="true" /> {j.label}
                </button>
              ))}
            </div>
          )}
          {status && (
            <span className="sch-muted" title={status.hub_model ? "Model set in MyHub for this module" : "Model from Scholar's settings"}>
              Claude: {status.model.replace(/^claude-/, "")}
            </span>
          )}
        </div>
      </nav>
      <main className="sch-main">
        {error && <div className="sch-banner sch-banner-error">Can't reach the Scholar backend: {error}</div>}
        {!status ? null : (
          <>
            {view === "home" && <HomeView shell={shell} />}
            {view === "topic" && id != null && <TopicView key={id} shell={shell} topicId={id} />}
            {view === "question" && id != null && <QuestionView key={id} shell={shell} questionId={id} initialTab={initial.view === "question" && initial.id === id ? initial.tab : undefined} />}
            {view === "review" && <ReviewView shell={shell} />}
            {view === "library" && <LibraryView shell={shell} />}
            {view === "settings" && <SettingsView shell={shell} />}
          </>
        )}
      </main>
    </div>
  );
}
