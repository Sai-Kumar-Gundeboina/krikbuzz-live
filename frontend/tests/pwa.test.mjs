import test from "node:test";
import assert from "node:assert/strict";
import vm from "node:vm";
import { readOfflineScore, saveOfflineScore } from "../src/offlineScore.ts";
import { serviceWorker } from "../serviceWorker.ts";
import { replayPages, BALL_PAGE_SIZE } from "../src/replay.ts";

function storage() {
  const values = new Map();
  return { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, value) };
}

test("offline scorecard retains the checkpoint, full scoreboard and bounded recent balls", () => {
  const target = storage();
  const snapshot = {
    match: { id: "demo", last_seq: 100, next_prediction: { innings: 1, over: 5 },
      scoreboard: { run_rate: 7, batters: [], bowlers: [], this_over: [], runs: 41, wickets: 2, overs: "5.5" } },
    savedAt: "2026-12-26T05:00:00Z",
    balls: Array.from({ length: 100 }, (_, i) => ({ seq: i + 1 })),
  };
  saveOfflineScore(snapshot, target);
  assert.deepEqual(readOfflineScore(target), { ...snapshot, balls: snapshot.balls.slice(-40) });
  saveOfflineScore({ ...snapshot, savedAt: "2026-12-26T04:00:00Z" }, target);
  assert.equal(readOfflineScore(target).savedAt, snapshot.savedAt);
  assert.equal(readOfflineScore({ getItem: () => "bad JSON" }), null);
  assert.equal(readOfflineScore({ getItem: () => { throw Error("storage denied"); } }), null);
  // A current score and an incomplete replay checkpoint can safely coexist.
  saveOfflineScore({ ...snapshot, replaySeq: 25, balls: snapshot.balls.slice(0, 25) }, target);
  assert.equal(readOfflineScore(target).match.last_seq, 100);
  assert.equal(readOfflineScore(target).replaySeq, 25);
});

test("35,000 missed deliveries are replayed sequentially in bounded pages", async () => {
  const end = 50000;
  let cursor = 15000;
  let pages = 0;
  await replayPages(cursor, end, async (since, until, limit) => {
    assert.equal(since, cursor);
    assert.equal(until, end);
    assert.equal(limit, BALL_PAGE_SIZE);
    return Array.from({ length: Math.min(limit, end - since) }, (_, i) => ({ seq: since + i + 1 }));
  }, (balls, last) => {
    assert.equal(balls[0].seq, cursor + 1);
    assert.equal(balls.at(-1).seq, last);
    assert.ok(balls.length <= BALL_PAGE_SIZE);
    cursor = last;
    pages++;
  });
  assert.equal(cursor, end);
  assert.equal(pages, 140);
});

test("failed or cancelled pages leave the last accepted checkpoint intact", async () => {
  let cursor = 0;
  const accept = (_, last) => { cursor = last; };
  await assert.rejects(replayPages(0, 300, async (since) => {
    if (since === 0) return Array.from({ length: 250 }, (_, i) => ({ seq: i + 1 }));
    return [{ seq: since + 2 }];
  }, accept), /out of order/);
  assert.equal(cursor, 250);
  const controller = new AbortController();
  await assert.rejects(replayPages(cursor, 300, async () => {
    controller.abort();
    return [{ seq: 251 }];
  }, accept, controller.signal), /aborted/i);
  assert.equal(cursor, 250);
  await replayPages(cursor, 300, async (since, end) =>
    Array.from({ length: end - since }, (_, i) => ({ seq: since + i + 1 })), accept);
  assert.equal(cursor, 300);
});

test("service worker precaches the shell, serves it offline, and bypasses private and API requests", async () => {
  const handlers = {};
  const entries = new Map();
  const deleted = [];
  const shell = ["/index.html", "/assets/app.js", "/manifest.webmanifest"];
  const cache = {
    addAll: async (requests) => { for (const request of requests) entries.set(request.url, `cached:${request.url}`); },
    match: async (path) => entries.get(path),
  };
  vm.runInNewContext(serviceWorker(shell, "test"), {
    self: { location: { origin: "https://example.test" }, addEventListener: (type, handler) => { handlers[type] = handler; },
      skipWaiting: async () => {}, clients: { claim: async () => {} } },
    caches: { open: async () => cache, keys: async () => ["krikbuzz-shell-old", "krikbuzz-shell-test", "unrelated"],
      delete: async (name) => { deleted.push(name); } },
    Request: class { constructor(url) { this.url = url; } },
    URL, Response, fetch: async () => { throw Error("offline"); },
  });
  for (const type of ["install", "activate"]) {
    let finished;
    handlers[type]({ waitUntil: (promise) => { finished = promise; } });
    await finished;
  }
  assert.deepEqual([...entries.keys()], shell);
  assert.deepEqual(deleted, ["krikbuzz-shell-old"]);
  function dispatch(path, { method = "GET", mode = "cors", auth = false } = {}) {
    let result;
    handlers.fetch({ request: { url: `https://example.test${path}`, method, mode, headers: { has: () => auth } },
      respondWith: (promise) => { result = promise; } });
    return result;
  }
  assert.equal(await dispatch("/", { mode: "navigate" }), "cached:/index.html");
  assert.equal(await dispatch("/assets/app.js"), "cached:/assets/app.js");
  assert.equal(dispatch("/api/matches/demo"), undefined);
  assert.equal(dispatch("/ws"), undefined);
  assert.equal(dispatch("/assets/app.js", { auth: true }), undefined);
  assert.equal(dispatch("/api/matches/demo/chat", { method: "POST" }), undefined);
});

test("wicket push displays a distinct notification and clicking opens the match", async () => {
  const handlers = {};
  const shown = [];
  const opened = [];
  vm.runInNewContext(serviceWorker([], "test"), {
    self: { location: { origin: "https://example.test" }, addEventListener: (type, handler) => { handlers[type] = handler; },
      registration: { showNotification: async (title, options) => shown.push({ title, options }) },
      clients: { matchAll: async () => [], openWindow: async (url) => opened.push(url) } },
    URL,
  });
  let finished;
  handlers.push({ data: { json: () => ({ type: "wicket", seq: 49, title: "Wicket! Rohit Sharma is out", body: "IND 42/2" }) },
    waitUntil: (promise) => { finished = promise; } });
  await finished;
  assert.equal(shown[0].title, "Wicket! Rohit Sharma is out");
  assert.equal(shown[0].options.tag, "wicket-49");
  assert.equal(shown[0].options.body, "IND 42/2");
  let closed = false;
  handlers.notificationclick({ notification: { close: () => { closed = true; } }, waitUntil: (promise) => { finished = promise; } });
  await finished;
  assert.equal(closed, true);
  assert.deepEqual(opened, ["https://example.test/#top"]);
});
