import { Fragment, useEffect, type ReactNode } from "react";
import { safeUrl } from "./safe-url";
import type { Source, Tier } from "./types";

export const TIER_LABEL: Record<Tier, string> = {
  synthesis: "Systematic review",
  guideline: "Guideline",
  trial: "Trial",
  observational: "Observational study",
  review: "Review",
  case: "Case report",
  opinion: "Opinion",
  preprint: "Preprint",
  web: "Web page",
  unknown: "Design not stated",
};

/** What each tier means, for the tooltip and the legend. */
export const TIER_HINT: Record<Tier, string> = {
  synthesis: "Pools many studies: usually the strongest evidence",
  guideline: "Expert recommendations, normally based on reviews of the evidence",
  trial: "An experiment, ideally randomised: good evidence of cause and effect",
  observational: "Watches what happens without intervening: shows links, not proof of cause",
  review: "A narrative overview: useful background, but authors choose what to include",
  case: "One or a few cases: a signal, not proof",
  opinion: "Editorial, letter or comment: a view, not evidence",
  preprint: "Not peer-reviewed yet: read with care",
  web: "A web page, not research: practical context only, never the support for a finding",
  unknown: "The record doesn't say what kind of study it is",
};

export const TIERS: Tier[] = ["synthesis", "guideline", "trial", "observational", "review", "case", "opinion", "preprint", "web", "unknown"];

export function TierBadge({ s }: { s: Pick<Source, "tier" | "tier_by"> }) {
  return (
    <span className={`sch-badge sch-tier sch-tier-${s.tier}`} title={TIER_HINT[s.tier] + (s.tier_by === "claude" ? " (classified by Claude from the abstract)" : "")}>
      {TIER_LABEL[s.tier]}
      {s.tier_by === "claude" && <span aria-label="classified by Claude"> *</span>}
    </span>
  );
}

export function Flags({ s }: { s: Pick<Source, "flags"> }) {
  if (!s.flags.length) return null;
  return (
    <>
      {s.flags.map((f) => (
        <span key={f.code} className={`sch-badge sch-flag sch-flag-${f.kind}`}>
          {f.kind === "danger" ? "⚠ " : ""}
          {f.label}
        </span>
      ))}
    </>
  );
}

const READING: Record<NonNullable<Source["reading"]>["level"], string> = {
  full: "Full text read",
  abstract: "Abstract only",
  summary: "One-line summary only",
  title: "Title only",
  extract: "Page extract",
};

/** How much of the source a report read. */
export function ReadingBadge({ s }: { s: Pick<Source, "reading"> }) {
  if (!s.reading) return null;
  const { level, note, via } = s.reading;
  return (
    <span className={`sch-badge sch-read-${level}`} title={via ? `Methods, results, limitations, funding and conflicts of interest, via ${via}` : note || undefined}>
      {READING[level]}
    </span>
  );
}

export function citesPerYear(s: Pick<Source, "cited_by" | "year">, thisYear: number): string {
  if (s.cited_by == null) return "";
  const age = Math.max(1, thisYear - (s.year ?? thisYear) + 1);
  const py = s.cited_by / age;
  return `${s.cited_by.toLocaleString()} citations (${py >= 10 ? Math.round(py) : py.toFixed(1)}/yr)`;
}

/** A source id chip, e.g. "S3", that opens the source. */
export function Cite({ id, sources, onOpen }: { id: string; sources: Map<string, Source>; onOpen: (s: Source) => void }) {
  const s = sources.get(id);
  if (!s) return null;
  return (
    <button className={`sch-cite sch-cite-${s.tier}`} title={`${s.title}${s.year ? ` (${s.year})` : ""} · ${TIER_LABEL[s.tier]}`} onClick={() => onOpen(s)}>
      {id}
    </button>
  );
}

export function Cites({ ids, sources, onOpen }: { ids: string[]; sources: Map<string, Source>; onOpen: (s: Source) => void }) {
  return (
    <span className="sch-cites">
      {ids.map((id) => (
        <Cite key={id} id={id} sources={sources} onOpen={onOpen} />
      ))}
    </span>
  );
}

/** Text with [S1, S2] markers rendered as clickable chips. */
export function CitedText({ text, sources, onOpen }: { text: string; sources: Map<string, Source>; onOpen: (s: Source) => void }) {
  const parts = text.split(/(\[S\d+(?:\s*,\s*S\d+)*\])/g);
  return (
    <>
      {parts.map((p, i) => {
        const m = /^\[(.*)\]$/.exec(p);
        if (!m) return <Fragment key={i}>{p}</Fragment>;
        return <Cites key={i} ids={m[1].split(",").map((x) => x.trim())} sources={sources} onOpen={onOpen} />;
      })}
    </>
  );
}

