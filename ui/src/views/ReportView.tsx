import { useMemo, useState } from "react";
import { useApi } from "../api";
import { CitedText, Cites, SourcePanel } from "../sources";
import type { Report, Source } from "../types";
import { ErrorNote, JobPanel, timeAgo } from "../ui";
import type { QCtx } from "./QuestionView";
import { SearchDetails } from "./SearchDetails";
import { SourceRow } from "./SourcesTab";

const CONFIDENCE: Record<Report["confidence"], { label: string; level: number }> = {
  high: { label: "High confidence", level: 3 },
  medium: { label: "Medium confidence", level: 2 },
  low: { label: "Low confidence", level: 1 },
  none: { label: "No good evidence", level: 0 },
};

/** The word carries the meaning; the bars only make it quick to spot. */
function Confidence({ value }: { value: Report["confidence"] }) {
  const c = CONFIDENCE[value];
  return (
    <span className={`sch-confidence sch-confidence-${value}`}>
      <span className="sch-bars" aria-hidden="true">
        {[1, 2, 3].map((n) => (
          <i key={n} className={n <= c.level ? "on" : ""} />
        ))}
      </span>
      {c.label}
    </span>
  );
}

const day = (iso: string) => new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
/** "2026-11-20" -> "20 Nov 2026"; a bare year stays a year. */
const published = (d: string) => (d.length === 10 ? day(d) : d);

