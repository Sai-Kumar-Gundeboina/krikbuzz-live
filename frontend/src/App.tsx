import { useEffect, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import {
  Activity,
  Bell,
  BellRing,
  ArrowDownRight,
  ArrowRight,
  ArrowUpRight,
  Check,
  ChevronDown,
  CircleAlert,
  CircleHelp,
  Clock3,
  Download,
  Flame,
  LogOut,
  Menu,
  MessageCircle,
  Mic,
  Square,
  Volume2,
  VolumeX,
  Radio,
  Send,
  ShieldCheck,
  Sparkles,
  Target,
  Trophy,
  UserRound,
  WifiOff,
  X,
  Zap,
} from "lucide-react";
import {
  ApiError,
  matchRequest,
  readSession,
  request,
  saveSession,
} from "./api";
import type {
  AIControls,
  AIStatus,
  AskResponse,
  Ball,
  Bucket,
  ChatMessage,
  Leader,
  Match,
  Prediction,
  PredictionTarget,
  Score,
  Session,
  Summary,
} from "./types";
import { useLiveMatch } from "./useLiveMatch";
import { useInstall } from "./useInstall";
import { useWicketAlerts } from "./useWicketAlerts";
import { useVoiceInput, useVoiceOutput } from "./useVoice";

const teamNames = { IND: "India", AUS: "Australia" };
const buckets: Bucket[] = ["0-5", "6-10", "11+"];
const aiStatusLabels: Record<AIStatus, string> = {
  active: "AI commentary active",
  idle: "AI idle · waiting for viewers",
  paused: "AI paused by admin",
  quota_exhausted: "Daily AI budget used",
  budget_reserved: "AI budget reserved for chat and questions",
  provider_cooldown: "Gemini temporarily unavailable",
  unconfigured: "Live commentary",
};

function messageOf(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong.";
}
function initial(name: string) {
  return name.trim().charAt(0).toUpperCase();
}
function timeLabel(time: string) {
  return new Date(time).toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
  });
}
function overNumber(innings: number) {
  return innings % 2 === 1 ? 1 : 2;
}

function Brand() {
  return (
    <a href="#top" className="brand" aria-label="Krikbuzz Live home">
      <span className="brand-mark">
        <Activity size={23} strokeWidth={2.8} />
      </span>
      <span>
        krikbuzz<span className="brand-live">live</span>
        <span className="brand-dot">.</span>
      </span>
    </a>
  );
}

function SectionTitle({
  icon,
  children,
  action,
}: {
  icon: ReactNode;
  children: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="section-title">
      <div className="section-heading">
        <span className="section-icon">{icon}</span>
        <h2>{children}</h2>
      </div>
      {action}
    </div>
  );
}

function Notice({
  children,
  error = false,
}: {
  children: ReactNode;
  error?: boolean;
}) {
  return (
    <div
      className={`notice ${error ? "error" : ""}`}
      role={error ? "alert" : "status"}
    >
      {error ? <CircleAlert size={15} /> : <CircleHelp size={15} />}
      {children}
    </div>
  );
}

function Team({ code, active }: { code: "IND" | "AUS"; active?: boolean }) {
  return (
    <div className="team">
      <div className={`team-crest ${code.toLowerCase()}`} aria-hidden="true">
        <span>{code}</span>
      </div>
      <div>
        <div className="team-name">{teamNames[code]}</div>
        <div className="team-role">{active ? "Batting" : code}</div>
      </div>
    </div>
  );
}

function BallChip({
  outcome,
  large = false,
}: {
  outcome: string;
  large?: boolean;
}) {
  const kind =
    outcome === "W"
      ? "wicket"
      : outcome === "6"
        ? "six"
        : outcome === "4"
          ? "four"
          : outcome === "0"
            ? "dot"
            : outcome === "WD" || outcome === "NB"
              ? "extra"
              : "run";
  return (
    <span
      className={`ball-chip ${kind} ${large ? "large" : ""}`}
      aria-label={
        outcome === "W"
          ? "Wicket"
          : outcome === "WD"
            ? "Wide"
            : outcome === "NB"
              ? "No ball"
              : `${outcome} runs`
      }
    >
      {outcome === "0"
        ? "•"
        : outcome === "WD"
          ? "Wd"
          : outcome === "NB"
            ? "Nb"
            : outcome}
    </span>
  );
}

