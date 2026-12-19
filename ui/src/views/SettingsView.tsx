import { useEffect, useState, type ReactNode } from "react";
import { useApi } from "../api";
import type { Shell } from "../App";
import type { Settings, SettingsPatch, SystemInfo } from "../types";
import { ErrorNote, PageHead } from "../ui";

export function SettingsView({ shell }: { shell: Shell }) {
  const api = useApi();
  const [sys, setSys] = useState<SystemInfo | null>(null);
  const [s, setS] = useState<Settings | null>(shell.status?.settings ?? null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => {
    api.system().then(setSys, (e) => setError(String(e.message)));
  }, [api]);

  async function save(patch: SettingsPatch) {
    try {
      const r = await api.saveSettings(patch);
      setS(r.settings);
      setSaved(true);
      window.setTimeout(() => setSaved(false), 1500);
      shell.changed();
    } catch (e) {
      setError(String((e as Error).message));
    }
  }

  if (!s) return null;
  const hub = shell.status?.hub_model;

  return (
    <>
      <PageHead title="Settings">{saved && <span className="sch-muted">Saved</span>}</PageHead>
      <ErrorNote error={error} onClose={() => setError(null)} />
      <div className="sch-grid-2">
        <section className="sch-card">
          <h2>Claude</h2>
          <p className="sch-muted sch-small">
            Scholar runs your own Claude Code (<code>claude -p</code>) with every tool switched off, so it uses your Claude plan and can only read what Scholar sends it.
          </p>
          <div className="sch-reflect">
            <label>
              Model
              <select value={s.model} disabled={!!hub} onChange={(e) => save({ model: e.target.value })}>
                <option value="">Default ({shell.status?.model.replace(/^claude-/, "")})</option>
                {sys?.models.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.label}
                  </option>
                ))}
              </select>
            </label>
            {hub && <p className="sch-muted sch-small">MyHub chooses the model for this module ({hub}).</p>}
            <label>
              Spelling
              <select value={s.spelling} onChange={(e) => save({ spelling: e.target.value as Settings["spelling"] })}>
                <option value="british">British</option>
                <option value="american">American</option>
              </select>
            </label>
          </div>
        </section>
        <section className="sch-card">
          <h2>Research databases</h2>
          <p className="sch-muted sch-small">
            Scholar searches OpenAlex and Europe PMC with no setup, plus arXiv for physics, maths and computing. Free keys make searching more reliable. They're stored only on this computer and never
            shown again.
          </p>
          <KeyField
            label="OpenAlex API key"
            has={s.has_openalex_key}
            help={
              <>
                Without one, every app on your network shares a small daily budget (about 100 searches). A free key gives you your own, 10 times larger. Get one at{" "}
                <a href="https://openalex.org/settings/api" target="_blank" rel="noopener noreferrer">
                  openalex.org/settings/api
                </a>
                .
              </>
            }
            onSave={(v) => save({ openalex_key: v })}
          />
          <KeyField
            label="Semantic Scholar API key"
            has={s.has_s2_key}
            help={
              <>
                Adds Semantic Scholar's one-line summaries and influential-citation counts. Skipped without a key (keyless requests are nearly always refused). Request one at{" "}
                <a href="https://www.semanticscholar.org/product/api#api-key-form" target="_blank" rel="noopener noreferrer">
                  semanticscholar.org/product/api
                </a>
                .
              </>
            }
            onSave={(v) => save({ s2_key: v })}
          />
          <KeyField
            label="Tavily API key (web pages)"
            has={s.has_tavily_key}
            help={
              <>
                Optional: adds a few web pages (how-to guides, official pages) next to the research, marked “Web page” and never used as the evidence for a finding. About 1,000 free
                searches a month at{" "}
                <a href="https://www.tavily.com" target="_blank" rel="noopener noreferrer">
                  tavily.com
                </a>
                ; a research run uses one or two.
              </>
            }
            onSave={(v) => save({ tavily_key: v })}
          />
          <label className="sch-toggle">
            <input type="checkbox" checked={s.web_sources} disabled={!s.has_tavily_key} onChange={(e) => save({ web_sources: e.target.checked })} />
            Include web pages in searches{!s.has_tavily_key && " (needs a Tavily key)"}
          </label>
          <div className="sch-row sch-mt">
            <button
              className="sch-small"
              onClick={() =>
                api.clearCache().then(
                  (r) => setNote(`Cleared ${r.removed} cached search${r.removed === 1 ? "" : "es"}.`),
                  (e) => setError(String(e.message)),
                )
              }
            >
              Clear cached searches
            </button>
            {note && <span className="sch-muted sch-small">{note}</span>}
          </div>
        </section>
        <MomentumSettings s={s} save={save} />
        <section className="sch-card">
          <h2>System</h2>
          <table className="sch-table">
            <tbody>
              <tr>
                <td>Claude Code</td>
                <td>{sys ? sys.claude_cli ?? <span className="sch-danger-text">Not found: install Claude Code, or set CLAUDE_CLI</span> : "…"}</td>
              </tr>
              <tr>
                <td>Your data</td>
                <td>
                  <code>{sys?.data_dir ?? "…"}</code>
                </td>
              </tr>
              <tr>
                <td>Version</td>
                <td>{shell.status?.version}</td>
              </tr>
            </tbody>
          </table>
        </section>
      </div>
    </>
  );
}

function MomentumSettings({ s, save }: { s: Settings; save: (p: SettingsPatch) => Promise<void> }) {
  const [dir, setDir] = useState(s.momentum_dir);
  useEffect(() => setDir(s.momentum_dir), [s.momentum_dir]);
  return (
    <section className="sch-card">
      <h2>Momentum</h2>
      <p className="sch-muted sch-small">
        Turn a topic's study plan into a habit in Momentum, your habit tracker. Scholar only uses Momentum's command line (<code>uv run momentum …</code>), never its data directly.
      </p>
      <label>
        Momentum's project folder
        <div className="sch-row">
          <input className="sch-grow" value={dir} maxLength={400} placeholder="C:CodePersonalAppsMomentum" onChange={(e) => setDir(e.target.value)} />
          <button className="sch-small" disabled={dir.trim() === s.momentum_dir} onClick={() => save({ momentum_dir: dir.trim() })}>
            {dir.trim() ? "Save" : "Turn off"}
          </button>
        </div>
      </label>
      <label className="sch-toggle">
        <input type="checkbox" checked={s.momentum_auto} disabled={!s.momentum_dir} onChange={(e) => save({ momentum_auto: e.target.checked })} />
        Log a finished exercise's minutes to its topic's habit
      </label>
    </section>
  );
}

function KeyField({ label, has, help, onSave }: { label: string; has: boolean; help: ReactNode; onSave: (v: string) => Promise<void> }) {
  const [v, setV] = useState("");
  const valid = /^[A-Za-z0-9_.-]{1,120}$/.test(v.trim());
  return (
    <div className="sch-keyfield">
      <label>
        {label} {has ? <span className="sch-badge sch-badge-ok">set</span> : <span className="sch-badge">not set</span>}
        <div className="sch-row">
          <input className="sch-grow" type="password" autoComplete="off" value={v} placeholder={has ? "Paste a new key to replace it" : "Paste the key"} onChange={(e) => setV(e.target.value)} />
          <button className="sch-small" disabled={!valid} onClick={() => onSave(v.trim()).then(() => setV(""))}>
            Save
          </button>
          {has && (
            <button className="sch-quiet sch-small" onClick={() => onSave("")}>
              Remove
            </button>
          )}
        </div>
      </label>
      <p className="sch-muted sch-small">{help}</p>
    </div>
  );
}
