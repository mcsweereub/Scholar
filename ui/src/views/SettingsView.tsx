import { useEffect, useState } from "react";
import { useApi } from "../api";
import type { Shell } from "../App";
import type { Settings, SystemInfo } from "../types";
import { ErrorNote, PageHead } from "../ui";

export function SettingsView({ shell }: { shell: Shell }) {
  const api = useApi();
  const [sys, setSys] = useState<SystemInfo | null>(null);
  const [s, setS] = useState<Settings | null>(shell.status?.settings ?? null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    api.system().then(setSys, (e) => setError(String(e.message)));
  }, [api]);

  async function save(patch: Partial<Settings>) {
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
