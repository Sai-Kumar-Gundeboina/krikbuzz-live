import type { Ball, Match } from "./types";

const key = "krikbuzz-offline-score-v1";

export type OfflineScore = { match: Match; balls: Ball[]; savedAt: string; replaySeq?: number };

export function readOfflineScore(storage?: Pick<Storage, "getItem">): OfflineScore | null {
  try {
    const data = JSON.parse((storage ?? localStorage).getItem(key) || "null") as OfflineScore | null;
    const score = data?.match?.scoreboard;
    if (!data || data.match?.id !== "demo" ||
        !Number.isSafeInteger(data.match.last_seq) || data.match.last_seq < 0 ||
        (data.replaySeq !== undefined && (!Number.isSafeInteger(data.replaySeq) || data.replaySeq < 0 || data.replaySeq > data.match.last_seq)) ||
        !score || !Number.isFinite(score.run_rate) ||
        !Array.isArray(score.batters) || !Array.isArray(score.bowlers) ||
        !Array.isArray(score.this_over) || !Array.isArray(data.balls) ||
        !data.match.next_prediction || !Number.isFinite(Date.parse(data.savedAt))) return null;
    return data;
  } catch {
    return null;
  }
}

export function saveOfflineScore(snapshot: OfflineScore, storage?: Pick<Storage, "getItem" | "setItem">) {
  try {
    const target = storage ?? localStorage;
    const previous = readOfflineScore(target);
    if (previous && Date.parse(previous.savedAt) > Date.parse(snapshot.savedAt)) return;
    target.setItem(key, JSON.stringify({ ...snapshot, balls: snapshot.balls.slice(-40) }));
  } catch {
    // Storage can be unavailable or full. Live match updates still work.
  }
}
