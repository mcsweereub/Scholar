// The hub contract: a hub imports { ScholarModule, manifest } and renders the component.
import "@fontsource-variable/inter";
import "@fontsource-variable/source-serif-4";
import "./styles.css";
import { useMemo, type CSSProperties } from "react";
import { App } from "./App";
import { ApiContext, createApi } from "./api";
import { hubVars, type ThemePackage } from "./theme";

export interface HubModuleProps {
  /** Base URL of this app's backend, e.g. http://127.0.0.1:51234 ("" = same origin). */
  apiBase: string;
  /** Session token the backend was started with (sent as X-Hub-Token). */
  token?: string;
  /** A theme package chosen by the hub (the shared hub theme). Omitted: Scholar's own look. */
  themePackage?: ThemePackage;
  /** "light" | "dark" without a theme package; follows the OS when both are omitted. */
  theme?: "light" | "dark";
  /** Lets the hub open another app's view, e.g. navigate("momentum", "/habits"). */
  navigate?: (appId: string, path: string) => void;
  /** View to open first: "home", "review", "library", "settings", "topic:<id>" or "question:<id>" (optionally ":frame", ":predict", ":research", ":do", ":recall", ":teach" or ":answered"). */
  initialView?: string;
}

export const manifest = { id: "scholar", name: "Scholar", icon: "graduation-cap" } as const;

export function ScholarModule({ apiBase, token, themePackage, theme, navigate, initialView }: HubModuleProps) {
  const api = useMemo(() => createApi(apiBase, token), [apiBase, token]);
  const vars = useMemo<CSSProperties | undefined>(() => (themePackage ? hubVars(themePackage) : undefined), [themePackage]);
  return (
    <ApiContext.Provider value={api}>
      {/* All styles are scoped under .sch so the module can't restyle the hub. */}
      <div className="sch" data-theme={themePackage?.mode ?? theme} style={vars}>
        <App navigate={navigate} initialView={initialView} />
      </div>
    </ApiContext.Provider>
  );
}
