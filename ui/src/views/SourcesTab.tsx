import { useMemo, useState } from "react";
import { useApi } from "../api";
import { Cites, CitedText, citesPerYear, ExtLink, Flags, SourcePanel, TIER_HINT, TIER_LABEL, TierBadge } from "../sources";
import type { Source, Synthesis } from "../types";
import { ErrorNote, JobPanel, timeAgo } from "../ui";
import type { QCtx } from "./QuestionView";

const CONSENSUS: Record<Synthesis["consensus"], { label: string; hint: string }> = {
  strong: { label: "Strong agreement", hint: "Good-quality sources broadly agree." },
  moderate: { label: "Moderate agreement", hint: "Some good evidence points the same way, with gaps." },
  mixed: { label: "Mixed evidence", hint: "Good sources disagree: the answer may depend on details." },
  weak: { label: "Weak evidence", hint: "Little or low-quality evidence: hold any conclusion loosely." },
  none: { label: "No direct evidence found", hint: "The sources found don't really answer this." },
};

const ROLE: Record<string, string> = { start_here: "Start here", core: "Core", opposing: "The other side", practical: "Practical", background: "Background" };
const ANGLE: Record<string, string> = { core: "Plain", technical: "Technical", contrasting: "Looking for the other side", review: "Reviews" };
const PROVIDERS: Record<string, string> = { openalex: "OpenAlex", europepmc: "Europe PMC", semanticscholar: "Semantic Scholar", arxiv: "arXiv", web: "Web (Tavily)", crossref: "Crossref (retractions)", wikipedia: "Wikipedia" };

