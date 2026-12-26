# Krikbuzz Live

A mobile-first, always-live cricket match centre. FastAPI runs a persistent five-over demo simulation, SQLite stores every delivery, and React consumes sequenced REST and WebSocket events. Gemini from Google AI Studio provides viewer-aware commentary, grounded match analytics through safely validated SQL, chat moderation and innings-highlight prioritization when configured.

**Live demo:** [krikbuzz.saikumargundeboina.com](https://krikbuzz.saikumargundeboina.com)

## Run locally

From the repository root, create an isolated Python environment and install the requirements.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

On macOS/Linux, use `source .venv/bin/activate`, `pip install -r backend/requirements.txt`, and `cp -n .env.example .env`.

Enter your Google AI Studio API key in `GEMINI_API_KEY` in the root `.env`. Set `ADMIN_EMAIL` and `ADMIN_PASSWORD` to create the designated administrator on the first startup. The password must contain at least eight characters. The remaining defaults work locally. A random JWT signing secret is persisted in SQLite if `JWT_SECRET` is empty.

Start the backend in one terminal:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Start the frontend in another terminal:

```powershell
cd frontend
npm ci
npm run dev
```

Open [http://localhost:5173](http://localhost:5173). The backend API documentation is at [http://localhost:8000/docs](http://localhost:8000/docs).

Alternatively, `npm run build` from `frontend` followed by starting FastAPI serves the production website directly from [http://localhost:8000](http://localhost:8000). The root `docker-compose.yml` does both builds and persists the match database in a volume with `docker compose up --build`.

## API contract

| Method | Path | Auth |
| --- | --- | --- |
| GET | `/api/health` | Public |
| POST | `/api/auth/signup` | Public |
| POST | `/api/auth/login` | Public |
| GET | `/api/auth/me` | Bearer |
| GET | `/api/matches` | Public |
| GET | `/api/matches/demo` | Public |
| GET | `/api/matches/demo/balls?since=0` | Public |
| WS | `/ws?matchId=demo&since=0` | Public |
| POST | `/api/matches/demo/predictions` | Bearer |
| GET | `/api/matches/demo/predictions` | Bearer |
| GET | `/api/matches/demo/leaderboard` | Public |
| GET | `/api/matches/demo/chat` | Public |
| POST | `/api/matches/demo/chat` | Bearer |
| POST | `/api/matches/demo/ask` | Public |
| POST | `/api/matches/demo/simulate` | Admin Bearer |
| GET / POST | `/api/matches/demo/ai-controls` | Admin Bearer |

The current prediction target is the `next_prediction` object in a match snapshot and each ball event. Use its `innings` and `over` fields together with `bucket` (`0-5`, `6-10`, or `11+`). Overs are one-based; `innings` is a strictly increasing internal innings ID across demo cycles. Both the first delivery of an over and an illegal delivery lock that over. A completed or innings-ending partial over is settled atomically with its last ball. Predictions for an unplayed over become void.

The simulate route accepts an optional `{ "outcome": "W" }` body for a specific demonstration delivery (valid outcomes `0`, `1`, `2`, `3`, `4`, `6`, `W`, `WD`, `NB`), or generates a random delivery with an empty body.

## Architecture

```mermaid
flowchart LR
  React -->|REST and WebSocket| FastAPI
  Simulator --> Engine[Cricket engine]
  FastAPI --> SQLite[(SQLite WAL)]
  Engine --> SQLite
  SQLite -->|Committed deliveries| Hub[WebSocket hub]
  Hub --> React
  Engine -->|Async work| AI[Gemini]
  AI --> SQLite
  AI --> Hub
```

- Native SQLite with a versioned schema, WAL and indexed delivery history. All state and prediction mutations happen in transactions on a single event-loop-owned connection. This deployment deliberately uses one FastAPI worker and one simulator.
- The simulator generates a delivery every 2.5 seconds by default, across two innings and continuous match cycles. Wides/no-balls score extras without incrementing legal balls. Run rate uses `runs * 6 / legal_balls`.
- Ball `seq` is a database-assigned integer, never reset between innings or matches. Registration and the replay snapshot read are synchronous with respect to the event loop. New balls wait in each connection's bounded queue during replay. Slow consumers can reconnect from their last received sequence. Live events are serialized once before fan-out.
- Passwords are salted PBKDF2-HMAC-SHA256 hashes with 600,000 rounds. Signed HS256 JWTs expire after seven days. Roles are stored and checked in the database. Public signup always creates a fan.
- Predictions use unique constraints and a transaction to check the open over, insert the prediction and settle all pending records only once. A leaderboard is calculated from settled predictions.
- Chat attempts are persisted in a rolling ten-second window. A local abuse filter and Gemini moderation run before messages are committed. Rejected messages return `422`; rate-limited requests return `429`.
- AI commentary is requested only after the ball is committed and broadcast and while viewers are active. Visible browser tabs send an activity heartbeat every 15 seconds; inactivity expires after 60 seconds. Admins can pause background AI and configure a persistent daily request budget, which resets at midnight Pacific time. A quarter of the budget is reserved for interactive questions and moderation. A background worker batches deliveries; each delivery immediately has a factual fallback line. A successful Gemini line is persisted and sent as a `commentary` event referencing `ball_seq`.
- Ask the Match creates a disposable SQLite snapshot containing only current match batting, bowling, innings and deliveries. Gemini generates a single SELECT query over this allowlisted schema. SQLGlot validates the query, SQLite enforces read-only execution with an authorizer and work limit, and the server renders the actual rows. No user accounts, chat or credentials enter the snapshot. Common statistical questions have a deterministic SQL fallback, including threshold questions such as “who scored more than 20?”
- Voice Ask the Match uses the browser's Web Speech API. Fans can tap the microphone, speak an English question, and receive the same grounded SQL answer. A Listen button reads the response aloud using native speech synthesis. Microphone permission is requested only when activated, and browsers without speech recognition retain typed input.
- Installable PWA: open the match centre over HTTPS and let a score load once. Use Install app (where supported), or your browser's install/add-to-home-screen menu. The service worker caches the versioned application shell, and local storage saves the last public scorecard with its sequence and timestamp. Offline, the scoreboard and batting/bowling tables remain available. Reconnect to resume missed-ball replay and live features. API calls are always sent to the server. Run `npm --prefix frontend run test:pwa` to test offline cache and service-worker behavior.
- Wicket alerts: tap Wicket alerts and allow browser notifications. The device subscription and the server's VAPID identity persist in SQLite. After each committed wicket, an independent bounded worker sends encrypted Web Push alerts to opted-in browsers, without spending AI quota. Tap Alerts on to unsubscribe. On iOS/iPadOS, add the app to the Home Screen before enabling alerts. Push delivery needs browser and OS support. Notification clicks open the match centre.
- When a Gemini key is absent or the provider is temporarily unavailable, the app continues using local moderation and deterministic verified answers/commentary. The UI identifies whether Gemini is configured. The default model is configurable via `GEMINI_MODEL`.

## Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s backend/tests -v
cd frontend
npm run build
```

The tests use disposable databases and a local Uvicorn server. They cover extras and legal overs, match looping, prediction scoring, persistent sequence recovery, password/JWT validation, auth roles, the required API contract, 50 simultaneous WebSocket clients, replay ordering, live-after-replay delivery, moderation, chat rate limits and match-grounded answers.

## Deployment

The live hackathon deployment uses a single EC2 instance in Hyderabad with Cloudflare Tunnel providing the public HTTPS and WSS endpoint. FastAPI serves the production React assets on the same origin, and SQLite uses a persistent Docker volume. See [the Cloudflare deployment guide](deploy/cloudflare/README.md) for the production topology and update process. An alternative split AWS deployment is documented in [the AWS deployment guide](deploy/aws/README.md).

The Python/SQLite service needs an always-on process and persistent disk or volume. Deploy the supplied Docker image to an AWS EC2 instance or another long-running container host, with HTTPS and WebSocket upgrades forwarded to port 8000. A single container can also serve the frontend, eliminating the need for split hosting. Run one Uvicorn worker until shared storage and a cross-instance event bus are introduced.

Official documentation: [Vercel backend deployment](https://vercel.com/docs/frameworks/backend), [Amplify Hosting](https://docs.aws.amazon.com/amplify/latest/userguide/welcome.html), [Gemini API model catalog](https://ai.google.dev/gemini-api/docs/models).

## Hackathon walkthrough

1. Open two browser windows and watch the same balls arrive.
2. Sign up to the app, then lock a prediction for the next over. The leaderboard updates automatically after settlement.
3. Post a chat message and demonstrate the moderation and rate-limit responses.
4. Ask who has the most runs, then ask about an unsupported topic to demonstrate grounding and refusal.
5. Disconnect a WebSocket client and reconnect from its last sequence; both clients regain the same ordered feed.
6. Sign in as the administrator and trigger a wicket or six from Admin controls.

At 100,000 simultaneous fans, a single process would be limited by socket count, per-client buffers and network throughput. Split the simulator into one producer, move transactions to PostgreSQL, and distribute committed events through Redis pub/sub or streams to multiple WebSocket hubs. Each hub can reconstruct missed balls from the shared delivery store. Keep the same sequence and reconnect protocol.