function Scoreboard({ match, connected }: { match: Match; connected: boolean }) {
  const score = match.scoreboard;
  const batting = score.batting,
    bowling = score.bowling;
  const prior = score.prior;
  const progress = Math.min(
    100,
    (score.legal_balls / (score.max_overs * 6)) * 100,
  );
  return (
    <section className="score-hero" aria-label={connected ? "Live scoreboard" : "Saved scoreboard"}>
      <div className="score-hero-inner">
        <div className="score-top">
          <span className={`live-pill ${connected ? "" : "saved-pill"}`}>
            {connected ? <><span className="pulse-dot" /> LIVE MATCH</> : <><WifiOff size={13} /> SAVED SCORE</>}
          </span>
          <span className="score-meta">
            {score.max_overs}-over cricket · Demo #{score.match_number}
          </span>
          <span className="innings-badge">
            Innings {score.innings_number}/2
          </span>
        </div>
        <div className="score-matchup">
          <div className="team-score active-team">
            <Team code={batting} active />
            <div className="big-score" aria-live="polite" aria-atomic="true">
              {score.runs}
              <span>/{score.wickets}</span>
            </div>
            <div className="overs-label">
              <span>{score.overs}</span> / {score.max_overs} overs
            </div>
          </div>
          <div className="vs">
            <span>VS</span>
          </div>
          <div className="team-score opponent">
            <Team code={bowling} />
            <div className="other-score">
              {prior ? (
                <>
                  {prior.runs}
                  <span>/{prior.wickets}</span>
                </>
              ) : (
                "—"
              )}
            </div>
            <div className="overs-label">
              {prior ? `${prior.overs} overs` : "Yet to bat"}
            </div>
          </div>
        </div>
        <div className="score-bottom">
          <div className="match-status">
            <div className="match-status-text">
              <span className="status-light" />
              {score.result ||
                (score.completed
                  ? "Innings break · Next innings shortly"
                  : score.target
                    ? `${teamNames[batting]} need ${score.runs_needed} from ${score.balls_remaining} balls`
                    : `${teamNames[batting]} elected to bat in the demo`)}
            </div>
            <div
              className="progress-track"
              aria-label={`${Math.round(progress)}% of innings balls bowled`}
            >
              <span style={{ width: `${progress}%` }} />
            </div>
          </div>
          <div className="metric">
            <span>CRR</span>
            <strong>{score.run_rate.toFixed(2)}</strong>
          </div>
          <div className="metric">
            <span>{score.target ? "REQ RR" : "BALLS LEFT"}</span>
            <strong>
              {score.target
                ? score.balls_remaining
                  ? ((score.runs_needed! * 6) / score.balls_remaining).toFixed(
                      2,
                    )
                  : "—"
                : score.balls_remaining}
            </strong>
          </div>
        </div>
      </div>
      <div className="score-over">
        <div className="over-title">
          <Activity size={16} />
          <span>This over</span>
        </div>
        <div className="over-balls">
          {score.this_over.length ? (
            score.this_over.map((outcome, i) => (
              <BallChip key={i} outcome={outcome} />
            ))
          ) : (
            <span className="muted">Waiting for delivery</span>
          )}
        </div>
        <div className="ball-update">
          {match.last_seq > 0 ? (
            <>
              <span className="tiny-dot" /> Ball #{match.last_seq}
            </>
          ) : (
            "Preparing match"
          )}
        </div>
      </div>
    </section>
  );
}

