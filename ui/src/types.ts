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
  plan: StudyPlan | null;
}

export type Day = "mon" | "tue" | "wed" | "thu" | "fri" | "sat" | "sun";

/** When and where you'll study (an implementation intention), optionally a habit in Momentum. */
export interface StudyPlan {
  when: string;
  where: string;
  minutes: number;
  days: Day[];
  habit_id: number | null;
  habit_name: string;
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
  research: Research | null;
  synthesis: Synthesis | null;
  answer_review: AnswerReview | null;
  mode: "study" | "research";
  report: Report | null;
  /** The report this study question came from, and when its answer had already been read. */
  from_report: number | null;
  answer_seen_at: string | null;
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
  has_openalex_key: boolean;
  has_s2_key: boolean;
  has_tavily_key: boolean;
  web_sources: boolean;
  momentum_dir: string;
  momentum_auto: boolean;
}

export type SettingsPatch = Partial<Pick<Settings, "model" | "spelling" | "web_sources" | "momentum_dir" | "momentum_auto">> & {
  openalex_key?: string;
  s2_key?: string;
  tavily_key?: string;
};

export interface Status {
  app: string;
  version: string;
  revision: number;
  today: string;
  counts: { topics: number; questions: number; answered: number; sources: number; cards: CardCounts };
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

export type Tier = "synthesis" | "guideline" | "trial" | "observational" | "review" | "case" | "opinion" | "preprint" | "web" | "unknown";

export interface SourceFlag {
  code: string;
  kind: "danger" | "warning" | "info";
  label: string;
}

export interface Appraisal {
  source: string;
  design: Tier;
  who: string;
  relevance: number;
  caveat: string;
}

export interface Source {
  id: number;
  key: string;
  doi: string;
  title: string;
  year: number | null;
  authors: string;
  venue: string;
  venue_type: string;
  pub_types: string[];
  tier: Tier;
  tier_by: "metadata" | "claude";
  abstract: string;
  tldr: string;
  url: string;
  oa_url: string;
  cited_by: number | null;
  influential: number | null;
  percentile: number | null;
  updates: { type: string; doi: string; source: string }[];
  flags: SourceFlag[];
  funders: string[];
  providers: string[];
  // on a question
  label?: string;
  rank?: number;
  queries?: number[];
  appraisal?: Appraisal | null;
  /** How much of it a report read; null on the study path and in reports from before this was recorded. */
  reading?: { level: "full" | "abstract" | "summary" | "title" | "extract"; note: string; via?: string; url?: string; version?: string } | null;
  // in the library
  used_by?: number;
  topics?: string;
}

export interface Synthesis {
  summary: string;
  consensus: "strong" | "moderate" | "mixed" | "weak" | "none";
  findings: { claim: string; sources: string[]; strength: "strong" | "moderate" | "limited"; caveat: string }[];
  disagreements: { point: string; sides: { position: string; sources: string[] }[]; why: string }[];
  opposing_view: { position: string; sources: string[]; why_it_matters: string } | null;
  gaps: string[];
  reading_list: { source: string; role: "start_here" | "core" | "opposing" | "practical" | "background"; why: string; minutes: number }[];
  appraisals: Appraisal[];
  claims_vs_evidence: string;
  model?: string;
  dropped_citations?: number;
}

export interface ProviderReport {
  status: "ok" | "skipped" | "failed";
  found: number;
  note: string;
}

export interface Research {
  queries: { text: string; angle: "core" | "technical" | "contrasting" | "review"; found?: number; ran?: boolean; round?: number }[];
  domains: string[];
  providers: Record<string, ProviderReport>;
  excluded: { title: string; doi: string; reason: string }[];
  overview: { title: string; extract: string; url: string } | null;
  total_found: number;
  shortlisted: number;
  checked_updates: number;
  searched_at: string;
  // a report's second round
  first_gaps?: string[];
  followed?: { title: string; doi: string; cites: number | null; cited_by: number | null; note: string } | null;
}

export type ConfidenceLevel = "none" | "low" | "medium" | "high";

/** What a research report adds to `synthesis` (findings, disagreements, gaps) and `research` (the search). */
export interface Report {
  question: string; // the neutral wording that was researched
  asked: string;
  leading: boolean;
  leading_why: string;
  coverage: "covered" | "partly" | "not_covered";
  coverage_note: string;
  searched: boolean;
  answer: string;
  confidence: ConfidenceLevel;
  claimed: ConfidenceLevel; // what Claude said, before the caps
  reason: string;
  limits: { code: string; max: ConfidenceLevel; text: string }[];
  would_change: string[];
  basis: string[];
  lines: { sources: string[]; why: string }[]; // papers that count as one
  used: string[];
  newest: { label: string; date: string } | null;
  changes: {
    at: string;
    since: string;
    sources: string[];
    alerts: { title: string; reason: string }[];
    also_found: number;
    before: { answer: string; confidence: ConfidenceLevel };
  } | null;
  checks?: {
    checked: number;
    supported: number;
    reworded: number;
    removed: number;
    changes: { action: "reworded" | "removed"; was: string; now: string; why: string; sources: string[] }[];
  } | null;
  usage?: { calls: number; input_tokens: number; output_tokens: number; steps: { step: string; input: number; output: number }[] } | null;
  at: string;
  checked_at: string;
}

export type ExerciseKind = "experiment" | "build" | "observe" | "apply" | "explain" | "claim_check" | "problem";
export type ExerciseStatus = "suggested" | "doing" | "done" | "skipped";

export interface Feedback {
  verdict: "met" | "partly" | "not_met" | "unclear";
  summary: string;
  went_well: string[];
  against_evidence: string;
  next_step: string;
  takeaway: string;
  model?: string;
  at?: string;
}

export interface Exercise {
  id: number;
  question_id: number;
  position: number;
  origin: "claude" | "you";
  kind: ExerciseKind;
  title: string;
  why: string;
  steps: string[];
  materials: string[];
  minutes: number | null;
  difficulty: "easy" | "medium" | "stretch";
  check_text: string;
  solution: string;
  sources: string[];
  status: ExerciseStatus;
  planned_for: string | null;
  did: string;
  result: string;
  logged_at: string | null;
  feedback: Feedback | null;
  created_at: string;
  updated_at: string;
}

export type ExercisePatch = Partial<Pick<Exercise, "title" | "why" | "steps" | "materials" | "minutes" | "difficulty" | "check_text" | "status">> & { planned_for?: string };
export interface NewExercise {
  kind: ExerciseKind;
  title: string;
  why?: string;
  steps: string[];
  materials?: string[];
  minutes?: number | null;
  check_text?: string;
  planned_for?: string | null;
}

export interface Point {
  point: string;
  sources: string[];
}
export interface Correction {
  you_said: string;
  correction: string;
  sources: string[];
}
export interface RecallMarking {
  score: number;
  summary: string;
  covered: Point[];
  missed: Point[];
  wrong: Correction[];
  card_ids: number[];
  dropped_citations: number;
  model?: string;
}
export interface TeachCritique {
  clarity: number;
  summary: string;
  worked: string[];
  gaps: string[];
  errors: Correction[];
  jargon: string[];
  questions: string[];
  tip: string;
  card_ids: number[];
  dropped_citations: number;
  model?: string;
}
export interface Attempt {
  id: number;
  question_id: number;
  kind: "recall" | "teach";
  persona: string;
  text: string;
  marking: RecallMarking | TeachCritique | null;
  created_at: string;
}
export interface Card {
  id: number;
  question_id: number;
  attempt_id: number | null;
  origin: "recall" | "teach" | "you";
  front: string;
  back: string;
  sources: string[];
  due: string;
  stability: number | null;
  difficulty: number | null;
  reps: number;
  lapses: number;
  last_review: string | null;
  suspended: boolean;
  // in the review queue
  preview?: Record<string, number>;
  question_title?: string;
  topic_name?: string;
  source_info?: { label: string; id: number; title: string; year: number | null; tier: Tier }[];
}
export interface CardCounts {
  total: number;
  due: number;
  new: number;
}
export interface TodayExercise {
  id: number;
  title: string;
  kind: ExerciseKind;
  status: ExerciseStatus;
  planned_for: string | null;
  minutes: number | null;
  question_id: number;
  question_title: string;
}

export interface Calibration {
  n: number;
  mean_confidence: number;
  hit_rate: number;
  brier: number;
}
export interface PredictionCheck {
  id: string;
  prompt: string;
  guess: string;
  confidence: number | null;
  verdict: "right" | "partly" | "wrong" | "unclear";
  evidence: string;
  note: string;
}
export interface FollowUp {
  question: string;
  why: string;
  angle: "deeper" | "sideways" | "practical" | "gap" | "contrary";
  added_id: number | null;
}
export interface AnswerReview {
  predictions: PredictionCheck[];
  answer_verdict: "solid" | "mostly" | "overstated" | "off";
  answer_feedback: string;
  missing: string[];
  biggest_shift: string;
  follow_ups: FollowUp[];
  calibration: Calibration | null;
  model?: string;
  at?: string;
}
