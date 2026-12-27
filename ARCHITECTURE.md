# Krikbuzz Live — Architecture

Krikbuzz Live is a mobile-first real-time cricket match centre built with React, TypeScript, FastAPI, Python, SQLite and Google Gemini. The system runs a continuously looping India vs Australia demo match. One simulator and one database are authoritative for the score, predictions and persisted delivery stream.

## System diagram

```mermaid
flowchart LR
  Fan["React / TypeScript browser app"]
  Cloudflare["Cloudflare HTTPS / WSS"]
  Tunnel["cloudflared on AWS EC2"]
  API["FastAPI REST API"]
  Hub["WebSocket hub"]
  Sim["Ball simulator / cricket engine"]
  DB[("SQLite WAL · persistent volume")]
  AI["Gemini service"]
  Snapshot[("Read-only in-memory match snapshot")]
  Push["Web Push worker"]
  SW["Browser service worker / cached scorecard"]

  Fan <-->|HTTPS / WSS| Cloudflare
  Cloudflare <--> Tunnel
  Tunnel <--> API
  Tunnel <--> Hub
  API <-->|Users, matches, predictions, chat| DB
  Sim -->|Atomic ball and score update| DB
  Sim -->|Committed events| Hub
  Hub -->|Replay and live events| Fan
  API -->|Question / moderation| AI
  API -->|Public match facts| Snapshot
  AI -->|Generated SELECT via validator| Snapshot
  Snapshot -->|Verified rows| API
  Sim -->|Async commentary and summary| AI
  AI -->|Validated enrichments| DB
  AI -->|Commentary / summary updates| Hub
  Sim -->|Wicket| Push
  DB <-->|Device subscriptions| Push
  Push -->|Encrypted notification| SW
  Fan <--> SW
```

In production, Cloudflare routes HTTPS and WSS through a named tunnel to FastAPI on an Amazon Linux 2023 `t3.micro` EC2 instance in Mumbai (`ap-south-1`). FastAPI serves the compiled React files and API on the same origin. Docker keeps the SQLite database on the persistent `krikbuzz-data` volume. `cloudflared` connects outbound, and the application port is bound to loopback on the host. See [the deployment guide](deploy/cloudflare/README.md).

## Data model

The authoritative SQLite schema is in [`backend/app/database.py`](backend/app/database.py). The database uses WAL, foreign-key enforcement, a schema version, short transactions and indexes for hot read paths.

```mermaid
erDiagram
  USERS ||--o{ PREDICTIONS : makes
  MATCHES ||--o{ PREDICTIONS : receives
  MATCHES ||--o{ BALLS : records
  USERS ||--o{ CHAT : posts
  MATCHES ||--o{ CHAT : contains
  USERS ||--o{ CHAT_ATTEMPTS : submits
  MATCHES ||--o{ CHAT_ATTEMPTS : tracks
  MATCHES ||--o{ INNINGS_SUMMARIES : summarizes

  USERS {
    int id PK
    string email UK
    string name
    string password_hash
    string role
  }
  MATCHES {
    string id PK
    text state
  }
  BALLS {
    int seq PK
    string match_id FK
    int innings
    int over_number
    text event
  }
  PREDICTIONS {
    int id PK
    string match_id FK
    int user_id FK
    int innings
    int over_number
    string bucket
    string status
    string actual_bucket
    int points
    string created_at
  }
  CHAT {
    int id PK
    string match_id FK
    int user_id FK
    string text
    string created_at
  }
  CHAT_ATTEMPTS {
    int user_id FK
    string match_id
    float timestamp
  }
  INNINGS_SUMMARIES {
    string match_id PK
    int innings PK
    text highlights
    string source
  }
  SETTINGS {
    string key PK
    string value
  }
  AI_USAGE {
    string quota_day PK
    string purpose PK
    int requests
  }
  ASK_ATTEMPTS {
    string client_key
    float timestamp
  }
  PUSH_SUBSCRIPTIONS {
    string endpoint PK
    string auth
    string p256dh
    string created_at
  }
  PUSH_ATTEMPTS {
    string client_key
    float timestamp
  }
```

