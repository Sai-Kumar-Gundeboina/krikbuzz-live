# Krikbuzz Live

A mobile-first, always-live cricket match centre. FastAPI runs a persistent five-over demo simulation, SQLite stores every delivery, and React consumes sequenced REST and WebSocket events. Gemini from Google AI Studio provides viewer-aware commentary, grounded match analytics through safely validated SQL, chat moderation and innings-highlight prioritization when configured.

**Live demo:** [krikbuzz.saikumargundeboina.com](https://krikbuzz.saikumargundeboina.com)

**Repository:** [Sai-Kumar-Gundeboina/krikbuzz-live](https://github.com/Sai-Kumar-Gundeboina/krikbuzz-live)

**System design:** [ARCHITECTURE.md](ARCHITECTURE.md)

Built for India AI Open, Round 2 (Full Stack Developer — Build). The India vs Australia match is simulated and continuously loops; it uses no external cricket feed.

## Run locally

Prerequisites: Python 3.13, Node.js 22 (including npm), and optionally Docker and a Google AI Studio API key.

From the repository root, create an isolated Python environment and install the requirements.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

On macOS/Linux, use `source .venv/bin/activate`, `pip install -r backend/requirements.txt`, and `cp -n .env.example .env`.

Enter your Google AI Studio API key in `GEMINI_API_KEY` in the root `.env`. Set `ADMIN_EMAIL` and `ADMIN_PASSWORD` to create the designated administrator on the first startup. The password must contain at least eight characters. The remaining defaults work locally. A random JWT signing secret is persisted in SQLite if `JWT_SECRET` is empty.

### Environment configuration

The tracked [.env.example](.env.example) is the backend configuration template. Copy it to `.env` and edit that ignored file.

| Variable | Default / purpose |
| --- | --- |
| `DATABASE_PATH` | `data/krikbuzz.sqlite3` — persistent database |
| `BALL_INTERVAL_SECONDS` | `2.5` — interval between deliveries |
| `OVERS_PER_INNINGS` | `5` — legal overs per demo innings |
| `JWT_SECRET` | Empty — generate and persist a signing secret automatically |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | Empty — configure only for the designated administrator |
| `GEMINI_API_KEY` | Empty — enables Gemini when configured |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` — configurable model identifier |
| `AI_DAILY_BUDGET` | `200` — application-level daily Gemini request budget |
| `FRONTEND_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` — CORS origins |
| `SIMULATOR_ENABLED` | `true` — set to `false` for isolated manual simulation testing |

For a separately hosted frontend, copy [frontend/.env.example](frontend/.env.example) and set `VITE_API_URL` to the backend HTTPS origin. Leave it empty for the same-origin deployment. Keep actual API keys, signing secrets, admin credentials, and databases outside Git.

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

## Test logins

The public live match, leaderboard, commentary and Ask the Match can be reviewed without signing in. Select **Sign in → Create account** to register a fan for predictions and chat; the same account can then sign in again.

For a fresh local database, use these example accounts to reproduce the integration tests. They are disposable local-only test credentials.

| Role | Email | Password | Setup |
| --- | --- | --- | --- |
| Fan | `fan@example.com` | `password123` | Register with the name `Fan` through the UI or signup API |
| Admin | `admin@example.com` | `adminpass123` | Set `ADMIN_EMAIL` and `ADMIN_PASSWORD` in the local `.env` before starting the backend |

Admin accounts can force a delivery and manage background AI requests. Signup always assigns the fan role. Production administrator credentials are supplied privately through server environment configuration.

## Feature status

| Brief item | Status | Implementation |
| --- | --- | --- |
| M1 — Auth and roles | Implemented | Signup, login, bearer tokens, enforced fan/admin permissions |
| M2 — Live feed | Implemented | Persistent sequenced deliveries, legal-ball scoring, wides/no-balls, run rate and live scorecard |
| M3 — Realtime | Implemented | WebSocket fan-out, bounded paginated history, ordered missed-ball replay and reconnect; verified on the public link with 50 clients |
| M4 — Predictions | Implemented | One locked prediction per over, 10/3/0 points, transactional settlement, live leaderboard |
| M5 — Fan chat | Implemented | Live messages, five attempts per ten seconds, Gemini and local moderation; blocked messages return 422 |
| M6 — AI commentary and Q&A | Implemented; per-ball Gemini coverage is partial | Immediate factual commentary on every ball; asynchronous Gemini lines while viewers are active and quota is available. Match questions execute validated read-only SQL, with deterministic fallback and refusal |
| M7 — Product quality | Implemented | Responsive interface, loading/empty/error states, accessible controls and connection feedback |
| G1 — Multi-instance hub with Redis | Planned | Current deployment uses a single simulator, database connection and in-process WebSocket hub |
| G2 — Three innings highlights | Implemented with quota-dependent AI | Three data-derived highlights; Gemini prioritizes them when available |
| Bonus — Wicket notifications | Implemented | Encrypted Web Push, persistent device subscription and VAPID identity |
| Bonus — Offline PWA | Implemented | Installable shell, cached scorecard and persisted replay checkpoint; current score is displayed during catch-up |
| Bonus — Voice Ask the Match | Implemented | Browser speech recognition and spoken grounded answers, with typed input available |
| Deployment resilience | Implemented | Container memory limit, automatic startup/restart, health watchdog and host-wide OOM recovery |

Gemini enrichment is subject to provider availability, the daily quota and active-viewer controls. Voice, app installation and push notifications also depend on browser/device support.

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
| GET | `/api/matches/demo/push/key` | Public |
| POST | `/api/matches/demo/push/subscribe` | Public |
| POST | `/api/matches/demo/push/status` | Public |
| POST | `/api/matches/demo/push/unsubscribe` | Public |

All match-specific REST paths use the dynamic match ID (`/api/matches/{match_id}/...`); the persistent demo ID is `demo`. The required WebSocket parameter names are exactly `matchId` and `since`, and each delivery message contains `type: "ball"` and its increasing integer `seq`. Signup/login return `token` and `user`, replay returns `balls`, and Ask returns `answer`. The Full Stack Developer brief specifies no named LLM function tools.

The required replay endpoint returns every delivery after `since` when called without a page limit. The server streams its JSON response using 200-delivery database batches. For bounded client-side catch-up, the API also accepts `until` (inclusive end sequence) and `limit` (1–500 deliveries). The browser uses pages of 250, persists its last validated sequence, and connects to the WebSocket when catch-up completes. The server sends `replay_complete` before queued live events.

```text
GET /api/matches/demo/balls?since=1000&until=1300&limit=250
```

The current prediction target is the `next_prediction` object in a match snapshot and each ball event. Use its `innings` and `over` fields together with `bucket` (`0-5`, `6-10`, or `11+`). Overs are one-based; `innings` is a strictly increasing internal innings ID across demo cycles. Both the first delivery of an over and an illegal delivery lock that over. A completed or innings-ending partial over is settled atomically with its last ball. Predictions for an unplayed over become void.

The simulate route accepts an optional `{ "outcome": "W" }` body for a specific demonstration delivery (valid outcomes `0`, `1`, `2`, `3`, `4`, `6`, `W`, `WD`, `NB`), or generates a random delivery with an empty body.

## AI usage log

### Development assistance

| Date | Tool | Work |
| --- | --- | --- |
| 25 December 2026 | OpenAI Codex | Assisted with repository implementation, live match simulation, authorization, WebSocket testing, quota management, grounded SQL analytics and the EC2/Cloudflare deployment. |
| 26 December 2026 | OpenAI Codex | Added browser voice interaction, offline PWA scorecards and encrypted wicket notifications, with regression tests and live deployment. |
| 27 December 2026 | OpenAI Codex | Reviewed repository and submission checklist against the original brief, checked routes and configuration, ran the backend and frontend test suites, and revised the setup and architecture documentation. |
| 27 December 2026 | OpenAI Codex | Diagnosed the EC2 memory failure using kernel logs, implemented bounded HTTP and WebSocket replay, added recovery settings and ran public deployment and replay tests. |

### Application AI usage

| Purpose | Model input and output | Validation / fallback |
| --- | --- | --- |
| Commentary (`commentary`) | Gemini receives delivery facts and returns short lines keyed by `seq` | Validate known player and outcome; keep immediate factual commentary if unavailable |
| Match Q&A (`ask`) | Gemini receives cricket-only schema and the question and returns a SQL SELECT | SQLGlot allowlist and read-only SQLite execution; render actual rows or refuse; deterministic queries for common questions |
| Chat moderation (`moderation`) | Gemini classifies submitted chat text | Local abuse filter also runs; unapproved abuse returns HTTP 422 |
| Innings highlights (`summary`) | Gemini selects/prioritizes three verified facts | Validate returned fact IDs; use the existing facts when unavailable |

Runtime requests are counted in the persistent `ai_usage` table by Pacific calendar day and purpose. Admin controls display usage and remaining daily budget. The default quota is 200 application requests/day, including a reserved allowance for interactive questions and moderation. The score simulator and Web Push do not consume Gemini requests. See [ARCHITECTURE.md](ARCHITECTURE.md) for the full grounding and quota design.

## Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s backend/tests -v
npm --prefix frontend run build
npm --prefix frontend run test:voice
npm --prefix frontend run test:pwa
```

The tests use disposable databases and a local Uvicorn server. They cover extras and legal overs, match looping, prediction scoring, persistent sequence recovery, password/JWT validation, auth roles, the required API contract, 50 simultaneous WebSocket clients, multi-page and streamed history, replay ordering, live-after-replay delivery, interrupted-page recovery, moderation, chat rate limits, match-grounded answers, offline storage and notification handling.

Run the public deployment's 50-client delivery and reconnect check independently from the local tests.

```powershell
.\.venv\Scripts\python.exe -m backend.tests.load_ws --url https://krikbuzz.saikumargundeboina.com
```

### Verification results — 27 December 2026

| Check | Result |
| --- | --- |
| Backend test suite | All 15 tests passed |
| Frontend PWA, replay and voice tests | All 8 tests passed; production build succeeded |
| Public WebSocket fan-out | 50/50 clients received each of five tested deliveries; maximum delivery latency 0.867 seconds |
| Public WebSocket reconnection | Both missed balls replayed in sequence |
| Long replay on the EC2 origin | 35,000 stored deliveries in 140 pages, completed in 2.53 seconds with every sequence verified |
| Memory during long replay | 62.71 MiB before and 87.42 MiB after; no OOM kill or container restart |
| Public deployment | Health endpoint returned `ok`; Cloudflare Tunnel had four active connections; browser joined the live feed |

The startup and recovery settings were verified on EC2. A forced host-wide OOM reboot, physical-device notification receipt, microphone recognition and an airplane-mode PWA test remain separate end-to-end device/recovery checks.

## Deployment

The live hackathon deployment uses an Amazon Linux 2023 `t3.micro` EC2 instance in Mumbai (`ap-south-1`) with Cloudflare Tunnel providing the public HTTPS and WSS endpoint. FastAPI serves the production React assets on the same origin, and SQLite uses the persistent `krikbuzz-data` Docker volume. See [the Cloudflare deployment guide](deploy/cloudflare/README.md) for the production topology and update process. An alternative split AWS deployment is documented in [the AWS deployment guide](deploy/aws/README.md).

### Memory protection and automatic recovery

The continuous simulator accumulates delivery history. During a long-disconnect recovery test, a browser requested roughly 35,000 missed deliveries. The Linux kernel log later confirmed an out-of-memory kill of Uvicorn on the 1 GiB VM. The unbounded replay was the leading suspected source of memory pressure. The deployment now has the following safeguards.

| Protection | Configuration |
| --- | --- |
| Bounded replay | HTTP pagination, streamed legacy history and batched WebSocket replay; the browser saves the last processed sequence |
| Backend memory protection | Docker hard limit of 384 MiB, with equal memory/swap limit to reserve RAM for host services |
| Container recovery | Docker `--restart always` resumes the backend after process exit, container OOM and Docker startup |
| Health watchdog | systemd timer checks the local `/api/health` roughly every 30 seconds and restarts the container following three failed probes |
| VM emergency recovery | `vm.panic_on_oom=1` and `kernel.panic=15` enable a last-resort reboot after a global OOM panic |
| Automatic startup | Docker, `cloudflared` and the backend health timer are enabled at boot |
| Durable storage | SQLite and signing identities remain on the named Docker volume across container and VM restarts |

The reusable [recovery installer](deploy/cloudflare/install-recovery.sh) is applied on the existing EC2 host after creating its container:

```bash
bash deploy/cloudflare/install-recovery.sh
```

For operational checks on the server:

```bash
sudo docker stats --no-stream krikbuzz-live
sudo systemctl list-timers krikbuzz-backend-health.timer
sudo journalctl -u krikbuzz-backend-health.service -n 20 --no-pager
sudo systemctl is-active docker cloudflared
curl http://127.0.0.1:8000/api/health
```

An EC2 reboot retains the automatically assigned public IPv4 address. A stop/start can assign a different IP, but the named Cloudflare Tunnel connects outbound using its persistent tunnel ID. The public domain remains the same when the connector reconnects. SSH uses the current EC2 public address.

The Python/SQLite service needs an always-on process and persistent disk or volume. Deploy the supplied Docker image to an AWS EC2 instance or another long-running container host, with HTTPS and WebSocket upgrades forwarded to port 8000. A single container can also serve the frontend, eliminating the need for split hosting. Run one Uvicorn worker until shared storage and a cross-instance event bus are introduced.

Official documentation: [Vercel backend deployment](https://vercel.com/docs/frameworks/backend), [Amplify Hosting](https://docs.aws.amazon.com/amplify/latest/userguide/welcome.html), [Gemini API model catalog](https://ai.google.dev/gemini-api/docs/models).

## Hackathon walkthrough

1. Open two browser windows and watch the same balls arrive.
2. Sign up to the app, then lock a prediction for the next over. The leaderboard updates automatically after settlement.
3. Post a chat message and demonstrate the moderation and rate-limit responses.
4. Ask who has the most runs, then ask about an unsupported topic to demonstrate grounding and refusal.
5. Disconnect a WebSocket client and reconnect from its last sequence; both clients regain the same ordered feed.
6. Sign in as the administrator and trigger a wicket or six from Admin controls.
7. Ask a question using the microphone and listen to its answer in a compatible browser.
8. Let the app load while online, then disconnect to see the saved scorecard and reconnect. Enable Wicket alerts on a compatible device to receive wicket notifications.

At 100,000 simultaneous fans, a single process would be limited by socket count, per-client buffers and network throughput. Split the simulator into one producer, move transactions to PostgreSQL, and distribute committed events through Redis pub/sub or streams to multiple WebSocket hubs. Each hub can reconstruct missed balls from the shared delivery store. Keep the same sequence and reconnect protocol.
