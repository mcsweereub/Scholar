export type Level = "new" | "some" | "solid";
export type Stage = "frame" | "predict" | "research" | "do" | "recall" | "teach" | "answered";

export interface Topic {
  id: number;
  name: string;
  description: string;
  prior_knowledge: string;
  level: Level;
  created_at: string;
  updated_at: string;
  questions?: number;
  answered?: number | null;
  last_studied?: string | null;
}

export interface Wording {
  text: string;
  why: string;
}

export interface Frame {
  question_type: "fact" | "cause_effect" | "how_to" | "skill" | "compare" | "explain" | "decide";
  wordings: Wording[];
  sub_questions: string[];
  scope_note: string;
  hooks: { known: string; link: string }[];
  key_terms: { term: string; meaning: string }[];
  predictions: string[];
  warm_up: { title: string; kind: string; steps: string[]; minutes: number; why: string };
  encouragement: string;
  model?: string;
}

export interface Prediction {
  prompt: string;
  guess: string;
  confidence: number | null;
}

export interface Question {
  id: number;
  topic_id: number;
  topic_name: string;
  parent_id: number | null;
  text: string;
  title: string;
  stage: Stage;
  why: string;
  known: string;
  goal: string;
  frame: Frame | null;
  sub_questions: string[];
  predictions: Prediction[];
  overall_guess: string;
  overall_confidence: number | null;
  predicted_at: string | null;
  answer: string;
  answered_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface Job {
  id: string;
  kind: string;
  label: string;
  lane: string;
  question_id: number | null;
  state: "queued" | "running" | "done" | "failed" | "cancelled";
  messages: string[];
  error: string | null;
  result: Record<string, unknown> | null;
  created_at: string;
  finished_at: string | null;
}

export interface Settings {
  model: string;
  spelling: "british" | "american";
}

export interface Status {
  app: string;
  version: string;
  revision: number;
  today: string;
  counts: { topics: number; questions: number; answered: number };
  jobs: Job[];
  settings: Settings;
  model: string;
  hub_model: string | null;
}

export interface SystemInfo {
  claude_cli: string | null;
  models: { id: string; label: string }[];
  data_dir: string;
}
