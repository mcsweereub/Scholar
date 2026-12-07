import { useEffect, useState } from "react";
import { useApi } from "../api";
import type { Shell } from "../App";
import { SourcePanel, TIER_LABEL, TIERS } from "../sources";
import type { Source } from "../types";
import { ErrorNote, PageHead } from "../ui";
import { SourceRow } from "./SourcesTab";

/** Every source any of your questions uses, with which questions use it. */
export function LibraryView({ shell }: { shell: Shell }) {
  const api = useApi();
  const [topic, setTopic] = useState<number | "">("");
  const [tier, setTier] = useState("");
  const [text, setText] = useState("");
  const [sources, setSources] = useState<Source[] | null>(null);
  const [open, setOpen] = useState<Source | null>(null);
  const [usedBy, setUsedBy] = useState<{ id: number; title: string; topic_name: string; label: string }[]>([]);
  const [error, setError] = useState<string | null>(null);
  const thisYear = Number((shell.status?.today ?? "2026").slice(0, 4));

  useEffect(() => {
    const t = window.setTimeout(() => {
      api.library({ topic_id: topic === "" ? undefined : topic, tier: tier || undefined, q: text || undefined }).then(
        (r) => setSources(r.sources),
        (e) => setError(String(e.message)),
      );
    }, 200);
    return () => window.clearTimeout(t);
  }, [api, topic, tier, text, shell.version]);

  useEffect(() => {
    if (!open) return;
    api.source(open.id).then((r) => setUsedBy(r.questions), () => setUsedBy([]));
  }, [api, open]);

  return (
    <>
      <PageHead title="Library" sub="Every source your questions have used. Open one to see its abstract, evidence type and warnings." />
      <ErrorNote error={error} onClose={() => setError(null)} />
      <div className="sch-filters">
        <input className="sch-search" placeholder="Search titles, authors, journals" value={text} maxLength={100} onChange={(e) => setText(e.target.value)} />
        <select value={topic} onChange={(e) => setTopic(e.target.value === "" ? "" : Number(e.target.value))} aria-label="Topic">
          <option value="">All topics</option>
          {shell.topics.map((t) => (
            <option key={t.id} value={t.id}>
              {t.name}
            </option>
          ))}
        </select>
        <select value={tier} onChange={(e) => setTier(e.target.value)} aria-label="Evidence type">
          <option value="">All evidence types</option>
          {TIERS.map((t) => (
            <option key={t} value={t}>
              {TIER_LABEL[t]}
            </option>
          ))}
        </select>
        {sources && <span className="sch-muted sch-small">{sources.length} sources</span>}
      </div>
      <section className="sch-card">
        {sources && sources.length === 0 ? (
          <p className="sch-muted">{text || tier || topic !== "" ? "Nothing matches." : "No sources yet. Find sources for a question and they'll collect here."}</p>
        ) : (
          <ul className="sch-src-list">
            {(sources ?? []).map((s) => (
              <SourceRow key={s.id} s={{ ...s, label: undefined }} thisYear={thisYear} onOpen={setOpen} />
            ))}
          </ul>
        )}
      </section>
      {open && (
        <SourcePanel
          s={open}
          thisYear={thisYear}
          onClose={() => setOpen(null)}
          extra={
            usedBy.length > 0 && (
              <>
                <h4>Used by</h4>
                <ul className="sch-plain-list">
                  {usedBy.map((q) => (
                    <li key={q.id}>
                      <button className="sch-link" onClick={() => shell.go("question", q.id)}>
                        {q.title || "Question"}
                      </button>{" "}
                      <span className="sch-muted sch-small">
                        {q.topic_name} · as {q.label}
                      </span>
                    </li>
                  ))}
                </ul>
              </>
            )
          }
        />
      )}
    </>
  );
}