export function ExtLink({ href, children, className }: { href: string; children: ReactNode; className?: string }) {
  const safe = safeUrl(href);
  if (!safe) return null;
  return (
    <a className={className} href={safe} target="_blank" rel="noopener noreferrer">
      {children}
    </a>
  );
}

const PROVIDER: Record<string, string> = { openalex: "OpenAlex", europepmc: "Europe PMC", semanticscholar: "Semantic Scholar", arxiv: "arXiv" };

/** Everything about one source, in a side panel. */
export function SourcePanel({ s, thisYear, onClose, extra }: { s: Source; thisYear: number; onClose: () => void; extra?: ReactNode }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  const a = s.appraisal;
  return (
    <div className="sch-drawer-wrap" onClick={onClose}>
      <aside className="sch-drawer" role="dialog" aria-label={s.title} onClick={(e) => e.stopPropagation()}>
        <div className="sch-row sch-label-row">
          <span className="sch-muted sch-small">{s.label ? `Source ${s.label}` : "Source"}</span>
          <button className="sch-quiet sch-small" onClick={onClose} aria-label="Close">
            Close ✕
          </button>
        </div>
        <h2 className="sch-drawer-title">{s.title}</h2>
        <p className="sch-muted sch-small">
          {[s.authors, s.venue, s.year].filter(Boolean).join(" · ")}
        </p>
        <div className="sch-badges">
          <TierBadge s={s} />
          <ReadingBadge s={s} />
          <Flags s={s} />
        </div>
        {s.reading?.level === "full" ? (
          <p className="sch-small">
            Claude read parts of <ExtLink href={s.reading.url ?? ""}>the full paper</ExtLink> (methods, results, limitations, funding and conflicts of interest) via {s.reading.via}
            {s.reading.version === "submitted" && ", in the version from before peer review"}
            {s.reading.version === "accepted" && ", in the accepted manuscript version"}.
          </p>
        ) : (
          s.reading?.note && <p className="sch-small">The full paper wasn't read: {s.reading.note}.</p>
        )}
        <p className="sch-small sch-muted">{TIER_HINT[s.tier]}.</p>
        {a && (
          <div className="sch-appraisal">
            {a.who && (
              <div>
                <span className="sch-muted">Studied:</span> {a.who}
              </div>
            )}
            {a.caveat && (
              <div>
                <span className="sch-muted">Main limitation:</span> {a.caveat}
              </div>
            )}
            <div>
              <span className="sch-muted">Relevance to your question:</span> {["", "tangential", "related", "direct"][a.relevance] ?? ""}
            </div>
          </div>
        )}
        <div className="sch-row sch-mt">
          {s.oa_url && (
            <ExtLink className="sch-btn sch-primary-link" href={s.oa_url}>
              Read free full text ↗
            </ExtLink>
          )}
          <ExtLink className="sch-btn" href={s.url}>
            {s.doi ? "Publisher page ↗" : "Open ↗"}
          </ExtLink>
        </div>
        {s.tldr && (
          <>
            <h4>In one line</h4>
            <p>{s.tldr}</p>
          </>
        )}
        <h4>Abstract</h4>
        {s.abstract ? <p className="sch-abstract">{s.abstract}</p> : <p className="sch-muted">No abstract available. Open the publisher page.</p>}
        <h4>Record</h4>
        <table className="sch-table">
          <tbody>
            {s.cited_by != null && (
              <tr>
                <td>Citations</td>
                <td>
                  {citesPerYear(s, thisYear)}
                  {s.percentile != null && <span className="sch-muted"> · top {Math.max(1, Math.round((1 - s.percentile) * 100))}% for its field and year</span>}
                </td>
              </tr>
            )}
            {s.pub_types.length > 0 && (
              <tr>
                <td>Types</td>
                <td>{s.pub_types.join(", ")}</td>
              </tr>
            )}
            {s.funders.length > 0 && (
              <tr>
                <td>Funders</td>
                <td>{s.funders.join(", ")}</td>
              </tr>
            )}
            {s.updates.length > 0 && (
              <tr>
                <td>Notices</td>
                <td>{s.updates.map((u) => `${u.type.replace(/_/g, " ")}${u.source === "retraction-watch" ? " (Retraction Watch)" : ""}`).join(", ")}</td>
              </tr>
            )}
            {s.doi && (
              <tr>
                <td>DOI</td>
                <td>
                  <code>{s.doi}</code>
                </td>
              </tr>
            )}
            <tr>
              <td>Found via</td>
              <td>{s.providers.map((p) => PROVIDER[p] ?? p).join(", ")}</td>
            </tr>
          </tbody>
        </table>
        {extra}
      </aside>
    </div>
  );
}
