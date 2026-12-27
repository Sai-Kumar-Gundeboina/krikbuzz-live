import json
import secrets
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .cricket import bucket_for, deliver, new_innings, next_prediction, prediction_points, scoreboard, utc_now


REPLAY_PAGE_SIZE = 200
MAX_REPLAY_PAGE_SIZE = 500


SCHEMA = '''
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
    password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'fan' CHECK(role IN ('fan','admin'))
);
CREATE TABLE IF NOT EXISTS matches (id TEXT PRIMARY KEY, state TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS balls (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, match_id TEXT NOT NULL REFERENCES matches(id),
    innings INTEGER NOT NULL, over_number INTEGER NOT NULL, event TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS balls_match_seq ON balls(match_id, seq);
CREATE INDEX IF NOT EXISTS balls_match_innings ON balls(match_id, innings, seq);
CREATE TABLE IF NOT EXISTS ai_usage (
    quota_day TEXT NOT NULL, purpose TEXT NOT NULL, requests INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(quota_day, purpose)
);
CREATE TABLE IF NOT EXISTS predictions (
    id INTEGER PRIMARY KEY, match_id TEXT NOT NULL REFERENCES matches(id),
    user_id INTEGER NOT NULL REFERENCES users(id), innings INTEGER NOT NULL, over_number INTEGER NOT NULL,
    bucket TEXT NOT NULL CHECK(bucket IN ('0-5','6-10','11+')),
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','scored','void')),
    actual_bucket TEXT, points INTEGER, created_at TEXT NOT NULL,
    UNIQUE(match_id, user_id, innings, over_number)
);
CREATE INDEX IF NOT EXISTS predictions_over ON predictions(match_id, innings, over_number, status);
CREATE TABLE IF NOT EXISTS chat (
    id INTEGER PRIMARY KEY, match_id TEXT NOT NULL REFERENCES matches(id),
    user_id INTEGER NOT NULL REFERENCES users(id), text TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS chat_match_id ON chat(match_id, id);
CREATE TABLE IF NOT EXISTS chat_attempts (
    user_id INTEGER NOT NULL REFERENCES users(id), match_id TEXT NOT NULL, timestamp REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS chat_attempts_window ON chat_attempts(user_id, match_id, timestamp);
CREATE TABLE IF NOT EXISTS ask_attempts (
    client_key TEXT NOT NULL, timestamp REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ask_attempts_window ON ask_attempts(client_key, timestamp);
CREATE TABLE IF NOT EXISTS innings_summaries (
    match_id TEXT NOT NULL, innings INTEGER NOT NULL, highlights TEXT NOT NULL, source TEXT NOT NULL,
    PRIMARY KEY(match_id, innings)
);
CREATE TABLE IF NOT EXISTS push_subscriptions (
    endpoint TEXT PRIMARY KEY, auth TEXT NOT NULL, p256dh TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS push_attempts (client_key TEXT NOT NULL, timestamp REAL NOT NULL);
CREATE INDEX IF NOT EXISTS push_attempts_window ON push_attempts(client_key, timestamp);
'''


