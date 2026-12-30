import { createContext, useContext } from "react";
import type { Calibration, Attempt, Card, CardCounts, TodayExercise, Exercise, ExerciseKind, ExercisePatch, Job, Level, NewExercise, Prediction, Question, Settings, SettingsPatch, Source, Status, StudyPlan, SystemInfo, Topic } from "./types";

/** What Momentum said after logging minutes to the plan's habit. */
export interface MomentumLog {
  habit_id: number;
  minutes: number;
  progress: string;
  streak: number | null;
}

type Query = Record<string, string | number | boolean | null | undefined>;

function qs(q?: Query): string {
  if (!q) return "";
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(q)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
}

export interface NewQuestion {
  topic_id?: number;
  topic_name?: string;
  level?: Level;
  text: string;
  why?: string;
  known?: string;
  goal?: string;
  parent_id?: number | null;
}

export interface QuestionDetail {
  question: Question;
  topic: Topic;
  parent: Question | null;
  study_id: number | null; // on a report: the study question made from it
  children: Question[];
  sources: Source[];
  exercises: Exercise[];
  attempts: Attempt[];
  cards: Card[];
  jobs: Job[];
}

export function createApi(base: string, token?: string) {
  const headers: Record<string, string> = token ? { "X-Hub-Token": token } : {};

  async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
    const r = await fetch(base + path, {
      method,
      headers: body === undefined ? headers : { ...headers, "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (!r.ok) {
      let msg = (await r.text()).slice(0, 400);
      try {
        const j = JSON.parse(msg);
        const d = j.detail;
        msg = typeof d === "string" ? d : Array.isArray(d) ? d.map((e: { msg: string; loc?: string[] }) => `${e.loc?.slice(-1)[0] ?? ""}: ${e.msg}`).join("; ") : msg;
      } catch {
        /* not JSON */
      }
      throw new Error(msg || `${r.status}`);
    }
    return r.json() as Promise<T>;
  }
  const get = <T,>(path: string, q?: Query) => call<T>("GET", path + qs(q));
  type JobRes = { job: Job };

  return {
    status: () => get<Status>("/api/status"),
    system: () => get<SystemInfo>("/api/system"),
    saveSettings: (s: SettingsPatch) => call<{ settings: Settings }>("PUT", "/api/settings", s),
    clearCache: () => call<{ removed: number }>("POST", "/api/cache/clear"),

    topics: () => get<{ topics: Topic[] }>("/api/topics"),
    addTopic: (t: { name: string; description?: string; prior_knowledge?: string; level?: Level }) => call<{ topic: Topic }>("POST", "/api/topics", t),
    topic: (id: number) => get<{ topic: Topic; questions: Question[] }>(`/api/topics/${id}`),
    updateTopic: (id: number, t: Partial<Pick<Topic, "name" | "description" | "prior_knowledge" | "level">>) => call<{ topic: Topic }>("PUT", `/api/topics/${id}`, t),
    savePlan: (id: number, p: Pick<StudyPlan, "when" | "where" | "minutes" | "days">) => call<{ topic: Topic }>("PUT", `/api/topics/${id}/plan`, p),
    planHabit: (id: number) => call<{ topic: Topic }>("POST", `/api/topics/${id}/plan/habit`),
    unlinkHabit: (id: number) => call<{ topic: Topic }>("DELETE", `/api/topics/${id}/plan/habit`),
    planLog: (id: number, minutes: number, note = "") => call<{ logged: MomentumLog }>("POST", `/api/topics/${id}/plan/log`, { minutes, note }),
    deleteTopic: (id: number) => call<{ ok: boolean }>("DELETE", `/api/topics/${id}`),

    questions: (topic_id?: number) => get<{ questions: Question[] }>("/api/questions", { topic_id }),
    addQuestion: (q: NewQuestion) => call<{ question: Question; topic: Topic }>("POST", "/api/questions", q),
    question: (id: number) => get<QuestionDetail>(`/api/questions/${id}`),
    updateQuestion: (id: number, q: Partial<Pick<Question, "title" | "why" | "known" | "goal" | "topic_id">>) => call<{ question: Question }>("PUT", `/api/questions/${id}`, q),
    deleteQuestion: (id: number) => call<{ ok: boolean }>("DELETE", `/api/questions/${id}`),
    frame: (id: number) => call<JobRes>("POST", `/api/questions/${id}/frame`),
    applyFrame: (id: number, body: { title: string; sub_questions: string[]; predictions: string[] }) => call<{ question: Question }>("POST", `/api/questions/${id}/frame/apply`, body),
    savePredictions: (id: number, body: { predictions: Prediction[]; overall_guess: string; overall_confidence: number | null }) =>
      call<{ question: Question }>("PUT", `/api/questions/${id}/predictions`, body),
    lockPredictions: (id: number) => call<{ question: Question }>("POST", `/api/questions/${id}/predictions/lock`),

    research: (id: number, skip_prediction = false) => call<JobRes>("POST", `/api/questions/${id}/research`, { skip_prediction }),
    addReport: (r: { text: string; topic_id?: number; topic_name?: string }) => call<{ question: Question; job: Job }>("POST", "/api/reports", r),
    runReport: (id: number, body: { update?: boolean; anyway?: boolean }) => call<JobRes>("POST", `/api/questions/${id}/report`, body),
    studyReport: (id: number) => call<{ question: Question }>("POST", `/api/questions/${id}/study`),
    generateExercises: (id: number, body: { wishes?: string; kinds?: ExerciseKind[]; count?: number; replace?: boolean }) =>
      call<JobRes>("POST", `/api/questions/${id}/exercises/generate`, body),
    addExercise: (id: number, e: NewExercise) => call<{ exercise: Exercise }>("POST", `/api/questions/${id}/exercises`, e),
    updateExercise: (id: number, e: ExercisePatch) => call<{ exercise: Exercise }>("PUT", `/api/exercises/${id}`, e),
    deleteExercise: (id: number) => call<{ ok: boolean }>("DELETE", `/api/exercises/${id}`),
    logExercise: (id: number, body: { did: string; result: string; feedback?: boolean; minutes?: number }) =>
      call<{ exercise: Exercise; job?: Job; momentum?: MomentumLog; momentum_error?: string }>("POST", `/api/exercises/${id}/log`, body),
    exerciseFeedback: (id: number) => call<JobRes>("POST", `/api/exercises/${id}/feedback`),
    recall: (id: number, text: string) => call<{ attempt: Attempt; job: Job }>("POST", `/api/questions/${id}/recall`, { text }),
    teach: (id: number, text: string, persona: string) => call<{ attempt: Attempt; job: Job }>("POST", `/api/questions/${id}/teach`, { text, persona }),
    markAttempt: (id: number) => call<JobRes>("POST", `/api/attempts/${id}/mark`),
    deleteAttempt: (id: number) => call<{ ok: boolean }>("DELETE", `/api/attempts/${id}`),
    addCard: (id: number, c: { front: string; back: string }) => call<{ card: Card }>("POST", `/api/questions/${id}/cards`, c),
    updateCard: (id: number, c: { front?: string; back?: string; suspended?: boolean }) => call<{ card: Card }>("PUT", `/api/cards/${id}`, c),
    deleteCard: (id: number) => call<{ ok: boolean }>("DELETE", `/api/cards/${id}`),
    reviewQueue: (q?: { topic_id?: number; question_id?: number }) => get<{ cards: Card[]; counts: CardCounts; reviewed_today: number }>("/api/review", q),
    reviewCard: (id: number, rating: number, answer = "") => call<{ card: Card; next_in_days: number }>("POST", `/api/cards/${id}/review`, { rating, answer }),
    checkCard: (id: number, answer: string) => call<JobRes>("POST", `/api/cards/${id}/check`, { answer }),
    today: () => get<{ today: string; cards: CardCounts; reviewed_today: number; exercises: TodayExercise[]; calibration: Calibration | null; answered: number }>("/api/today"),
    saveAnswer: (id: number, answer: string, review = false) => call<{ question: Question; job?: Job }>("PUT", `/api/questions/${id}/answer`, { answer, review }),
    addFollowups: (id: number, questions: { text: string; why?: string }[]) => call<{ questions: Question[] }>("POST", `/api/questions/${id}/followups`, { questions }),
    library: (q?: { topic_id?: number; tier?: string; q?: string }) => get<{ sources: Source[] }>("/api/sources", q),
    source: (id: number) => get<{ source: Source; questions: { id: number; title: string; text: string; label: string; topic_name: string }[] }>(`/api/sources/${id}`),

    job: (id: string) => get<{ job: Job }>(`/api/jobs/${id}`),
    cancelJob: (id: string) => call<{ ok: boolean }>("POST", `/api/jobs/${id}/cancel`),
  };
}

export type Api = ReturnType<typeof createApi>;
export const ApiContext = createContext<Api | null>(null);
export function useApi(): Api {
  const api = useContext(ApiContext);
  if (!api) throw new Error("ApiContext missing");
  return api;
}