| Table | Purpose and invariants |
| --- | --- |
| `users` | Unique normalized email, salted password hash, `fan` or `admin` role |
| `matches` | One persistent row with ID `demo`; JSON state contains match cycle, score, batter/bowler statistics, innings and sequence cursor |
| `balls` | One row per delivery; database-assigned `seq` is monotonically increasing across innings and match cycles; indexes on `(match_id, seq)` and `(match_id, innings, seq)` |
| `predictions` | Unique `(match_id, user_id, innings, over_number)` with bucket `0-5`, `6-10` or `11+`; state transitions from pending to scored or void |
| `chat`, `chat_attempts` | Moderated messages and timestamps for the five-per-ten-second rate limit |
| `innings_summaries` | Three verified highlights and their source keyed by match and internal innings ID |
| `settings`, `ai_usage` | Persistent JWT/VAPID identity and AI controls; daily request counters by purpose |
| `ask_attempts`, `push_attempts` | Per-client request throttles |
| `push_subscriptions` | Registered browser push endpoints and subscription encryption material |

The public-facing innings number is 1 or 2 within each demo match. Internally, the innings ID increases across match cycles, allowing predictions and bowling history to remain uniquely associated with their original innings. The summary and attempt-table relationships above include logical associations in addition to declared SQLite foreign keys.

## The live delivery and reconnect path

```mermaid
sequenceDiagram
    participant S as Simulator
    participant D as SQLite
    participant H as WebSocket hub
    participant R as REST API
    participant F as Fan
    participant A as Gemini worker

    S->>D: Score delivery and settle over in transaction
    D-->>S: Committed delivery with increasing seq
    S->>H: Publish ball with complete scoreboard
    H-->>F: Live ball event
    S->>A: Queue factual delivery for enrichment
    A->>D: Persist validated commentary when available
    A->>H: Commentary event referencing ball_seq
    H-->>F: Optional commentary update
    Note over F: Network disconnect
    F->>R: Fetch current match snapshot
    R-->>F: Current scoreboard and high-water sequence
    loop Until the snapshot sequence is reached
        F->>R: GET balls?since=cursor&until=end&limit=250
        R->>D: Indexed bounded history read
        D-->>R: Serialized event page
        R-->>F: Ordered page of up to 250 balls
        Note over F: Validate sequences and persist replay checkpoint
    end
    F->>H: Connect /ws?matchId=demo&since=last_seq
    H->>H: Register subscriber
    H->>D: Capture replay high-water mark
    loop Historical batches of up to 200
        H->>D: Read bounded page up to high-water mark
        D-->>H: Ordered committed events
        H-->>F: Missed balls in sequence
    end
    H-->>F: replay_complete with last delivered seq
    H-->>F: Queued live balls, then normal stream
```

- The simulator ticks every 2.5 seconds by default. Wides/no-balls add runs and extras without incrementing legal balls. Overs use cricket notation; run rate is `runs * 6 / legal_balls`. Innings end on the configured legal-ball limit, a completed chase, or all-out, and the demo starts a new match after two innings.
- `Database.tick()` acquires a write lock, updates the cricket state, assigns the persistent ball sequence, settles predictions for any completed over and writes the result atomically. The WebSocket hub publishes after the transaction commits.
- The REST API supports an optional `limit` from 1 to 500 and inclusive `until` sequence. When `limit` is omitted, the required all-deliveries response is streamed as a JSON array, one database page at a time. The query uses the `(match_id, seq)` index and reads already-serialized event data in bounded pages of 200 by default.
- The React client immediately renders the authoritative current scoreboard, then fetches and validates missed deliveries in 250-ball pages up to a fixed snapshot sequence. It persists a separate replay checkpoint alongside the current score, retains at most 120 recent deliveries in React state and retries from the last accepted sequence if a request fails.
- On WebSocket connection, the hub registers the subscriber and captures the high-water sequence before yielding to other publishers. It replays bounded pages and sends `replay_complete` before draining the subscriber's 512-event live queue. If the queue fills, the slow connection is closed so it can resume from its last processed sequence. The client ignores duplicate sequence numbers and reconnects on a gap.
- The local 50-client integration test measures fan-out latency and tests disconnect/replay/live ordering. A separate [`load_ws.py`](backend/tests/load_ws.py) check measures delivery latency on the public HTTPS/WSS deployment.