class Database:
    """One connection owned by the ASGI event loop; all write transactions are short and synchronous."""

    def __init__(self, path: str, overs: int, ai_daily_budget: int = 200):
        if path != ':memory:':
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute('PRAGMA foreign_keys = ON')
        self.connection.execute('PRAGMA busy_timeout = 3000')
        self.connection.execute('PRAGMA journal_mode = WAL')
        self.connection.execute('PRAGMA synchronous = NORMAL')
        self.connection.executescript(SCHEMA)
        self.connection.execute('PRAGMA user_version = 3')
        with self.connection:
            self.connection.execute('INSERT OR IGNORE INTO matches(id, state) VALUES (?, ?)',
                                    ('demo', json.dumps(new_innings(overs))))
            self.connection.execute('INSERT OR IGNORE INTO settings VALUES (?, ?)', ('ai_commentary_enabled', '1'))
            self.connection.execute('INSERT OR IGNORE INTO settings VALUES (?, ?)', ('ai_daily_budget', str(ai_daily_budget)))

    def close(self):
        self.connection.close()

    def secret(self) -> str:
        with self.connection:
            self.connection.execute('INSERT OR IGNORE INTO settings VALUES (?, ?)', ('jwt_secret', secrets.token_urlsafe(48)))
            return self.connection.execute('SELECT value FROM settings WHERE key = ?', ('jwt_secret',)).fetchone()[0]

    def push_private_key(self, generated: str) -> str:
        with self.connection:
            self.connection.execute('INSERT OR IGNORE INTO settings VALUES (?, ?)', ('push_vapid_private', generated))
            return self.connection.execute('SELECT value FROM settings WHERE key = ?', ('push_vapid_private',)).fetchone()[0]

    def reserve_push(self, client_key: str) -> bool:
        now = time.time()
        with self.connection:
            self.connection.execute('DELETE FROM push_attempts WHERE timestamp <= ?', (now - 60,))
            count = self.connection.execute('SELECT COUNT(*) FROM push_attempts WHERE client_key=?', (client_key,)).fetchone()[0]
            if count >= 20:
                return False
            self.connection.execute('INSERT INTO push_attempts VALUES (?,?)', (client_key, now))
            return True

    def subscribe_push(self, endpoint: str, auth: str, p256dh: str):
        with self.connection:
            existing = self.connection.execute('SELECT auth FROM push_subscriptions WHERE endpoint=?', (endpoint,)).fetchone()
            if existing:
                if not secrets.compare_digest(existing['auth'], auth):
                    raise PermissionError('Subscription credentials do not match')
                self.connection.execute('UPDATE push_subscriptions SET p256dh=? WHERE endpoint=?', (p256dh, endpoint))
            else:
                if self.connection.execute('SELECT COUNT(*) FROM push_subscriptions').fetchone()[0] >= 1000:
                    raise OverflowError('Notification capacity reached. Try again later.')
                self.connection.execute('INSERT INTO push_subscriptions VALUES (?,?,?,?)', (endpoint, auth, p256dh, utc_now()))

    def is_push_subscribed(self, endpoint: str, auth: str) -> bool:
        return self.connection.execute('SELECT 1 FROM push_subscriptions WHERE endpoint=? AND auth=?', (endpoint, auth)).fetchone() is not None

    def unsubscribe_push(self, endpoint: str, auth: str):
        with self.connection:
            self.connection.execute('DELETE FROM push_subscriptions WHERE endpoint=? AND auth=?', (endpoint, auth))

    def push_subscriptions(self) -> list[dict]:
        return [dict(row) for row in self.connection.execute('SELECT endpoint,auth,p256dh FROM push_subscriptions')]

    def user_by_email(self, email: str):
        return self.connection.execute('SELECT * FROM users WHERE email = ?', (email,)).fetchone()

    def user_by_id(self, user_id: int):
        return self.connection.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()

    def create_user(self, email: str, name: str, password_hash: str, role: str = 'fan'):
        with self.connection:
            cursor = self.connection.execute('INSERT INTO users(email,name,password_hash,role) VALUES (?,?,?,?)',
                                             (email, name, password_hash, role))
            return self.user_by_id(cursor.lastrowid)

    def state(self, match_id: str = 'demo') -> dict:
        row = self.connection.execute('SELECT state FROM matches WHERE id = ?', (match_id,)).fetchone()
        if row is None:
            raise KeyError(match_id)
        return json.loads(row['state'])

    def match(self, match_id: str = 'demo') -> dict:
        state = self.state(match_id)
        return {'id': match_id, 'title': 'India vs Australia', 'status': 'live', 'demo': True,
                'teams': ['IND', 'AUS'], 'last_seq': state['last_seq'], 'scoreboard': scoreboard(state),
                'next_prediction': next_prediction(state), 'summary': self.latest_summary(match_id)}

    def balls(self, match_id: str, since: int = 0) -> list[dict]:
        return [json.loads(row['event']) for row in self.connection.execute(
            'SELECT event FROM balls WHERE match_id = ? AND seq > ? ORDER BY seq', (match_id, since))]

    def ball_page(self, match_id: str, since: int, until: int, limit: int = REPLAY_PAGE_SIZE) -> list[sqlite3.Row]:
        """Read a bounded page of already-serialized delivery events."""
        if not 1 <= limit <= MAX_REPLAY_PAGE_SIZE:
            raise ValueError('Invalid replay page size')
        return self.connection.execute('''SELECT seq, event FROM balls
            WHERE match_id = ? AND seq > ? AND seq <= ? ORDER BY seq LIMIT ?''',
            (match_id, since, until, limit)).fetchall()

    def latest_ball(self, match_id: str) -> dict | None:
        row = self.connection.execute('SELECT event FROM balls WHERE match_id = ? ORDER BY seq DESC LIMIT 1', (match_id,)).fetchone()
        return json.loads(row['event']) if row else None

    def current_match_balls(self, match_id: str, innings: int) -> list[dict]:
        first = innings if innings % 2 else innings - 1
        return [json.loads(row['event']) for row in self.connection.execute(
            'SELECT event FROM balls WHERE match_id=? AND innings BETWEEN ? AND ? ORDER BY seq',
            (match_id, first, innings))]

    @staticmethod
    def quota_day() -> str:
        return datetime.now(ZoneInfo('America/Los_Angeles')).date().isoformat()

    def ai_controls(self) -> dict:
        values = dict(self.connection.execute("SELECT key,value FROM settings WHERE key IN ('ai_commentary_enabled','ai_daily_budget')"))
        day = self.quota_day()
        usage = dict(self.connection.execute('SELECT purpose,requests FROM ai_usage WHERE quota_day=?', (day,)))
        budget = int(values['ai_daily_budget'])
        total = sum(usage.values())
        return {'enabled': values['ai_commentary_enabled'] == '1', 'daily_budget': budget,
                'requests_today': total, 'remaining': max(0, budget-total), 'usage': usage,
                'quota_day': day, 'background_limit': budget * 3 // 4}

    def update_ai_controls(self, enabled: bool, budget: int) -> dict:
        with self.connection:
            self.connection.executemany('UPDATE settings SET value=? WHERE key=?',
                                        [(str(int(enabled)), 'ai_commentary_enabled'), (str(budget), 'ai_daily_budget')])
        return self.ai_controls()

    def reserve_ai_request(self, purpose: str) -> bool:
        with self.connection:
            self.connection.execute('BEGIN IMMEDIATE')
            controls = self.ai_controls()
            background = purpose in ('commentary', 'summary')
            limit = controls['background_limit'] if background else controls['daily_budget']
            if controls['requests_today'] >= limit or (background and not controls['enabled']):
                return False
            self.connection.execute('''INSERT INTO ai_usage(quota_day,purpose,requests) VALUES (?,?,1)
                ON CONFLICT(quota_day,purpose) DO UPDATE SET requests=requests+1''', (controls['quota_day'], purpose))
            return True

    def tick(self, match_id: str = 'demo', outcome: str | None = None) -> tuple[dict, bool]:
        with self.connection:
            # Acquire the write lock before reading the state used to score and persist this ball.
            self.connection.execute('BEGIN IMMEDIATE')
            state, ball, settlement = deliver(self.state(match_id), outcome)
            cursor = self.connection.execute('INSERT INTO balls(match_id,innings,over_number,event) VALUES (?,?,?,?)',
                                             (match_id, ball['innings'], ball['over'], '{}'))
            ball['seq'] = state['last_seq'] = cursor.lastrowid
            self.connection.execute('UPDATE balls SET event=? WHERE seq=?', (json.dumps(ball), ball['seq']))
            self.connection.execute('UPDATE matches SET state=? WHERE id=?', (json.dumps(state), match_id))
            changed = False
            if settlement:
                actual = bucket_for(settlement['runs'])
                for bucket in ('0-5', '6-10', '11+'):
                    update = self.connection.execute(
                        '''UPDATE predictions SET status='scored', actual_bucket=?, points=?
                           WHERE match_id=? AND innings=? AND over_number=? AND bucket=? AND status='pending' ''',
                        (actual, prediction_points(bucket, actual), match_id, settlement['innings'], settlement['over'], bucket))
                    changed = changed or update.rowcount > 0
            if state['completed']:
                # A chase/all-out can abandon a future over that was open for predictions.
                self.connection.execute("UPDATE predictions SET status='void' WHERE match_id=? AND innings=? AND status='pending'",
                                        (match_id, state['innings']))
                highlights = summary_facts(ball['scoreboard'])
                self.connection.execute('INSERT OR REPLACE INTO innings_summaries VALUES (?,?,?,?)',
                                        (match_id, state['innings'], json.dumps(highlights), 'live'))
            return ball, changed

    def update_commentary(self, seq: int, commentary: str) -> None:
        with self.connection:
            row = self.connection.execute('SELECT event FROM balls WHERE seq=?', (seq,)).fetchone()
            if row:
                ball = json.loads(row['event'])
                ball.update(commentary=commentary, commentary_source='gemini')
                self.connection.execute('UPDATE balls SET event=? WHERE seq=?', (json.dumps(ball), seq))

    def create_prediction(self, match_id: str, user_id: int, innings: int, over: int, bucket: str) -> dict:
        with self.connection:
            self.connection.execute('BEGIN IMMEDIATE')
            target = next_prediction(self.state(match_id))
            if target != {'innings': innings, 'over': over}:
                raise ValueError('Predictions are locked for this over. Choose the currently open over.')
            cursor = self.connection.execute('INSERT INTO predictions(match_id,user_id,innings,over_number,bucket,created_at) VALUES (?,?,?,?,?,?)',
                                             (match_id, user_id, innings, over, bucket, utc_now()))
            return self.prediction(cursor.lastrowid)

    def prediction(self, prediction_id: int) -> dict:
        row = self.connection.execute('SELECT id,innings,over_number AS over,bucket,status,actual_bucket,points FROM predictions WHERE id=?', (prediction_id,)).fetchone()
        return dict(row)

    def predictions(self, match_id: str, user_id: int) -> list[dict]:
        return [dict(row) for row in self.connection.execute('''SELECT id,innings,over_number AS over,bucket,status,actual_bucket,points
            FROM predictions WHERE match_id=? AND user_id=? ORDER BY innings DESC, over_number DESC LIMIT 30''', (match_id, user_id))]

    def leaderboard(self, match_id: str) -> list[dict]:
        rows = self.connection.execute('''SELECT u.id AS user_id, u.name, SUM(p.points) AS points,
            COUNT(*) AS predictions, SUM(CASE WHEN p.points=10 THEN 1 ELSE 0 END) AS correct
            FROM predictions p JOIN users u ON u.id=p.user_id
            WHERE p.match_id=? AND p.status='scored' GROUP BY u.id
            ORDER BY points DESC, correct DESC, u.id ASC''', (match_id,))
        return [dict(row, rank=index) for index, row in enumerate(rows, 1)]

    def reserve_chat(self, match_id: str, user_id: int) -> bool:
        now = time.time()
        with self.connection:
            self.connection.execute('BEGIN IMMEDIATE')
            self.connection.execute('DELETE FROM chat_attempts WHERE timestamp <= ?', (now - 10,))
            count = self.connection.execute('SELECT COUNT(*) FROM chat_attempts WHERE user_id=? AND match_id=?', (user_id, match_id)).fetchone()[0]
            if count >= 5:
                return False
            self.connection.execute('INSERT INTO chat_attempts VALUES (?,?,?)', (user_id, match_id, now))
            return True

    def reserve_ask(self, client_key: str) -> bool:
        now = time.time()
        with self.connection:
            self.connection.execute('BEGIN IMMEDIATE')
            self.connection.execute('DELETE FROM ask_attempts WHERE timestamp <= ?', (now - 60,))
            count = self.connection.execute('SELECT COUNT(*) FROM ask_attempts WHERE client_key=?', (client_key,)).fetchone()[0]
            if count >= 12:
                return False
            self.connection.execute('INSERT INTO ask_attempts VALUES (?,?)', (client_key, now))
            return True

    def add_chat(self, match_id: str, user_id: int, text: str) -> dict:
        with self.connection:
            cursor = self.connection.execute('INSERT INTO chat(match_id,user_id,text,created_at) VALUES (?,?,?,?)',
                                             (match_id, user_id, text, utc_now()))
            return self.chat_message(cursor.lastrowid)

    def chat_message(self, id: int) -> dict:
        row = self.connection.execute('SELECT c.id,c.user_id,u.name,u.role,c.text,c.created_at FROM chat c JOIN users u ON u.id=c.user_id WHERE c.id=?', (id,)).fetchone()
        return dict(row)

    def chat_history(self, match_id: str) -> list[dict]:
        rows = self.connection.execute('''SELECT c.id,c.user_id,u.name,u.role,c.text,c.created_at FROM chat c JOIN users u ON u.id=c.user_id
            WHERE c.match_id=? ORDER BY c.id DESC LIMIT 100''', (match_id,))
        return [dict(row) for row in reversed(list(rows))]

    def latest_summary(self, match_id: str) -> dict | None:
        row = self.connection.execute('SELECT * FROM innings_summaries WHERE match_id=? ORDER BY innings DESC LIMIT 1', (match_id,)).fetchone()
        return {'innings': row['innings'], 'highlights': json.loads(row['highlights']), 'source': row['source']} if row else None

    def update_summary(self, match_id: str, innings: int, highlights: list[str]):
        with self.connection:
            self.connection.execute("UPDATE innings_summaries SET highlights=?,source='gemini' WHERE match_id=? AND innings=?",
                                    (json.dumps(highlights), match_id, innings))


def summary_facts(score: dict) -> list[str]:
    top = max(score['batters'], key=lambda batter: batter['runs'])
    best = max(score['bowlers'], key=lambda bowler: (bowler['wickets'], -bowler['runs']))
    return [f"{score['batting']} finished on {score['runs']}/{score['wickets']} in {score['overs']} overs.",
            f"{top['name']} led the batting with {top['runs']} runs.",
            f"{best['name']} took {best['wickets']} wickets for {best['runs']} runs."]