/** A research report: the answer first, then what it rests on, in a fixed order. No study stages. */
export function ReportView({ ctx }: { ctx: QCtx }) {
  const api = useApi();
  const { d, shell, job } = ctx;
  const q = d.question;
  const r = q.report;
  const byLabel = useMemo(() => new Map(d.sources.filter((s) => s.label).map((s) => [s.label!, s])), [d.sources]);
  const [open, setOpen] = useState<Source | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const thisYear = Number((shell.status?.today ?? "2026").slice(0, 4));
  const running = !!job && (job.state === "queued" || job.state === "running");
  const run = (body: { update?: boolean; anyway?: boolean }) => ctx.startJob(api.runReport(q.id, body));

  const study = async () => {
    setBusy(true);
    try {
      const s = await api.studyReport(q.id);
      if (!d.study_id) await api.frame(s.question.id).catch(() => undefined); // the Frame tab offers it again if this fails
      shell.changed();
      shell.go("question", s.question.id);
    } catch (e) {
      setError(String((e as Error).message));
      setBusy(false);
    }
  };

  const panel = (
    <>
      {job && <JobPanel job={job} onEnd={ctx.reload} stoppable steps />}
      <ErrorNote error={error} onClose={() => setError(null)} />
    </>
  );

  if (!r) {
    return (
      <div className="sch-report">
        {panel}
        {!running && (
          <section className="sch-card sch-empty">
            <h2>No report yet</h2>
            <p>Scholar puts your question neutrally, searches research databases for both sides, and writes a short, cited report.</p>
            <button className="sch-primary" onClick={() => run({})}>
              Write the report
            </button>
          </section>
        )}
      </div>
    );
  }

  const syn = q.synthesis;
  const found = q.research;
  const cited = (text: string) => <CitedText text={text} sources={byLabel} onOpen={setOpen} />;
  const cites = (ids: string[]) => <Cites ids={ids} sources={byLabel} onOpen={setOpen} />;
  const used = d.sources.filter((s) => r.used.includes(s.label!));
  const unused = d.sources.filter((s) => !r.used.includes(s.label!));
  const read = used.filter((s) => s.reading);
  const full = read.filter((s) => s.reading!.level === "full").length;
  const checks = r.checks;
  const usage = r.usage;
  const tokens = usage ? usage.input_tokens + usage.output_tokens : 0;
  const reworded = r.question.trim().toLowerCase() !== r.asked.trim().toLowerCase();
  const ch = r.changes;

  return (
    <div className="sch-report">
      {reworded && (
        <p className="sch-reworded">
          <span className="sch-muted">You asked:</span> “{r.asked}”
          {r.leading && <span className="sch-muted"> That leans towards an answer. {r.leading_why} The neutral question above was researched instead.</span>}
        </p>
      )}
      <div className="sch-row sch-report-bar">
        {r.searched && (
          <button disabled={running} onClick={() => run({ update: true })}>
            Update
          </button>
        )}
        {syn && (
          <button disabled={busy || running} onClick={study}>
            {d.study_id ? "Open your study" : "Study this"}
          </button>
        )}
        <span className="sch-muted sch-small">
          Written {timeAgo(r.at)}
          {r.checked_at !== r.at && `, checked ${timeAgo(r.checked_at)}: nothing new`}
        </span>
      </div>
      {panel}

      {ch && (
        <section className="sch-card sch-changes">
          <h2>New since {day(ch.since)}</h2>
          <ul className="sch-plain-list">
            {ch.alerts.map((a, i) => (
              <li key={`a${i}`}>
                <span className="sch-badge sch-flag sch-flag-danger">⚠ Now: {a.reason}</span> <s>{a.title}</s>
              </li>
            ))}
            {ch.sources.map((x) => {
              const s = byLabel.get(x);
              return s ? (
                <li key={x}>
                  {cites([x])} {s.title} <span className="sch-muted">({s.year ?? "no year"})</span>
                </li>
              ) : null;
            })}
          </ul>
          {ch.also_found > 0 && <p className="sch-muted sch-small">{ch.also_found} more turned up but ranked too low to read.</p>}
          <details>
            <summary className="sch-small">What it said last time ({CONFIDENCE[ch.before.confidence].label.toLowerCase()})</summary>
            <p className="sch-small sch-mt">{ch.before.answer.replace(/\s*\[S\d+(?:\s*,\s*S\d+)*\]/g, "")}</p>
          </details>
        </section>
      )}

      <section className="sch-card sch-short-answer" aria-labelledby="sch-r-answer">
        <h2 id="sch-r-answer">Short answer</h2>
        <p className="sch-answer-text">{cited(r.answer)}</p>
        {r.searched && <Confidence value={r.confidence} />}
        {r.reason && <p className="sch-report-text">{cited(r.reason)}</p>}
        {r.limits.length > 0 && (
          <>
            <h4>{r.claimed !== r.confidence ? `Claude said ${r.claimed}. Scholar lowered it because` : "What holds it back"}</h4>
            <ul className="sch-tight">
              {r.limits.map((x) => (
                <li key={x.code}>{cited(x.text)}</li>
              ))}
            </ul>
          </>
        )}
        {r.coverage !== "covered" && r.coverage_note && (
          <div className="sch-banner sch-mt">
            <span>
              <strong>{r.coverage === "partly" ? "Research covers only part of this." : "Where to look instead."}</strong> {r.coverage_note}
            </span>
          </div>
        )}
        {!r.searched && (
          <button className="sch-mt" disabled={running} onClick={() => run({ anyway: true })}>
            Search research papers anyway
          </button>
        )}
        {found && (
          <p className="sch-facts sch-muted sch-small">
            {full ? `Read in full: ${full} of the ${read.length} sources used` : "Based on abstracts, not full papers"}
            {r.newest && <> · newest source {published(r.newest.date)} {cites([r.newest.label])}</>}
          </p>
        )}
      </section>

      {syn && (
        <>
          <section className="sch-card">
            <h2>What the evidence shows</h2>
            {syn.findings.length ? (
              <ul className="sch-findings">
                {syn.findings.map((f, i) => (
                  <li key={i}>
                    <div className="sch-finding-head">
                      <span className={`sch-strength sch-strength-${f.strength}`}>{f.strength}</span>
                      <span className="sch-grow">
                        {cited(f.claim)} {cites(f.sources)}
                      </span>
                    </div>
                    {f.caveat && <div className="sch-muted sch-small sch-caveat">{cited(f.caveat)}</div>}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="sch-muted">Nothing the sources could support.</p>
            )}
          </section>

          <section className="sch-card">
            <h2>Where studies disagree</h2>
            {syn.disagreements.map((x, i) => (
              <div key={i} className="sch-disagree">
                <h3>{cited(x.point)}</h3>
                <div className="sch-sides">
                  {x.sides.map((side, k) => (
                    <div key={k} className="sch-side">
                      {cited(side.position)} {cites(side.sources)}
                    </div>
                  ))}
                </div>
                <p className="sch-muted sch-small">{cited(x.why)}</p>
              </div>
            ))}
            <h4>The strongest case against</h4>
            {syn.opposing_view ? (
              <div className="sch-opposing">
                <p>
                  <strong>{cited(syn.opposing_view.position)}</strong> {cites(syn.opposing_view.sources)}
                </p>
                <p className="sch-muted sch-small">{cited(syn.opposing_view.why_it_matters)}</p>
              </div>
            ) : (
              <p className="sch-muted">None of these sources makes one, though a search looked for it.</p>
            )}
          </section>

          <section className="sch-card">
            <h2>What isn't known</h2>
            <ul className="sch-tight">
              {syn.gaps.map((g, i) => (
                <li key={i}>{cited(g)}</li>
              ))}
            </ul>
          </section>

          {r.would_change.length > 0 && (
            <section className="sch-card">
              <h2>What would change the answer</h2>
              <ul className="sch-tight">
                {r.would_change.map((g, i) => (
                  <li key={i}>{cited(g)}</li>
                ))}
              </ul>
            </section>
          )}

          <section className="sch-card">
            <h2>Sources</h2>
            {r.lines.length > 0 && (
              <ul className="sch-tight sch-small">
                {r.lines.map((g, i) => (
                  <li key={i}>
                    {cites(g.sources)} count as one line of evidence: {g.why}.
                  </li>
                ))}
              </ul>
            )}
            <ul className="sch-src-list">
              {used.map((s) => (
                <SourceRow key={s.id} s={s} thisYear={thisYear} onOpen={setOpen} funding />
              ))}
            </ul>
            {unused.length > 0 && (
              <details className="sch-mt">
                <summary>Read but not used ({unused.length})</summary>
                <ul className="sch-src-list">
                  {unused.map((s) => (
                    <SourceRow key={s.id} s={s} thisYear={thisYear} onOpen={setOpen} funding />
                  ))}
                </ul>
              </details>
            )}
          </section>
        </>
      )}

      {found && (
        <section className="sch-card">
          <h2>How it was searched</h2>
          <p>
            {found.total_found} found, {found.shortlisted} read, {r.used.length} used. {Math.max(0, found.total_found - found.shortlisted - found.excluded.length)} ranked too low to read and{" "}
            {found.excluded.length} left out as retracted or from a suspect journal.
          </p>
          {checks && (
            <>
              <p>
                Then each of the {checks.checked} claims was checked against the passages it cites: {checks.supported} held up, {checks.reworded} {checks.reworded === 1 ? "was" : "were"} reworded and{" "}
                {checks.removed} removed.
              </p>
              {checks.changes.length > 0 && (
                <details>
                  <summary>What the check changed ({checks.changes.length})</summary>
                  <ul className="sch-plain-list sch-small sch-mt sch-check-list">
                    {checks.changes.map((x, i) => (
                      <li key={i}>
                        <span className="sch-badge">{x.action === "removed" ? "Removed" : "Reworded"}</span> {x.action === "removed" ? <s>{x.was}</s> : x.was} {cites(x.sources)}
                        {x.now && (
                          <div>
                            <span className="sch-muted">Now:</span> {x.now}
                          </div>
                        )}
                        {x.why && <div className="sch-muted">{x.why}</div>}
                      </li>
                    ))}
                  </ul>
                </details>
              )}
            </>
          )}
          <SearchDetails rep={found} dropped={syn?.dropped_citations} />
        </section>
      )}
      {usage && (
        <p className="sch-muted sch-small">
          This report used {usage.calls} Claude call{usage.calls === 1 ? "" : "s"}
          {tokens > 0 && ` and ${tokens.toLocaleString("en-GB")} tokens (${usage.input_tokens.toLocaleString("en-GB")} in, ${usage.output_tokens.toLocaleString("en-GB")} out)`}.
        </p>
      )}
      {open && <SourcePanel s={open} thisYear={thisYear} onClose={() => setOpen(null)} />}
    </div>
  );
}