## Auth, predictions and chat

- Passwords use salted PBKDF2-HMAC-SHA256 with 600,000 rounds. JWTs use HS256, expire in seven days and identify users by ID. Each protected request checks the persisted account and role. Signup always creates fans; the configured admin is bootstrapped on first startup. API keys and deployment credentials are supplied through environment configuration.
- The backend returns the currently open prediction target as `next_prediction`. The first delivery of an over, including an illegal delivery, locks that over. A transaction validates the target and a unique constraint prevents duplicates. A correct bucket earns 10 points, an adjacent bucket 3 and the remaining bucket 0. Predictions for unplayed overs become void. The leaderboard aggregates scored records and is broadcast when settlement changes it.
- Chat rate limits are persisted in a rolling ten-second window. Local abuse detection and Gemini moderation run before storing the message and broadcasting it. Blocked messages return HTTP 422; exceeding the limit returns HTTP 429.

## AI grounding and budgets

Gemini is called through the server-side service in [`backend/app/ai.py`](backend/app/ai.py). The API key stays on the server.

### Commentary and highlights

Every delivery starts with factual commentary derived from the cricket engine. After the ball is committed and published, an asynchronous worker groups up to eight deliveries for up to eight seconds to request short Gemini lines. It validates the output's known player, outcome and length. Valid lines replace the persisted commentary and are published separately with `ball_seq`. An innings summary begins with three data-derived highlights; Gemini may reorder the existing facts. Provider latency or failure never pauses delivery generation.

Visible clients send activity messages every 15 seconds. Activity expires after 60 seconds. Background Gemini calls run when the application has an active viewer, background AI is enabled and daily budget/cooldown permits. The default quota is 200 requests per Pacific calendar day; background commentary and summaries may consume at most 75% of the budget, reserving the balance for user-facing questions and moderation. Persistent controls allow the administrator to pause background work. Local factual fallbacks continue during the pause, if the key is absent, or if provider quota is exhausted. This is a trade-off against continuous Gemini-generated commentary for every individual ball.

### Ask the Match

1. Capture the current match scoreboard and recorded deliveries.
2. Build a fresh in-memory SQLite database containing only `batting`, `bowling`, `innings` and `deliveries` tables. The snapshot excludes user data, credentials, chat and application settings.
3. Send the schema, current innings and untrusted question to Gemini and request one JSON-encoded SQL SELECT.
4. Parse SQL with SQLGlot, allow one SELECT from an allowed cricket table, restrict result expressions/functions, and reject joins, nested queries and unrelated tables. SQLite also enforces read-only execution, authorized reads, bounded query work and a 30-row result limit.
5. Render the actual query rows into an answer using application code. A deterministic SQL route covers common statistics and threshold questions when Gemini is unavailable or generates an invalid query. Unsupported questions return a refusal.

This isolates generated SQL from the application database and makes the answer depend on stored match statistics. The single-table and function restrictions constrain the types of analytical questions the service can answer.

## PWA, voice and wicket notifications

- `frontend/serviceWorker.ts` caches the versioned application shell. `frontend/src/offlineScore.ts` stores the last public scoreboard, up to 40 recent deliveries, timestamp and independent replay checkpoint when catch-up is incomplete. The offline UI labels the saved state and resumes replay when the network returns. Private/API requests are never served from the application-shell cache.
- Voice Ask uses browser-native Web Speech recognition, when available, and sends the recognized question to the same grounded Ask endpoint. Speech synthesis reads a returned answer aloud. Text input remains available.
- `backend/app/push.py` maintains a bounded independent worker for Web Push. After a committed wicket it encrypts a notification for each opted-in device using the saved VAPID identity. Device subscriptions are persisted; expired endpoints are removed. Alerts work without additional Gemini quota. Browser/OS support and notification permission are required.

