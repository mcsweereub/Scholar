import { TIER_HINT, TIER_LABEL } from "../sources";
import type { Research } from "../types";

const ANGLE: Record<string, string> = { core: "Plain", technical: "Technical", contrasting: "Looking for the other side", review: "Reviews" };
const PROVIDERS: Record<string, string> = { openalex: "OpenAlex", europepmc: "Europe PMC", semanticscholar: "Semantic Scholar", arxiv: "arXiv", web: "Web (Tavily)", crossref: "Crossref (retractions)", wikipedia: "Wikipedia" };

/** How the sources were found: searches, databases, what was left out. Shared by Sources and research reports. */
export function SearchDetails({ rep, dropped }: { rep: Research; dropped?: number }) {
  return (
    <>
      <h4>Searches</h4>
      <ul className="sch-plain-list sch-small">
        {rep.queries.map((x, i) => (
          <li key={i}>
            <span className={`sch-badge sch-angle-${x.angle}`}>{ANGLE[x.angle] ?? x.angle}</span> {x.text}
            {x.round === 2 && <span className="sch-muted"> · second round</span>}
            {x.ran === false ? <span className="sch-danger-text"> · failed</span> : x.found != null && <span className="sch-muted"> · {x.found} results</span>}
          </li>
        ))}
      </ul>
      {rep.followed && (
        <p className="sch-small sch-mt">
          Then followed “{rep.followed.title}”
          {rep.followed.note ? (
            <span className="sch-danger-text"> · {rep.followed.note}</span>
          ) : (
            <span className="sch-muted">
              {" "}
              · {rep.followed.cites ?? 0} relevant papers it cites, {rep.followed.cited_by ?? 0} newer ones that cite it
            </span>
          )}
        </p>
      )}
      {!!rep.first_gaps?.length && (
        <>
          <h4>What the first round left open</h4>
          <ul className="sch-tight sch-small">
            {rep.first_gaps.map((g, i) => (
              <li key={i}>{g}</li>
            ))}
          </ul>
        </>
      )}
      <h4>Databases</h4>
      <table className="sch-table">
        <tbody>
          {Object.entries(rep.providers).map(([k, p]) => (
            <tr key={k}>
              <td>{PROVIDERS[k] ?? k}</td>
              <td>
                {p.status === "ok" ? (k === "crossref" ? `${p.found} checked` : `${p.found} results`) : <span className={p.status === "failed" ? "sch-danger-text" : ""}>{p.status}</span>}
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
      {!!dropped && (
        <p className="sch-small sch-mt">
          {dropped} citation{dropped === 1 ? "" : "s"} from Claude didn't match a source found and {dropped === 1 ? "was" : "were"} removed.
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
    </>
  );
}