export function SourcesTab({ ctx }: { ctx: QCtx }) {
  const api = useApi();
  const q = ctx.d.question;
  const sources = ctx.d.sources;
  const byLabel = useMemo(() => new Map(sources.filter((s) => s.label).map((s) => [s.label!, s])), [sources]);
  const [open, setOpen] = useState<Source | null>(null);
  const [error, setError] = useState<string | null>(null);
  const thisYear = Number((ctx.shell.status?.today ?? "2026").slice(0, 4));
  const running = !!ctx.job && (ctx.job.state === "queued" || ctx.job.state === "running") && ctx.job.kind === "research";
  const syn = q.synthesis;
  const rep = q.research;

  const search = (skip = false) => {
    setError(null);
    ctx.startJob(api.research(q.id, skip));
  };

  if (!q.predicted_at && !syn) {
    return (
      <section className="sch-card sch-empty">
        <h2>Predict first</h2>
        <p>Once you've seen the evidence you can't un-see it. Lock in a guess, even a rough one, so you can find out how much you already knew.</p>
        <div className="sch-row">
          <button className="sch-primary" onClick={() => ctx.goTab("predict")}>
            Go to Predict
          </button>
          <button className="sch-quiet" disabled={running} onClick={() => search(true)}>
            Search without predicting
          </button>
        </div>
      </section>
    );
  }

  const header = ctx.job && ctx.job.kind === "research" && <JobPanel job={ctx.job} onEnd={ctx.reload} />;

  if (!syn) {
    return (
      <>
        {header}
        <ErrorNote error={error} onClose={() => setError(null)} />
        <section className="sch-card sch-empty">
          <h2>Find the evidence</h2>
          <p>Here's how Scholar finds sources you can trust:</p>
          <ol className="sch-tight">
            <li>Claude plans 4–6 searches, including at least one that deliberately looks for evidence <em>against</em> the obvious answer, and one for systematic reviews.</li>
            <li>Scholar searches research databases (OpenAlex, Europe PMC, plus arXiv or Semantic Scholar where they fit) and checks every shortlisted paper for retractions and corrections.</li>
            <li>Claude reads only the abstracts found and says what they show. Every claim cites a source, and any citation that doesn't match a real result is removed.</li>
          </ol>
          <p className="sch-small">Each source shows how strong its kind of evidence is, its warnings (retracted, not peer-reviewed, company funding), and its citations.</p>
          <button className="sch-primary" disabled={running} onClick={() => search()}>
            {running ? "Searching…" : "Find sources"}
          </button>
          <p className="sch-muted sch-small sch-mt">Takes about one to three minutes.</p>
        </section>
      </>
    );
  }

  const c = CONSENSUS[syn.consensus];
  const reading = syn.reading_list.map((r) => ({ ...r, s: byLabel.get(r.source) })).filter((r) => r.s);
  const others = sources.filter((s) => !syn.reading_list.some((r) => r.source === s.label));

  return (
    <>
      {header}
      <ErrorNote error={error} onClose={() => setError(null)} />
      <div className="sch-grid-2">
        <div>
          <section className="sch-card">
            <div className="sch-row sch-label-row">
              <h2>What the evidence says</h2>
              <span className={`sch-badge sch-consensus sch-consensus-${syn.consensus}`} title={c.hint}>
                {c.label}
              </span>
            </div>
            <p className="sch-synth">
              <CitedText text={syn.summary} sources={byLabel} onOpen={setOpen} />
            </p>
            <p className="sch-muted sch-small">{c.hint}</p>
            {syn.claims_vs_evidence && (
              <div className="sch-banner sch-banner-info">
                <span>
                  <strong>Popular belief vs evidence:</strong> {syn.claims_vs_evidence}
                </span>
              </div>
            )}
          </section>

          <section className="sch-card">
            <h2>Findings</h2>
            <ul className="sch-findings">
              {syn.findings.map((f, i) => (
                <li key={i}>
                  <div className="sch-finding-head">
                    <span className={`sch-strength sch-strength-${f.strength}`} title={`${f.strength} evidence`}>
                      {f.strength}
                    </span>
                    <span className="sch-grow">{f.claim}</span>
                    <Cites ids={f.sources} sources={byLabel} onOpen={setOpen} />
                  </div>
                  {f.caveat && <div className="sch-muted sch-small sch-caveat">{f.caveat}</div>}
                </li>
              ))}
            </ul>
          </section>

          {(syn.disagreements.length > 0 || syn.opposing_view) && (
            <section className="sch-card">
              <h2>The other side</h2>
              {syn.opposing_view && (
                <div className="sch-opposing">
                  <p>
                    <strong>{syn.opposing_view.position}</strong> <Cites ids={syn.opposing_view.sources} sources={byLabel} onOpen={setOpen} />
                  </p>
                  <p className="sch-muted sch-small">{syn.opposing_view.why_it_matters}</p>
                </div>
              )}
              {syn.disagreements.map((d, i) => (
                <div key={i} className="sch-disagree">
                  <h3>{d.point}</h3>
                  <div className="sch-sides">
                    {d.sides.map((side, k) => (
                      <div key={k} className="sch-side">
                        {side.position} <Cites ids={side.sources} sources={byLabel} onOpen={setOpen} />
                      </div>
                    ))}
                  </div>
                  <p className="sch-muted sch-small">{d.why}</p>
                </div>
              ))}
            </section>
          )}

          {syn.gaps.length > 0 && (
            <section className="sch-card">
              <h2>What these sources don't tell you</h2>
              <ul className="sch-tight">
                {syn.gaps.map((g, i) => (
                  <li key={i}>{g}</li>
                ))}
              </ul>
            </section>
          )}

          <section className="sch-card sch-next">
            <h2>Put it to work</h2>
            <p className="sch-small">Reading is the start. Turn these findings into something you do, and check what happens.</p>
            <button className="sch-primary" onClick={() => ctx.goTab("do")}>
              {ctx.d.exercises.length ? `Your exercises (${ctx.d.exercises.length})` : "Design exercises"}
            </button>
          </section>

          <section className="sch-card">
            <h2>Other sources found</h2>
            <p className="sch-muted sch-small">Shortlisted and read by Claude, but not on your reading list.</p>
            <ul className="sch-src-list">
              {others.map((s) => (
                <SourceRow key={s.id} s={s} thisYear={thisYear} onOpen={setOpen} />
              ))}
            </ul>
          </section>
        </div>

        <div>
          <section className="sch-card sch-reading">
            <h2>Your reading list</h2>
            <p className="sch-muted sch-small">Go deep on a few rather than skimming many. Start with the first.</p>
            <ol className="sch-reading-list">
              {reading.map((r) => (
                <li key={r.source} className={r.role === "start_here" ? "start" : ""}>
                  <div className="sch-row sch-label-row">
                    <span className={`sch-role sch-role-${r.role}`}>{ROLE[r.role] ?? r.role}</span>
                    <span className="sch-muted sch-small">~{r.minutes} min</span>
                  </div>
                  <button className="sch-link-plain sch-reading-title" onClick={() => setOpen(r.s!)}>
                    <span className="sch-cite-inline">{r.source}</span> {r.s!.title}
                  </button>
                  <div className="sch-muted sch-small">{[r.s!.venue, r.s!.year].filter(Boolean).join(" · ")}</div>
                  <div className="sch-badges">
                    <TierBadge s={r.s!} />
                    <Flags s={r.s!} />
                  </div>
                  <p className="sch-small">{r.why}</p>
                  <div className="sch-row">
                    {r.s!.oa_url ? (
                      <ExtLink className="sch-small" href={r.s!.oa_url}>
                        Free full text ↗
                      </ExtLink>
                    ) : (
                      <ExtLink className="sch-small" href={r.s!.url}>
                        Publisher page ↗
                      </ExtLink>
                    )}
                  </div>
                </li>
              ))}
            </ol>
          </section>

          {rep?.overview && (
            <section className="sch-card">
              <h2>Background</h2>
              <p className="sch-small">{rep.overview.extract}</p>
              <p className="sch-muted sch-small">
                From Wikipedia's “{rep.overview.title}”: for orientation only, not used as evidence.{" "}
                <ExtLink href={rep.overview.url}>Read ↗</ExtLink>
              </p>
            </section>
          )}

          {rep && (
            <section className="sch-card">
              <details>
                <summary>
                  <strong>How these were found</strong>{" "}
                  <span className="sch-muted sch-small">
                    {rep.total_found} found, {rep.shortlisted} read · {timeAgo(rep.searched_at)}
                  </span>
                </summary>
                <h4>Searches</h4>
                <ul className="sch-plain-list sch-small">
                  {rep.queries.map((x, i) => (
                    <li key={i}>
                      <span className={`sch-badge sch-angle-${x.angle}`}>{ANGLE[x.angle] ?? x.angle}</span> {x.text}
                    </li>
                  ))}
                </ul>
                <h4>Databases</h4>
                <table className="sch-table">
                  <tbody>
                    {Object.entries(rep.providers).map(([k, p]) => (
                      <tr key={k}>
                        <td>{PROVIDERS[k] ?? k}</td>
                        <td>
                          {p.status === "ok" ? (k === "crossref" ? `${p.found} checked` : `${p.found} results`) : p.status}
                          {p.note && <span className="sch-muted"> · {p.note}</span>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {rep.excluded.length > 0 && (
                  <>
                    <h4>Left out</h4>
                    <ul className="sch-plain-list sch-small">
                      {rep.excluded.map((e, i) => (
                        <li key={i}>
                          <span className="sch-badge sch-flag sch-flag-danger">{e.reason}</span> <s>{e.title}</s>
                        </li>
                      ))}
                    </ul>
                  </>
                )}
                {!!syn.dropped_citations && (
                  <p className="sch-small sch-mt">
                    {syn.dropped_citations} citation{syn.dropped_citations === 1 ? "" : "s"} from Claude didn't match a source found and {syn.dropped_citations === 1 ? "was" : "were"} removed.
                  </p>
                )}
                <h4>Evidence types</h4>
                <ul className="sch-plain-list sch-small">
                  {(["synthesis", "guideline", "trial", "observational", "review", "preprint"] as const).map((t) => (
                    <li key={t}>
                      <strong>{TIER_LABEL[t]}:</strong> <span className="sch-muted">{TIER_HINT[t]}</span>
                    </li>
                  ))}
                  <li className="sch-muted">* = design classified by Claude from the abstract, because the record didn't say.</li>
                </ul>
              </details>
              <div className="sch-row sch-mt">
                <button className="sch-small" disabled={running} onClick={() => search()}>
                  {running ? "Searching…" : "Search again"}
                </button>
                <span className="sch-muted sch-small">Results are cached for a week; Settings can clear them.</span>
              </div>
            </section>
          )}
        </div>
      </div>
      {open && <SourcePanel s={open} thisYear={thisYear} onClose={() => setOpen(null)} />}
    </>
  );
}

export function SourceRow({ s, thisYear, onOpen }: { s: Source; thisYear: number; onOpen: (s: Source) => void }) {
  return (
    <li className="sch-src">
      <button className="sch-link-plain sch-src-main" onClick={() => onOpen(s)}>
        {s.label && <span className="sch-cite-inline">{s.label}</span>}
        <span className="sch-grow">
          <strong>{s.title}</strong>
          <span className="sch-muted sch-small">
            {[s.authors, s.venue, s.year].filter(Boolean).join(" · ")}
            {s.cited_by != null ? ` · ${citesPerYear(s, thisYear)}` : ""}
          </span>
        </span>
      </button>
      <div className="sch-badges">
        <TierBadge s={s} />
        <Flags s={s} />
        {s.appraisal?.who && <span className="sch-muted sch-small">{s.appraisal.who}</span>}
      </div>
    </li>
  );
}