function BattingTable({ score }: { score: Score }) {
  return (
    <div className="score-table-wrap">
      <table className="score-table">
        <thead>
          <tr>
            <th>Batter</th>
            <th>R</th>
            <th>B</th>
            <th>4s</th>
            <th>6s</th>
            <th>SR</th>
          </tr>
        </thead>
        <tbody>
          {score.batters.map((batter) => (
            <tr key={batter.name}>
              <td>
                <div className="player-name">
                  {batter.striker && <span className="striker-dot" />}
                  <span>{batter.name}</span>
                  {batter.striker && <span className="striker-star">*</span>}
                </div>
                <small>
                  {batter.dismissed
                    ? "Out"
                    : batter.active
                      ? "At crease"
                      : "Not out"}
                </small>
              </td>
              <td className="strong">{batter.runs}</td>
              <td>{batter.balls}</td>
              <td>{batter.fours}</td>
              <td>{batter.sixes}</td>
              <td>{batter.strike_rate.toFixed(1)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function BowlingTable({ score }: { score: Score }) {
  return (
    <div className="score-table-wrap">
      <table className="score-table">
        <thead>
          <tr>
            <th>Bowler</th>
            <th>O</th>
            <th>R</th>
            <th>W</th>
            <th>Econ</th>
          </tr>
        </thead>
        <tbody>
          {score.bowlers.map((bowler) => (
            <tr key={bowler.name}>
              <td>
                <span className="player-name">
                  {bowler.active && <span className="striker-dot" />}
                  {bowler.name}
                </span>
              </td>
              <td>{bowler.overs}</td>
              <td>{bowler.runs}</td>
              <td className="strong">{bowler.wickets}</td>
              <td>{bowler.economy.toFixed(1)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Scorecard({ score }: { score: Score }) {
  return (
    <div className="scorecard-content">
      <h3>{teamNames[score.batting]} batting</h3>
      <BattingTable score={score} />
      <div className="score-total">
        <span>Extras {score.extras}</span>
        <strong>
          Total {score.runs}/{score.wickets} ({score.overs} ov)
        </strong>
      </div>
      <h3>{teamNames[score.bowling]} bowling</h3>
      <BowlingTable score={score} />
      {score.prior && (
        <>
          <h3>{teamNames[score.prior.batting]} · 1st innings</h3>
          <BattingTable score={score.prior} />
          <BowlingTable score={score.prior} />
        </>
      )}
    </div>
  );
}

function LiveFeed({
  balls,
  score,
  summary,
  aiStatus,
  connected,
}: {
  balls: Ball[];
  score: Score;
  summary: Summary | null;
  aiStatus: AIStatus;
  connected: boolean;
}) {
  const [tab, setTab] = useState<"live" | "scorecard">("live");
  const visibleTab = connected ? tab : "scorecard";
  const currentBalls = balls
    .filter((ball) => ball.match_number === score.match_number)
    .slice(-35)
    .reverse();
  return (
    <section className="card feed-card" id="feed">
      <div className="feed-tabs" role="tablist" aria-label="Match details">
        <button
          id="feed-live"
          role="tab"
          aria-selected={visibleTab === "live"}
          aria-controls="feed-panel"
          className={visibleTab === "live" ? "active" : ""}
          disabled={!connected}
          onClick={() => setTab("live")}
        >
          <Radio size={17} /> Live commentary
        </button>
        <button
          id="feed-score"
          role="tab"
          aria-selected={visibleTab === "scorecard"}
          aria-controls="feed-panel"
          className={visibleTab === "scorecard" ? "active" : ""}
          onClick={() => setTab("scorecard")}
        >
          <Activity size={17} /> Scorecard
        </button>
        <span className="feed-live-indicator">
          {connected ? <><span className="tiny-dot" /> Live</> : "Saved"}
        </span>
      </div>
      <div
        role="tabpanel"
        id="feed-panel"
        aria-labelledby={visibleTab === "live" ? "feed-live" : "feed-score"}
      >
        {visibleTab === "scorecard" ? (
          <Scorecard score={score} />
        ) : (
          <>
            <div className="feed-intro">
              <div>
                <h3>Ball by ball</h3>
                <p>Every delivery, as it happens.</p>
              </div>
              <span className="ai-label">
                <Sparkles size={14} />{" "}
                {aiStatusLabels[aiStatus] || "Live commentary"}
              </span>
            </div>
            {summary &&
              Math.ceil(summary.innings / 2) === score.match_number && (
                <div className="summary-box">
                  <div className="summary-title">
                    <Sparkles size={15} /> Innings {overNumber(summary.innings)}{" "}
                    recap
                  </div>
                  <ul>
                    {summary.highlights.map((line) => (
                      <li key={line}>{line}</li>
                    ))}
                  </ul>
                </div>
              )}
            {currentBalls.length === 0 ? (
              <div className="empty-state">
                <Radio size={26} />
                <p>Waiting for the first delivery…</p>
              </div>
            ) : (
              <div className="delivery-list" aria-label="Recent deliveries">
                {currentBalls.map((ball, i) => (
                  <div
                    className={`delivery ${i === 0 ? "latest" : ""}`}
                    key={ball.seq}
                  >
                    <div className="delivery-time">
                      <strong>
                        {ball.over - 1}.{ball.ball}
                      </strong>
                      <small>{ball.legal ? "ball" : "extra"}</small>
                    </div>
                    <BallChip outcome={ball.outcome} large />
                    <div className="delivery-content">
                      <div className="delivery-player">
                        {ball.bowler} <span>to</span> {ball.batter}
                        {ball.commentary_source === "gemini" && (
                          <Sparkles size={12} aria-label="Gemini commentary" />
                        )}
                      </div>
                      <p>{ball.commentary}</p>
                    </div>
                    {i === 0 && <span className="latest-tag">LATEST</span>}
                  </div>
                ))}
              </div>
            )}
          </>
        )}
      </div>
    </section>
  );
}

function PredictionCard({
  target,
  session,
  predictions,
  onLogin,
  onSubmit,
}: {
  target: PredictionTarget;
  session: Session | null;
  predictions: Prediction[];
  onLogin: () => void;
  onSubmit: (bucket: Bucket) => Promise<void>;
}) {
  const [chosen, setChosen] = useState<Bucket | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const locked = predictions.find(
    (p) => p.innings === target.innings && p.over === target.over,
  );
  const last = predictions.find((p) => p.status === "scored");
  async function submit() {
    if (!session) {
      onLogin();
      return;
    }
    if (!chosen) return;
    setBusy(true);
    setError("");
    try {
      await onSubmit(chosen);
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="card prediction-card" id="predict">
      <SectionTitle icon={<Target size={19} />}>Predict the over</SectionTitle>
      <div className="prediction-content">
        <div className="prediction-target">
          <span>
            <span className="tiny-dot" /> PREDICTIONS OPEN
          </span>
          <strong>
            Over {target.over} · Innings {overNumber(target.innings)}
          </strong>
        </div>
        <h3>How many runs in the next over?</h3>
        <div
          className="bucket-options"
          role="group"
          aria-label="Runs prediction"
        >
          {buckets.map((bucket, i) => (
            <button
              className={`bucket ${chosen === bucket || locked?.bucket === bucket ? "selected" : ""}`}
              key={bucket}
              aria-pressed={chosen === bucket || locked?.bucket === bucket}
              disabled={!!locked || busy}
              onClick={() => setChosen(bucket)}
            >
              <span>{bucket}</span>
              <small>{["Low", "Medium", "High"][i]}</small>
            </button>
          ))}
        </div>
        <button
          className="primary-button wide"
          onClick={submit}
          disabled={busy || !!locked || (!!session && !chosen)}
        >
          {locked ? (
            <>
              <Check size={17} /> Prediction locked
            </>
          ) : busy ? (
            "Submitting…"
          ) : (
            <>
              {session ? "Lock prediction" : "Sign in to predict"}{" "}
              <ArrowRight size={16} />
            </>
          )}
        </button>
        {error && <Notice error>{error}</Notice>}
        <div className="points-note">
          <Zap size={14} />{" "}
          <span>
            <b>+10 pts</b> correct · <b>+3 pts</b> adjacent bucket
          </span>
        </div>
        {last && (
          <div className="previous-prediction">
            Last result: {last.bucket} predicted · {last.actual_bucket} actual{" "}
            <strong>+{last.points} pts</strong>
          </div>
        )}
      </div>
    </section>
  );
}

function Leaderboard({
  leaders,
  session,
}: {
  leaders: Leader[];
  session: Session | null;
}) {
  return (
    <section className="card" id="leaderboard">
      <SectionTitle
        icon={<Trophy size={19} />}
        action={<span className="small-label">LIVE RANKING</span>}
      >
        Leaderboard
      </SectionTitle>
      {!leaders.length ? (
        <div className="empty-state compact">
          <Trophy size={24} />
          <p>Be the first to earn points.</p>
          <span>Predict an over to join the ranking.</span>
        </div>
      ) : (
        <div className="leader-list">
          {leaders.slice(0, 10).map((leader) => (
            <div
              className={`leader ${session?.user.id === leader.user_id ? "you" : ""}`}
              key={leader.user_id}
            >
              <span className={`rank rank-${leader.rank}`}>{leader.rank}</span>
              <span className="avatar">{initial(leader.name)}</span>
              <div className="leader-name">
                <strong>
                  {leader.name}
                  {session?.user.id === leader.user_id ? " (you)" : ""}
                </strong>
                <small>
                  {leader.correct}/{leader.predictions} correct
                </small>
              </div>
              <strong className="leader-points">
                {leader.points}
                <small> pts</small>
              </strong>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

function AskMatch({
  aiEnabled,
  session,
}: {
  aiEnabled: boolean;
  session: Session | null;
}) {
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<AskResponse | null>(null);
  const [asked, setAsked] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const voice = useVoiceInput();
  const speech = useVoiceOutput();
  const inFlight = useRef(false);
  const listening = voice.state !== "idle";
  async function ask(value: string) {
    if (!value.trim() || inFlight.current) return;
    inFlight.current = true;
    voice.cancel();
    speech.stop();
    setLoading(true);
    setError("");
    setAsked(value);
    setAnswer(null);
    setQuestion("");
    try {
      const data = await matchRequest<AskResponse>("/ask", {
        method: "POST",
        body: { question: value },
        token: session?.token,
      });
      setAnswer(data);
    } catch (e) {
      setError(messageOf(e));
    } finally {
      inFlight.current = false;
      setLoading(false);
    }
  }

  function toggleMicrophone() {
    if (listening) {
      voice.stop();
      return;
    }
    speech.stop();
    setError("");
    voice.start((spokenQuestion) => void ask(spokenQuestion));
  }
  return (
    <section className="card ask-card" id="ask">
      <SectionTitle
        icon={<Sparkles size={19} />}
        action={
          <span className="gemini-badge">
            <Sparkles size={12} /> {aiEnabled ? "Gemini AI" : "Match data"}
          </span>
        }
      >
        Ask the match
      </SectionTitle>
      <div className="ask-content">
        <p>Get answers from the live match statistics.</p>
        <div className="question-suggestions">
          {[
            "Who scored more than 20?",
            "Who is the top scorer?",
            "How many sixes?",
            "Who took the most wickets?",
          ].map((text) => (
            <button
              key={text}
              onClick={() => void ask(text)}
              disabled={loading || listening}
            >
              {text}
              <ArrowUpRight size={13} />
            </button>
          ))}
        </div>
        {asked && (
          <div className="answer-box" aria-live="polite">
            <strong>{asked}</strong>
            {loading ? (
              <p>Checking the match data…</p>
            ) : (
              answer && (
                <div className="query-answer">
                  <p>
                    <Sparkles size={15} />
                    {answer.answer}
                  </p>
                  {speech.supported && (
                    <button
                      type="button"
                      className={`voice-listen-button ${speech.speaking ? "speaking" : ""}`}
                      aria-pressed={speech.speaking}
                      onClick={() =>
                        speech.speaking
                          ? speech.stop()
                          : speech.play(answer.answer)
                      }
                    >
                      {speech.speaking ? (
                        <VolumeX size={15} />
                      ) : (
                        <Volume2 size={15} />
                      )}
                      {speech.speaking ? "Stop reading" : "Listen to answer"}
                    </button>
                  )}
                  {speech.error && <Notice error>{speech.error}</Notice>}
                  {!!answer.rows?.length && answer.columns && (
                    <div className="query-table-wrap">
                      <table className="score-table query-table">
                        <thead>
                          <tr>
                            {answer.columns.map((column, index) => (
                              <th key={index}>{column.replaceAll("_", " ")}</th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {answer.rows.map((row, index) => (
                            <tr key={index}>
                              {row.map((value, cell) => (
                                <td key={cell}>{value ?? "—"}</td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                  {answer.truncated && (
                    <small>Showing the first 30 records.</small>
                  )}
                  {answer.sql && (
                    <details className="query-details">
                      <summary>
                        {answer.source === "gemini"
                          ? "Gemini-generated read-only SQL"
                          : "Verified match-data SQL"}
                      </summary>
                      <pre>{answer.sql}</pre>
                    </details>
                  )}
                </div>
              )
            )}
          </div>
        )}
        {error && <Notice error>{error}</Notice>}
        {voice.error && <Notice error>{voice.error}</Notice>}
        <form
          className="input-row"
          onSubmit={(e) => {
            e.preventDefault();
            if (!listening) void ask(question);
          }}
        >
          <input
            aria-label="Ask a match question"
            placeholder="Ask anything about this match…"
            value={listening ? voice.transcript : question}
            maxLength={500}
            readOnly={listening}
            onChange={(e) => setQuestion(e.target.value)}
          />
          <button
            type="button"
            className={`icon-button mic-button ${listening ? "listening" : ""}`}
            aria-label={listening ? "Stop listening" : "Ask by voice"}
            aria-pressed={listening}
            title={
              voice.supported
                ? listening
                  ? "Finish voice question"
                  : "Ask by voice"
                : "Voice recognition is not supported in this browser"
            }
            disabled={
              !voice.supported || loading || voice.state === "finishing"
            }
            onClick={toggleMicrophone}
          >
            {listening ? (
              <Square size={16} fill="currentColor" />
            ) : (
              <Mic size={19} />
            )}
          </button>
          <button
            className="icon-button send-button"
            aria-label="Send question"
            disabled={loading || listening || !question.trim()}
          >
            <ArrowUpRight size={19} />
          </button>
        </form>
        {listening ? (
          <div className="voice-status" role="status">
            <span className="voice-pulse" />
            {voice.state === "starting"
              ? "Waiting for microphone permission…"
              : voice.state === "finishing"
                ? "Finishing voice question…"
                : "Listening… ask your cricket question."}
            <button type="button" onClick={voice.cancel}>
              Cancel
            </button>
          </div>
        ) : voice.supported ? (
          <p className="voice-hint">
            <Mic size={12} /> Tap the microphone to ask in English.
          </p>
        ) : (
          <p className="voice-hint">
            Voice input unavailable in this browser. Type your question.
          </p>
        )}
        <div className="grounded">
          <ShieldCheck size={13} /> Grounded in recorded match data
        </div>
      </div>
    </section>
  );
}

function FanChat({
  messages,
  session,
  onLogin,
  addMessage,
}: {
  messages: ChatMessage[];
  session: Session | null;
  onLogin: () => void;
  addMessage: (message: ChatMessage) => void;
}) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (list.current) list.current.scrollTop = list.current.scrollHeight;
  }, [messages.length]);
  async function send(event: FormEvent) {
    event.preventDefault();
    if (!session) {
      onLogin();
      return;
    }
    if (!text.trim()) return;
    setBusy(true);
    setError("");
    try {
      const data = await matchRequest<{ message: ChatMessage }>("/chat", {
        method: "POST",
        token: session.token,
        body: { text },
      });
      addMessage(data.message);
      setText("");
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="card" id="chat">
      <SectionTitle
        icon={<MessageCircle size={19} />}
        action={
          <span className="chat-live">
            <span className="tiny-dot" /> Live
          </span>
        }
      >
        Fan chat
      </SectionTitle>
      <div
        className="chat-messages"
        ref={list}
        aria-label="Fan messages"
        role="log"
        aria-live="polite"
      >
        {messages.length === 0 ? (
          <div className="empty-state compact">
            <MessageCircle size={23} />
            <p>The stands are quiet.</p>
            <span>Start the conversation with a cheer!</span>
          </div>
        ) : (
          messages.map((message) => (
            <div className="chat-message" key={message.id}>
              <span className="avatar">{initial(message.name)}</span>
              <div>
                <div className="chat-author">
                  <strong>{message.name}</strong>
                  {message.role === "admin" && <ShieldCheck size={13} />}
                  <time>{timeLabel(message.created_at)}</time>
                </div>
                <p>{message.text}</p>
              </div>
            </div>
          ))
        )}
      </div>
      <div className="chat-compose">
        {error && <Notice error>{error}</Notice>}
        <form className="input-row" onSubmit={send}>
          <input
            aria-label="Chat message"
            placeholder={
              session ? "Type your message…" : "Join the fan conversation…"
            }
            value={text}
            onChange={(e) => setText(e.target.value)}
            maxLength={500}
          />
          <button
            aria-label="Send chat message"
            className="icon-button send-button"
            disabled={busy || (!!session && !text.trim())}
          >
            <Send size={17} />
          </button>
        </form>
        <div className="grounded">
          <ShieldCheck size={13} /> Moderated chat · 5 messages / 10 sec
        </div>
      </div>
    </section>
  );
}

function AuthDialog({
  mode,
  onClose,
  onSuccess,
  setMode,
}: {
  mode: "login" | "signup";
  onClose: () => void;
  onSuccess: (session: Session) => void;
  setMode: (mode: "login" | "signup") => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => {
      element?.close();
    };
  }, []);
  async function submit(event: FormEvent) {
    event.preventDefault();
    setLoading(true);
    setError("");
    try {
      const session = await request<Session>(`/api/auth/${mode}`, {
        method: "POST",
        body:
          mode === "signup" ? { name, email, password } : { email, password },
      });
      onSuccess(session);
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setLoading(false);
    }
  }
  return (
    <dialog
      className="auth-dialog"
      ref={dialog}
      aria-labelledby="auth-heading"
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
    >
      <div className="dialog-body">
        <button
          className="dialog-close icon-button"
          aria-label="Close"
          onClick={onClose}
        >
          <X size={21} />
        </button>
        <span className="dialog-icon">
          <UserRound size={26} />
        </span>
        <h2 id="auth-heading">
          {mode === "signup" ? "Join the game" : "Welcome back"}
        </h2>
        <p>
          {mode === "signup"
            ? "Create your fan account and start making predictions."
            : "Sign in to predict, chat and climb the leaderboard."}
        </p>
        <form onSubmit={submit}>
          {mode === "signup" && (
            <label>
              Name
              <input
                required
                autoComplete="name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                maxLength={80}
              />
            </label>
          )}
          <label>
            Email
            <input
              required
              type="email"
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </label>
          <label>
            Password
            <input
              required
              type="password"
              minLength={mode === "signup" ? 8 : 1}
              autoComplete={
                mode === "signup" ? "new-password" : "current-password"
              }
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          {error && <Notice error>{error}</Notice>}
          <button className="primary-button wide" disabled={loading}>
            {loading
              ? "Please wait…"
              : mode === "signup"
                ? "Create account"
                : "Sign in"}{" "}
            <ArrowRight size={16} />
          </button>
        </form>
        <div className="switch-auth">
          {mode === "signup" ? "Already have an account?" : "New to Krikbuzz?"}{" "}
          <button
            onClick={() => {
              setMode(mode === "signup" ? "login" : "signup");
              setError("");
            }}
          >
            {mode === "signup" ? "Sign in" : "Create account"}
          </button>
        </div>
      </div>
    </dialog>
  );
}

function AdminPanel({ session }: { session: Session }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function simulate(outcome?: string) {
    setBusy(true);
    setError("");
    try {
      await matchRequest("/simulate", {
        method: "POST",
        body: { outcome },
        token: session.token,
      });
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="card admin-card">
      <SectionTitle icon={<ShieldCheck size={19} />}>
        Admin controls
      </SectionTitle>
      <div className="admin-buttons">
        <button disabled={busy} onClick={() => void simulate()}>
          Next ball
        </button>
        <button disabled={busy} onClick={() => void simulate("W")}>
          Wicket
        </button>
        <button disabled={busy} onClick={() => void simulate("6")}>
          Six
        </button>
      </div>
      {error && <Notice error>{error}</Notice>}
    </section>
  );
}

function AIControlsPanel({ session }: { session: Session }) {
  const [controls, setControls] = useState<AIControls | null>(null);
  const [budget, setBudget] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    async function refresh() {
      try {
        const data = await matchRequest<AIControls>("/ai-controls", {
          token: session.token,
        });
        if (!cancelled) {
          setControls(data);
          setBudget((value) => value || String(data.daily_budget));
          setError("");
        }
      } catch (e) {
        if (!cancelled) setError(messageOf(e));
      }
    }
    void refresh();
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") void refresh();
    }, 5000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [session.token]);

  async function update(enabled: boolean, dailyBudget: number) {
    setBusy(true);
    setError("");
    try {
      const data = await matchRequest<AIControls>("/ai-controls", {
        method: "POST",
        token: session.token,
        body: { enabled, daily_budget: dailyBudget },
      });
      setControls(data);
      setBudget(String(data.daily_budget));
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="card ai-controls-card" id="ai-controls">
      <SectionTitle
        icon={<ShieldCheck size={19} />}
        action={<span className="small-label">ADMIN</span>}
      >
        AI controls
      </SectionTitle>
      <div className="ai-controls-content">
        {!controls ? (
          <p className="muted">Loading AI settings…</p>
        ) : (
          <>
            <div className="ai-control-status">
              <span
                className={`ai-state-dot ${controls.status === "active" ? "active" : ""}`}
              />
              {aiStatusLabels[controls.status]}
            </div>
            <div className="ai-control-metrics">
              <div>
                <strong>{controls.active_viewers}</strong>
                <span>Active viewers</span>
              </div>
              <div>
                <strong>
                  {controls.requests_today}/{controls.daily_budget}
                </strong>
                <span>Requests today</span>
              </div>
              <div>
                <strong>{controls.remaining}</strong>
                <span>Remaining</span>
              </div>
            </div>
            <div
              className="ai-budget-progress"
              aria-label="Daily AI budget used"
            >
              <span
                style={{
                  width: `${Math.min(100, (controls.requests_today / controls.daily_budget) * 100)}%`,
                }}
              />
            </div>
            <button
              className="primary-button wide"
              disabled={busy}
              onClick={() =>
                void update(!controls.enabled, controls.daily_budget)
              }
            >
              {controls.enabled
                ? "Pause AI commentary"
                : "Enable AI commentary"}
            </button>
            <form
              className="ai-budget-form"
              onSubmit={(event) => {
                event.preventDefault();
                void update(controls.enabled, Number(budget));
              }}
            >
              <label htmlFor="ai-budget">Daily request budget</label>
              <div className="input-row">
                <input
                  id="ai-budget"
                  type="number"
                  min={1}
                  max={100000}
                  required
                  value={budget}
                  onChange={(event) => setBudget(event.target.value)}
                />
                <button
                  className="primary-button"
                  disabled={busy || Number(budget) === controls.daily_budget}
                >
                  Save
                </button>
              </div>
            </form>
            <div className="ai-usage-breakdown">
              Commentary {controls.usage.commentary || 0} · Ask{" "}
              {controls.usage.ask || 0} · Moderation{" "}
              {controls.usage.moderation || 0} · Recaps{" "}
              {controls.usage.summary || 0}
            </div>
            <p className="ai-control-note">
              25% of budget reserved for chat and questions. Resets at midnight
              Pacific time. Background AI sleeps when no viewers are active.
            </p>
          </>
        )}
        {error && <Notice error>{error}</Notice>}
      </div>
    </section>
  );
}

function App() {
  const live = useLiveMatch();
  const { canInstall, install } = useInstall();
  const connected = live.connection === "live";
  const alerts = useWicketAlerts(connected);
  const [session, setSession] = useState<Session | null>(readSession);
  const [authMode, setAuthMode] = useState<"login" | "signup" | null>(null);
  const [predictions, setPredictions] = useState<Prediction[]>([]);
  const [mobileMenu, setMobileMenu] = useState(false);
  const [accountMenu, setAccountMenu] = useState(false);
  const latest = live.balls.at(-1);

  useEffect(() => {
    if (!session) return;
    const active = session;
    void request<{ user: Session["user"] }>("/api/auth/me", {
      token: active.token,
    })
      .then(({ user }) => {
        if (JSON.stringify(user) !== JSON.stringify(active.user)) {
          const refreshed = { token: active.token, user };
          setSession((current) => {
            if (current?.token !== active.token) return current;
            saveSession(refreshed);
            return refreshed;
          });
        }
      })
      .catch((error) => {
        if (error instanceof ApiError && error.status === 401) {
          saveSession(null);
          setSession((current) =>
            current?.token === active.token ? null : current,
          );
        }
      });
  }, [session]);

  useEffect(() => {
    let cancelled = false;
    if (!session) {
      setPredictions([]);
      return;
    }
    if (!connected) return;
    void matchRequest<{ predictions: Prediction[] }>("/predictions", {
      token: session.token,
    })
      .then((data) => {
        if (!cancelled) setPredictions(data.predictions);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [
    session,
    live.match?.next_prediction.innings,
    live.match?.next_prediction.over,
    latest?.over_complete,
    live.connection,
  ]);

  function signIn(value: Session) {
    saveSession(value);
    setSession(value);
    setAuthMode(null);
  }
  function signOut() {
    saveSession(null);
    setSession(null);
    setAccountMenu(false);
  }
  async function submitPrediction(bucket: Bucket) {
    if (!session || !live.match) return;
    const target = live.match.next_prediction;
    const data = await matchRequest<{ prediction: Prediction }>(
      "/predictions",
      { method: "POST", token: session.token, body: { ...target, bucket } },
    );
    setPredictions((current) => [
      data.prediction,
      ...current.filter((p) => p.id !== data.prediction.id),
    ]);
  }
  const status = {
    live: "Live",
    connecting: "Connecting",
    reconnecting: "Reconnecting",
    offline: "Offline",
  }[live.connection];
  const nav = connected ? [
    { name: "Live Match", href: "#top" },
    { name: "Predictions", href: "#predict" },
    { name: "Leaderboard", href: "#leaderboard" },
    { name: "Fan Chat", href: "#chat" },
  ] : [{ name: "Match", href: "#top" }, { name: "Scorecard", href: "#feed" }];
  return (
    <div id="top" className="app-shell">
      <header className="header">
        <div className="header-inner">
          <Brand />
          <nav
            className={`main-nav ${mobileMenu ? "expanded" : ""}`}
            aria-label="Main navigation"
          >
            {nav.map((link, i) => (
              <a
                key={link.href}
                className={i === 0 ? "nav-active" : ""}
                href={link.href}
                onClick={() => setMobileMenu(false)}
              >
                {link.name}
              </a>
            ))}
          </nav>
          <div className="header-actions">
            <span className={`connection ${live.connection}`} role="status">
              <span className="connection-dot" />
              {status}
            </span>
            {session ? (
              <div className="account">
                <button
                  className="account-button"
                  onClick={() => setAccountMenu(!accountMenu)}
                  aria-expanded={accountMenu}
                >
                  <span className="avatar">{initial(session.user.name)}</span>
                  <span className="account-name">{session.user.name}</span>
                  {session.user.role === "admin" && (
                    <span className="account-role">Admin</span>
                  )}
                  <ChevronDown size={15} />
                </button>
                {accountMenu && (
                  <button className="logout-button" onClick={signOut}>
                    <LogOut size={15} /> Sign out
                  </button>
                )}
              </div>
            ) : (
              <button
                className="header-signin"
                disabled={!connected}
                onClick={() => setAuthMode("login")}
              >
                <UserRound size={16} /> Sign in
              </button>
            )}
            <button
              className="mobile-toggle icon-button"
              aria-expanded={mobileMenu}
              aria-label="Toggle navigation"
              onClick={() => setMobileMenu(!mobileMenu)}
            >
              <Menu size={23} />
            </button>
          </div>
        </div>
      </header>
      <main className="page">
        <div className="page-heading">
          <div>
            <div className="page-kicker">
              <span className="kicker-icon">
                <Radio size={14} />
              </span>{" "}
              MATCH CENTRE <span className="kicker-separator" /> INTERNATIONAL
              DEMO
            </div>
            <h1>
              India vs Australia<span>.</span>
            </h1>
            <p>Follow the action, make your calls, and join the fans.</p>
          </div>
          <div className="heading-actions">
            {canInstall && <button className="install-button" onClick={install}><Download size={16} /> Install app</button>}
            <button className={`wicket-alert-button ${alerts.subscribed ? "enabled" : ""}`} aria-pressed={alerts.subscribed} title="Receive a notification for every demo wicket, even when the app is closed" disabled={alerts.disabled} onClick={alerts.toggle}>
              {alerts.subscribed ? <BellRing size={16} /> : <Bell size={16} />} {alerts.busy ? "Updating…" : alerts.subscribed ? "Alerts on" : "Wicket alerts"}
            </button>
            <span className="demo-label"><Flame size={17} /> Always-live demo</span>
          </div>
        </div>
        {alerts.message && <div className="wicket-alert-message" role="status">{alerts.message}</div>}
        {!connected && live.match && <div className="offline-banner" role="status">
          <WifiOff size={21} />
          <div><strong>{live.connection === "offline" ? "Offline scorecard" : live.replayRemaining > 0 ? "Catching up · latest score" : "Connecting · saved scorecard"}</strong>
            <p>{live.savedAt && <>Last saved {new Date(live.savedAt).toLocaleString()}. </>}{live.connection !== "offline" && live.replayRemaining > 0 ? `${live.replayRemaining.toLocaleString()} missed deliveries remaining. Live updates resume when replay finishes.` : "Live updates and interactive features resume when you reconnect."}</p></div>
        </div>}
        {live.error && !live.match && <Notice error>{live.error}</Notice>}
        {live.match ? (
          <>
            <Scoreboard match={live.match} connected={connected} />
            <div className={`dashboard-grid ${connected ? "" : "offline-grid"}`}>
              <div className="main-column">
                <div className="match-insights card">
                  <div>
                    <div className="insight-label">
                      <Clock3 size={15} /> At the crease
                    </div>
                    {live.match.scoreboard.batters
                      .filter((b) => b.active)
                      .map((b) => (
                        <div className="insight-player" key={b.name}>
                          <span>
                            {b.name}
                            {b.striker ? " *" : ""}
                          </span>
                          <strong>
                            {b.runs} <small>({b.balls})</small>
                          </strong>
                        </div>
                      ))}
                    {live.match.scoreboard.completed && (
                      <span className="muted">Innings completed</span>
                    )}
                  </div>
                  <div>
                    <div className="insight-label">
                      <ArrowDownRight size={15} /> Bowling
                    </div>
                    {live.match.scoreboard.bowlers
                      .filter((b) => b.active)
                      .map((b) => (
                        <div className="insight-player" key={b.name}>
                          <span>{b.name}</span>
                          <strong>
                            {b.wickets}/{b.runs} <small>({b.overs})</small>
                          </strong>
                        </div>
                      ))}
                    <div className="insight-subtext">
                      {connected ? "All stats update every ball." : "Stats from the saved scorecard."}
                    </div>
                  </div>
                </div>
                <LiveFeed
                  balls={live.balls}
                  score={live.match.scoreboard}
                  summary={live.summary}
                  aiStatus={live.match.ai_status}
                  connected={connected}
                />
                {connected && <Leaderboard leaders={live.leaders} session={session} />}
              </div>
              {connected && <aside className="side-column">
                <PredictionCard
                  key={`${live.match.next_prediction.innings}-${live.match.next_prediction.over}`}
                  target={live.match.next_prediction}
                  session={session}
                  predictions={predictions}
                  onLogin={() => setAuthMode("login")}
                  onSubmit={submitPrediction}
                />
                <AskMatch aiEnabled={live.match.ai_enabled} session={session} />
                <FanChat
                  messages={live.messages}
                  session={session}
                  onLogin={() => setAuthMode("login")}
                  addMessage={live.addMessage}
                />
                {session?.user.role === "admin" && (
                  <>
                    <AdminPanel session={session} />
                    <AIControlsPanel session={session} />
                  </>
                )}
              </aside>}
            </div>
          </>
        ) : (
          <div className="loading-card" role="status">
            {live.connection === "offline" ? <><WifiOff size={28} /><h2>No saved scorecard yet</h2><p>Connect to the match once to make the scorecard available offline.</p></> : <><span className="spinner" /><h2>Connecting to the match…</h2><p>The live scoreboard will appear here shortly.</p></>}
          </div>
        )}
        <footer>
          <Brand />
          <p>Simulated cricket match · Live scores · AI-assisted commentary</p>
          <a href="#top">Back to top ↑</a>
        </footer>
      </main>
      {authMode && connected && (
        <AuthDialog
          mode={authMode}
          setMode={setAuthMode}
          onClose={() => setAuthMode(null)}
          onSuccess={signIn}
        />
      )}
    </div>
  );
}

export default App;
