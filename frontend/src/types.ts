export type User = {
  id: number;
  email: string;
  name: string;
  role: "fan" | "admin";
};
export type Session = { token: string; user: User };
export type PredictionTarget = { innings: number; over: number };
export type Bucket = "0-5" | "6-10" | "11+";
export type Prediction = PredictionTarget & {
  id: number;
  bucket: Bucket;
  status: "pending" | "scored" | "void";
  actual_bucket: Bucket | null;
  points: number | null;
};
export type Batter = {
  name: string;
  runs: number;
  balls: number;
  fours: number;
  sixes: number;
  dismissed: boolean;
  active: boolean;
  striker: boolean;
  strike_rate: number;
};
export type Bowler = {
  name: string;
  legal_balls: number;
  runs: number;
  wickets: number;
  overs: string;
  economy: number;
  active: boolean;
};
export type Score = {
  innings: number;
  innings_number: number;
  match_number: number;
  batting: "IND" | "AUS";
  bowling: "IND" | "AUS";
  runs: number;
  wickets: number;
  legal_balls: number;
  overs: string;
  max_overs: number;
  run_rate: number;
  extras: number;
  batters: Batter[];
  bowlers: Bowler[];
  this_over: string[];
  target: number | null;
  prior: Score | null;
  completed: boolean;
  balls_remaining: number;
  runs_needed: number | null;
  result: string | null;
};
export type Ball = {
  type: "ball";
  seq: number;
  innings: number;
  over: number;
  ball: number;
  match_number: number;
  delivery: number;
  legal: boolean;
  wicket: boolean;
  runs: number;
  batter_runs: number;
  extras: number;
  extra_type: string | null;
  batter: string;
  bowler: string;
  outcome: string;
  commentary: string;
  commentary_source: "live" | "gemini";
  created_at: string;
  scoreboard: Score;
  next_prediction: PredictionTarget;
  over_complete: boolean;
};
export type Summary = {
  innings: number;
  highlights: string[];
  source: "live" | "gemini";
};
export type Match = {
  id: string;
  title: string;
  status: string;
  demo: boolean;
  teams: string[];
  last_seq: number;
  scoreboard: Score;
  next_prediction: PredictionTarget;
  online: number;
  ai_enabled: boolean;
  ai_status: AIStatus;
  active_viewers: number;
  summary: Summary | null;
};
export type AIStatus =
  | "active"
  | "idle"
  | "paused"
  | "quota_exhausted"
  | "budget_reserved"
  | "provider_cooldown"
  | "unconfigured";
export type AIControls = {
  enabled: boolean;
  daily_budget: number;
  requests_today: number;
  remaining: number;
  background_limit: number;
  quota_day: string;
  usage: Record<string, number>;
  status: AIStatus;
  active_viewers: number;
  provider_configured: boolean;
};
export type AskResponse = {
  answer: string;
  source?: "gemini" | "match_data";
  sql?: string;
  columns?: string[];
  rows?: (string | number | null)[][];
  truncated?: boolean;
};
export type Leader = {
  user_id: number;
  name: string;
  points: number;
  predictions: number;
  correct: number;
  rank: number;
};
export type ChatMessage = {
  id: number;
  user_id: number;
  name: string;
  role: "fan" | "admin";
  text: string;
  created_at: string;
};
export type LiveEvent =
  | Ball
  | { type: "replay_complete"; seq: number }
  | {
      type: "commentary";
      ball_seq: number;
      commentary: string;
      source: "gemini";
    }
  | { type: "chat"; message: ChatMessage }
  | { type: "leaderboard"; leaderboard: Leader[] }
  | { type: "summary"; summary: Summary };
