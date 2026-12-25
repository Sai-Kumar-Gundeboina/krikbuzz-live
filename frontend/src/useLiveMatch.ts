import { useEffect, useRef, useState } from "react";
import { matchRequest, socketUrl } from "./api";
import type {
  Ball,
  ChatMessage,
  Leader,
  LiveEvent,
  Match,
  Summary,
} from "./types";

type Connection = "connecting" | "live" | "reconnecting" | "offline";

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
  const [match, setMatch] = useState<Match | null>(null);
  const [balls, setBalls] = useState<Ball[]>([]);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [leaders, setLeaders] = useState<Leader[]>([]);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [connection, setConnection] = useState<Connection>("connecting");
  const [error, setError] = useState("");
  const cursor = useRef(0);
  const leaderVersion = useRef(0);

  useEffect(() => {
    let stopped = false;
    let socket: WebSocket | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let delay = 500;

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
      if (document.visibilityState !== "visible") return;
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
      if (stopped) return;
      socket = new WebSocket(socketUrl(cursor.current));
      socket.onopen = () => {
        if (stopped) return;
        delay = 500;
        setConnection("live");
        setError("");
        sendActivity();
        refreshAIStatus();
        refreshAuxiliary();
      };
      socket.onmessage = (message) => {
        if (!stopped) {
          try {
            handleEvent(JSON.parse(message.data) as LiveEvent);
          } catch {
            socket?.close();
          }
        }
      };
      socket.onclose = () => {
        if (stopped) return;
        setConnection(navigator.onLine ? "reconnecting" : "offline");
        timer = setTimeout(connect, delay);
        delay = Math.min(delay * 2, 8000);
      };
      socket.onerror = () => socket?.close();
    }

    async function initialize() {
      try {
        const snapshot = await matchRequest<Match>();
        const history = await matchRequest<{ balls: Ball[] }>(
          `/balls?since=${Math.max(0, snapshot.last_seq - 100)}`,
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
        setBalls(history.balls.slice(-120));
        setSummary(snapshot.summary);
        setError("");
        connect();
      } catch {
        if (stopped) return;
        setError("Unable to reach the match server. Retrying automatically…");
        setConnection(navigator.onLine ? "reconnecting" : "offline");
        timer = setTimeout(initialize, 2000);
      }
    }

    void initialize();
    const heartbeat = setInterval(() => {
      sendActivity();
      refreshAIStatus();
    }, 15000);
    document.addEventListener("visibilitychange", sendActivity);
    const offline = () => {
      setConnection("offline");
      socket?.close();
    };
    window.addEventListener("offline", offline);
    return () => {
      stopped = true;
      clearTimeout(timer);
      clearInterval(heartbeat);
      socket?.close();
      window.removeEventListener("offline", offline);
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
    error,
    addMessage: (message: ChatMessage) =>
      setMessages((current) => mergeMessages(current, [message])),
  };
}