## Deployment reliability and recovery

The production instance has 1 GiB RAM. A long-disconnect test exposed a replay path that materialized tens of thousands of JSON deliveries; the Linux kernel subsequently logged an out-of-memory kill of Uvicorn. The current bounded history implementation separates the latest scoreboard from the replay checkpoint and streams historical events in pages, reducing memory pressure while preserving ordered recovery.

The [recovery installer](deploy/cloudflare/install-recovery.sh) configures three levels of recovery on the EC2 host:

1. **Container isolation.** Docker limits the backend to 384 MiB RAM, with an equal combined memory/swap limit. The `always` restart policy restarts the backend following a process exit or container-scoped OOM and when Docker starts.
2. **Unresponsive-service recovery.** A systemd timer probes the local health endpoint approximately every 30 seconds. After three failed probes, it restarts the same running backend container. The check exits if the container has been deliberately stopped, replaced or is already restarting.
3. **Host-wide emergency recovery.** Linux is configured with `vm.panic_on_oom=1` and `kernel.panic=15`, allowing a global memory panic to trigger a VM reboot after 15 seconds. This is a last-resort recovery policy and may interrupt in-flight requests.

Docker and `cloudflared` services and the health timer are enabled at boot. The persistent SQLite volume preserves committed deliveries, accounts, predictions, chat, signing identities and AI quota counters across restarts. The named Cloudflare Tunnel maps the public hostname to the local backend, so an EC2 public IPv4 change after stop/start only affects direct SSH access.

After deployment, 35,000 stored deliveries were replayed in 140 pages in 2.53 seconds at the EC2 origin, and separate testing through the public link confirmed 50/50 WebSocket deliveries below one second. The backend stayed running throughout those tests. The recovery configuration and health timer were verified; a forced global OOM reboot remains untested.

## Design trade-offs and scale

| Decision | Benefit | Cost / next step |
| --- | --- | --- |
| SQLite with WAL and one ASGI worker | Persistent local transactions, predictable sequencing, simple low-cost deployment | A single write authority and local disk limit horizontal scaling. Migrate to PostgreSQL for multi-instance deployment. |
| In-process WebSocket hub | Low overhead and immediate fan-out following commit | Connections are process-local and limited by memory and network throughput. Introduce Redis pub/sub or Streams across horizontally scaled hubs. |
| JSON match state and bounded delivery replay | Fast access to a complete scoreboard, exact history and memory-bounded catch-up | Full history still grows on disk and consumes network bandwidth. Archival and retention policies become important as usage grows. |
| Async LLM enrichment with factual fallbacks | Stable scoring latency and grounded data even during quota limits | Gemini commentary and summary coverage depend on viewers, provider quota and background budget. |
| Validated read-only SQL snapshot for Ask | Flexible questions grounded in current match data; application credentials are isolated | Limited SQL grammar, snapshot construction cost and dependence on query interpretation. |
| Same-origin EC2 + Cloudflare Tunnel | Simple HTTPS/WSS deployment and no public inbound app port | Availability depends on one EC2 host, its tunnel connector and the persistent disk. Automatic recovery reduces downtime from process and memory failures. |

At 100,000 concurrent viewers, individual WebSocket connection state, network bandwidth and outbound fan-out would become the primary limits. Scale to a single independent simulator/producer with PostgreSQL as the authoritative event store and multiple WebSocket gateways. Publish committed events through Redis pub/sub or Streams and use the stored global `seq` for reconnect replay. Gateways should subscribe before replay, buffer concurrent live events and apply backpressure to slow consumers. A load balancer distributes incoming WSS connections across gateways. Durable data, session signing and quota coordination must be shared across instances. The current deployment implements one hub; the two-instance Redis extension (G1) is a planned improvement.
