import { useEffect, useRef, useState } from "react";
import { matchRequest, socketUrl } from "./api";
import { readOfflineScore, saveOfflineScore } from "./offlineScore";
import type {
  Ball,
  ChatMessage,
  Leader,
  LiveEvent,
  Match,
  Summary,
} from "./types";

export type Connection = "connecting" | "live" | "reconnecting" | "offline";

function mergeMessages(current: ChatMessage[], incoming: ChatMessage[]) {
  return [
    ...new Map(
      [...current, ...incoming].map((message) => [message.id, message]),
    ).values(),
  ]
    .sort((a, b) => a.id - b.id)
    .slice(-100);
}

export function useLiveMatch() {
  const [cached] = useState(readOfflineScore);
  const [match, setMatch] = useState<Match | null>(cached?.match ?? null);
  const [balls, setBalls] = useState<Ball[]>(cached?.balls ?? []);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [leaders, setLeaders] = useState<Leader[]>([]);
  const [summary, setSummary] = useState<Summary | null>(cached?.match.summary ?? null);
  const [connection, setConnection] = useState<Connection>(navigator.onLine ? "connecting" : "offline");
  const [savedAt, setSavedAt] = useState<string | null>(cached?.savedAt ?? null);
  const [error, setError] = useState("");
  const cursor = useRef(cached?.match.last_seq ?? 0);
  const leaderVersion = useRef(0);

  useEffect(() => {
    if (match && savedAt) saveOfflineScore({ match: { ...match, summary }, balls, savedAt });
  }, [match, balls, summary, savedAt]);

  useEffect(() => {
    let stopped = false;
    let socket: WebSocket | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let delay = 500;
    let initialized = false;
    let initializing = false;

    function sendActivity() {
      if (socket?.readyState === WebSocket.OPEN) {
        socket.send(
          JSON.stringify({
            type: "activity",
            active: document.visibilityState === "visible",
          }),
        );
      }
    }

    function refreshAIStatus() {
      if (!navigator.onLine || socket?.readyState !== WebSocket.OPEN || document.visibilityState !== "visible") return;
      void matchRequest<Match>()
        .then((data) => {
          if (!stopped)
            setMatch((current) =>
              current
                ? {
                    ...current,
                    ai_status: data.ai_status,
                    active_viewers: data.active_viewers,
                    ai_enabled: data.ai_enabled,
                  }
                : current,
            );
        })
        .catch(() => undefined);
    }

    function refreshAuxiliary() {
      const version = leaderVersion.current;
      void matchRequest<{ messages: ChatMessage[] }>("/chat")
        .then((data) => {
          if (!stopped)
            setMessages((current) => mergeMessages(current, data.messages));
        })
        .catch(() => undefined);
      void matchRequest<{ leaderboard: Leader[] }>("/leaderboard")
        .then((data) => {
          if (!stopped && version === leaderVersion.current)
            setLeaders(data.leaderboard);
        })
        .catch(() => undefined);
      void matchRequest<Match>()
        .then((data) => {
          if (!stopped && data.summary)
            setSummary((current) =>
              !current ||
              data.summary!.innings > current.innings ||
              (data.summary!.innings === current.innings &&
                data.summary!.source === "gemini")
                ? data.summary
                : current,
            );
        })
        .catch(() => undefined);
    }

    function handleEvent(event: LiveEvent) {
      if (event.type === "ball") {
        if (event.seq <= cursor.current) return;
        if (event.seq !== cursor.current + 1) {
          socket?.close();
          return;
        }
        cursor.current = event.seq;
        setSavedAt(new Date().toISOString());
        setBalls((current) => [...current, event].slice(-120));
        setMatch((current) =>
          current
            ? {
                ...current,
                last_seq: event.seq,
                scoreboard: event.scoreboard,
                next_prediction: event.next_prediction,
              }
            : current,
        );
      } else if (event.type === "commentary") {
        setBalls((current) =>
          current.map((ball) =>
            ball.seq === event.ball_seq
              ? {
                  ...ball,
                  commentary: event.commentary,
                  commentary_source: event.source,
                }
              : ball,
          ),
        );
      } else if (event.type === "chat") {
        setMessages((current) => mergeMessages(current, [event.message]));
      } else if (event.type === "leaderboard") {
        leaderVersion.current += 1;
        setLeaders(event.leaderboard);
      } else if (event.type === "summary") {
        setSummary((current) =>
          !current || event.summary.innings >= current.innings
            ? event.summary
            : current,
        );
      }
    }

    function connect() {
      if (stopped || !navigator.onLine || socket) return;
      const active = new WebSocket(socketUrl(cursor.current));
      socket = active;
      active.onopen = () => {
        if (stopped || socket !== active) return;
        delay = 500;
        setConnection("live");
        setError("");
        sendActivity();
        refreshAIStatus();
        refreshAuxiliary();
      };
      active.onmessage = (message) => {
        if (!stopped && socket === active) {
          try {
            handleEvent(JSON.parse(message.data) as LiveEvent);
          } catch {
            socket?.close();
          }
        }
      };
      active.onclose = () => {
        if (stopped || socket !== active) return;
        socket = null;
        setConnection(navigator.onLine ? "reconnecting" : "offline");
        if (navigator.onLine) timer = setTimeout(connect, delay);
        delay = Math.min(delay * 2, 8000);
      };
      active.onerror = () => active.close();
    }

    async function initialize() {
      if (stopped || initializing || !navigator.onLine) return;
      initializing = true;
      try {
        const snapshot = await matchRequest<Match>();
        const resume = cached && cursor.current <= snapshot.last_seq;
        const history = await matchRequest<{ balls: Ball[] }>(
          `/balls?since=${resume ? cursor.current : Math.max(0, snapshot.last_seq - 100)}`,
        );
        if (stopped) return;
        const latest = history.balls.at(-1);
        cursor.current = latest?.seq ?? snapshot.last_seq;
        setMatch(
          latest
            ? {
                ...snapshot,
                last_seq: latest.seq,
                scoreboard: latest.scoreboard,
                next_prediction: latest.next_prediction,
              }
            : snapshot,
        );
        setBalls((current) => [...(resume ? current : []), ...history.balls].slice(-120));
        setSummary(snapshot.summary);
        setSavedAt(new Date().toISOString());
        initialized = true;
        setError("");
        connect();
      } catch {
        if (stopped) return;
        setError("Unable to reach the match server. Retrying automatically…");
        setConnection(navigator.onLine ? "reconnecting" : "offline");
        if (navigator.onLine) timer = setTimeout(initialize, 2000);
      } finally {
        initializing = false;
      }
    }

    void initialize();
    const heartbeat = setInterval(() => {
      sendActivity();
      refreshAIStatus();
    }, 15000);
    document.addEventListener("visibilitychange", sendActivity);
    const offline = () => {
      clearTimeout(timer);
      setConnection("offline");
      const active = socket;
      socket = null;
      active?.close();
    };
    const online = () => {
      clearTimeout(timer);
      setConnection("reconnecting");
      if (initialized) connect();
      else void initialize();
    };
    window.addEventListener("offline", offline);
    window.addEventListener("online", online);
    return () => {
      stopped = true;
      clearTimeout(timer);
      clearInterval(heartbeat);
      socket?.close();
      window.removeEventListener("offline", offline);
      window.removeEventListener("online", online);
      document.removeEventListener("visibilitychange", sendActivity);
    };
  }, []);

  return {
    match,
    balls,
    messages,
    leaders,
    summary,
    connection,
    savedAt,
    error,
    addMessage: (message: ChatMessage) =>
      setMessages((current) => mergeMessages(current, [message])),
  };
}
