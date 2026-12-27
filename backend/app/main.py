import asyncio
import logging
import re
import sqlite3
import time
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, WebSocket, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from .ai import Gemini
from .auth import hash_password, issue_token, public_user, verify_password, verify_token
from .config import ROOT, Settings
from .database import Database, MAX_REPLAY_PAGE_SIZE, summary_facts
from .match_query import answer_question
from .push import WicketPush, valid_endpoint, valid_keys
from .realtime import Hub


logger = logging.getLogger(__name__)
bearer = HTTPBearer(auto_error=False)


class Login(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)

    @field_validator('email')
    @classmethod
    def validate_email(cls, value: str) -> str:
        value = value.strip().lower()
        if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', value):
            raise ValueError('Enter a valid email address')
        return value


class Signup(Login):
    password: str = Field(min_length=8, max_length=128)
    name: str = Field(min_length=1, max_length=80)

    @field_validator('name')
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError('Name is required')
        return value


class PredictionInput(BaseModel):
    innings: int = Field(ge=1)
    over: int = Field(ge=1, le=20)
    bucket: Literal['0-5', '6-10', '11+']


class ChatInput(BaseModel):
    text: str = Field(min_length=1, max_length=500)

    @field_validator('text')
    @classmethod
    def nonempty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError('Message cannot be empty')
        return value


class AskInput(BaseModel):
    question: str = Field(min_length=1, max_length=500)


class SimulateInput(BaseModel):
    outcome: Literal['0', '1', '2', '3', '4', '6', 'W', 'WD', 'NB'] | None = None


class AIControlsInput(BaseModel):
    enabled: bool
    daily_budget: int = Field(ge=1, le=100000)


class PushDevice(BaseModel):
    endpoint: str = Field(min_length=1, max_length=4096)
    auth: str = Field(min_length=1, max_length=64)


class PushSubscription(PushDevice):
    p256dh: str = Field(min_length=1, max_length=128)


async def require_user(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    user_id = verify_token(credentials.credentials, request.app.state.secret) if credentials and credentials.scheme.lower() == 'bearer' else None
    user = request.app.state.db.user_by_id(user_id) if user_id else None
    if not user:
        raise HTTPException(status_code=401, detail='Sign in to continue', headers={'WWW-Authenticate': 'Bearer'})
    return user


async def require_admin(user=Depends(require_user)):
    if user['role'] != 'admin':
        raise HTTPException(status_code=403, detail='Administrator access required')
    return user


def require_match(request: Request, match_id: str):
    if match_id != 'demo':
        raise HTTPException(status_code=404, detail='Match not found')
    return request.app.state.db


class MatchService:
    def __init__(self, db: Database, hub: Hub, ai: Gemini, push: WicketPush | None = None):
        self.db = db
        self.hub = hub
        self.ai = ai
        self.push = push
        self.tasks: set[asyncio.Task] = set()
        self.commentary_queue: asyncio.Queue = asyncio.Queue(maxsize=32)

    def ai_status(self) -> dict:
        controls = self.db.ai_controls()
        viewers = self.hub.active('demo')
        if not self.ai.enabled:
            status = 'unconfigured'
        elif not controls['enabled']:
            status = 'paused'
        elif controls['requests_today'] >= controls['daily_budget']:
            status = 'quota_exhausted'
        elif controls['requests_today'] >= controls['background_limit']:
            status = 'budget_reserved'
        elif viewers == 0:
            status = 'idle'
        elif self.ai.retry_after > time.monotonic():
            status = 'provider_cooldown'
        else:
            status = 'active'
        return dict(controls, status=status, active_viewers=viewers, provider_configured=self.ai.enabled)

    def background_allowed(self) -> bool:
        return self.ai_status()['status'] == 'active'

    def spawn(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def commentary_worker(self):
        while True:
            batch = [await self.commentary_queue.get()]
            deadline = asyncio.get_running_loop().time() + 8
            while len(batch) < 8:
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    break
                try:
                    batch.append(await asyncio.wait_for(self.commentary_queue.get(), remaining))
                except TimeoutError:
                    break
            # Never spend the background budget after a viewer leaves or an admin pauses commentary.
            for attempt in range(2):
                if not self.background_allowed():
                    break
                lines = await self.ai.comment_batch(batch)
                for seq, line in lines.items():
                    self.db.update_commentary(seq, line)
                    self.hub.publish('demo', {'type': 'commentary', 'ball_seq': seq, 'commentary': line, 'source': 'gemini'})
                batch = [ball for ball in batch if ball['seq'] not in lines]
                if not batch or not lines:
                    break

    async def summary(self, ball: dict, facts: list[str]):
        highlights = await self.ai.summarize(facts) if self.background_allowed() else None
        if highlights:
            self.db.update_summary('demo', ball['innings'], highlights)
            self.hub.publish('demo', {'type': 'summary', 'summary': {'innings': ball['innings'], 'highlights': highlights, 'source': 'gemini'}})

    def tick(self, outcome: str | None = None) -> dict:
        ball, leaderboard_changed = self.db.tick('demo', outcome)
        self.hub.publish('demo', ball)
        if self.push:
            self.push.enqueue(ball)
        if leaderboard_changed:
            self.hub.publish('demo', {'type': 'leaderboard', 'leaderboard': self.db.leaderboard('demo')})
        if ball['scoreboard']['completed']:
            facts = summary_facts(ball['scoreboard'])
            self.hub.publish('demo', {'type': 'summary', 'summary': {'innings': ball['innings'], 'highlights': facts, 'source': 'live'}})
            if self.background_allowed() and len(self.tasks) < 32:
                self.spawn(self.summary(ball, facts))
        if self.background_allowed():
            try:
                self.commentary_queue.put_nowait(ball)
            except asyncio.QueueFull:
                # Every delivery already has its immediate, factual commentary.
                pass
        else:
            while not self.commentary_queue.empty():
                self.commentary_queue.get_nowait()
        return ball

    async def run(self, interval: float):
        while True:
            await asyncio.sleep(interval)
            try:
                self.tick()
            except Exception:
                logger.exception('Demo simulator tick failed')

    async def close(self):
        tasks = list(self.tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = Database(settings.database, settings.overs, settings.ai_daily_budget)
        app.state.db = db
        app.state.secret = settings.jwt_secret or db.secret()
        app.state.hub = Hub()
        def reserve_ai(purpose: str) -> bool:
            if purpose in ('commentary', 'summary') and app.state.hub.active('demo') == 0:
                return False
            return db.reserve_ai_request(purpose)
        app.state.ai = Gemini(settings.gemini_key, settings.gemini_model, reserve_ai)
        app.state.push = WicketPush(db)
        app.state.service = MatchService(db, app.state.hub, app.state.ai, app.state.push)
        if settings.admin_email and settings.admin_password:
            if len(settings.admin_password) < 8:
                raise RuntimeError('ADMIN_PASSWORD must contain at least 8 characters')
            existing = db.user_by_email(settings.admin_email)
            if existing is None:
                db.create_user(settings.admin_email, 'Match Admin', await asyncio.to_thread(hash_password, settings.admin_password), 'admin')
            elif existing['role'] != 'admin':
                logger.warning('Configured admin email belongs to an existing fan; choose another ADMIN_EMAIL.')
        simulator_task = asyncio.create_task(app.state.service.run(settings.ball_interval)) if settings.simulator else None
        commentary_task = asyncio.create_task(app.state.service.commentary_worker()) if app.state.ai.enabled else None
        push_task = asyncio.create_task(app.state.push.run())
        try:
            yield
        finally:
            if simulator_task:
                simulator_task.cancel()
                await asyncio.gather(simulator_task, return_exceptions=True)
            if commentary_task:
                commentary_task.cancel()
                await asyncio.gather(commentary_task, return_exceptions=True)
            push_task.cancel()
            await asyncio.gather(push_task, return_exceptions=True)
            await app.state.service.close()
            db.close()

    app = FastAPI(title='Krikbuzz Live', version='1.0.0', lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=list(settings.origins), allow_credentials=False,
                       allow_methods=['GET', 'POST', 'OPTIONS'], allow_headers=['Authorization', 'Content-Type'])

    @app.get('/api/health')
    async def health():
        return {'status': 'ok'}

    @app.post('/api/auth/signup', status_code=status.HTTP_201_CREATED)
    async def signup(body: Signup, request: Request):
        db = request.app.state.db
        if db.user_by_email(body.email):
            raise HTTPException(status_code=409, detail='An account with this email already exists')
        password_hash = await asyncio.to_thread(hash_password, body.password)
        try:
            user = db.create_user(body.email, body.name, password_hash)
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail='An account with this email already exists')
        return {'token': issue_token(user['id'], request.app.state.secret), 'user': public_user(user)}

    @app.post('/api/auth/login')
    async def login(body: Login, request: Request):
        user = request.app.state.db.user_by_email(body.email)
        if not user or not await asyncio.to_thread(verify_password, body.password, user['password_hash']):
            raise HTTPException(status_code=401, detail='Invalid email or password')
        return {'token': issue_token(user['id'], request.app.state.secret), 'user': public_user(user)}

    @app.get('/api/auth/me')
    async def me(user=Depends(require_user)):
        return {'user': public_user(user)}

    @app.get('/api/matches')
    async def matches(request: Request):
        match = request.app.state.db.match()
        match['online'] = request.app.state.hub.online('demo')
        match['ai_enabled'] = request.app.state.ai.enabled
        match['ai_status'] = request.app.state.service.ai_status()['status']
        match['active_viewers'] = request.app.state.hub.active('demo')
        return {'matches': [match]}

    @app.get('/api/matches/{match_id}')
    async def match(match_id: str, request: Request):
        db = require_match(request, match_id)
        result = db.match(match_id)
        result['online'] = request.app.state.hub.online(match_id)
        result['ai_enabled'] = request.app.state.ai.enabled
        result['ai_status'] = request.app.state.service.ai_status()['status']
        result['active_viewers'] = request.app.state.hub.active(match_id)
        return result

    @app.get('/api/matches/{match_id}/balls')
    async def balls(match_id: str, request: Request, since: int = Query(0, ge=0),
                    limit: int | None = Query(None, ge=1, le=MAX_REPLAY_PAGE_SIZE),
                    until: int | None = Query(None, ge=0)):
        db = require_match(request, match_id)
        latest = db.state(match_id)['last_seq']
        end = min(until, latest) if until is not None else latest
        if limit is not None:
            rows = db.ball_page(match_id, since, end, limit)
            return Response('{"balls":[' + ','.join(row['event'] for row in rows) + ']}', media_type='application/json')

        # The original contract returns every missed ball. Stream its JSON array
        # from bounded pages so even a full history never fills the server's RAM.
        async def stream_history():
            cursor = since
            separator = ''
            yield '{"balls":['
            while cursor < end:
                page = db.ball_page(match_id, cursor, end)
                if not page:
                    break
                yield separator + ','.join(row['event'] for row in page)
                cursor = page[-1]['seq']
                separator = ','
                await asyncio.sleep(0)
            yield ']}'

        return StreamingResponse(stream_history(), media_type='application/json')

    @app.get('/api/matches/{match_id}/push/key')
    async def push_key(match_id: str, request: Request):
        require_match(request, match_id)
        return {'public_key': request.app.state.push.public_key}

    @app.post('/api/matches/{match_id}/push/subscribe')
    async def push_subscribe(match_id: str, body: PushSubscription, request: Request):
        db = require_match(request, match_id)
        client = request.headers.get('cf-connecting-ip') or (request.client.host if request.client else 'unknown')
        if not db.reserve_push(client):
            raise HTTPException(status_code=429, detail='Too many subscription attempts. Try again in a minute.')
        if not valid_endpoint(body.endpoint) or not valid_keys(body.auth, body.p256dh):
            raise HTTPException(status_code=422, detail='Unsupported or invalid browser push subscription')
        try:
            db.subscribe_push(body.endpoint, body.auth, body.p256dh)
        except PermissionError:
            raise HTTPException(status_code=403, detail='Subscription credentials do not match')
        except OverflowError as error:
            raise HTTPException(status_code=503, detail=str(error))
        return {'subscribed': True}

    @app.post('/api/matches/{match_id}/push/status')
    async def push_status(match_id: str, body: PushDevice, request: Request):
        return {'subscribed': require_match(request, match_id).is_push_subscribed(body.endpoint, body.auth)}

    @app.post('/api/matches/{match_id}/push/unsubscribe')
    async def push_unsubscribe(match_id: str, body: PushDevice, request: Request):
        require_match(request, match_id).unsubscribe_push(body.endpoint, body.auth)
        return {'subscribed': False}

    @app.websocket('/ws')
    async def websocket(socket: WebSocket, matchId: str = 'demo', since: int = Query(0, ge=0)):
        if matchId != 'demo':
            await socket.close(code=1008, reason='Match not found')
            return
        db = socket.app.state.db
        # Clamp a cursor from another database so the reconnect cannot silently suppress future balls.
        since = min(since, db.state(matchId)['last_seq'])
        await socket.app.state.hub.stream(matchId, socket, db, since)

    @app.post('/api/matches/{match_id}/predictions', status_code=201)
    async def predict(match_id: str, body: PredictionInput, request: Request, user=Depends(require_user)):
        db = require_match(request, match_id)
        try:
            prediction = db.create_prediction(match_id, user['id'], body.innings, body.over, body.bucket)
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail='You already predicted this over')
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error))
        return {'prediction': prediction}

    @app.get('/api/matches/{match_id}/predictions')
    async def predictions(match_id: str, request: Request, user=Depends(require_user)):
        return {'predictions': require_match(request, match_id).predictions(match_id, user['id'])}

    @app.get('/api/matches/{match_id}/leaderboard')
    async def leaderboard(match_id: str, request: Request):
        return {'leaderboard': require_match(request, match_id).leaderboard(match_id)}

    @app.get('/api/matches/{match_id}/chat')
    async def chat_history(match_id: str, request: Request):
        return {'messages': require_match(request, match_id).chat_history(match_id)}

    @app.post('/api/matches/{match_id}/chat', status_code=201)
    async def chat(match_id: str, body: ChatInput, request: Request, user=Depends(require_user)):
        db = require_match(request, match_id)
        if not db.reserve_chat(match_id, user['id']):
            raise HTTPException(status_code=429, detail='You can send 5 messages per 10 seconds. Please wait a moment.', headers={'Retry-After': '10'})
        if not await request.app.state.ai.moderate(body.text):
            raise HTTPException(status_code=422, detail='This message was blocked by chat moderation.')
        message = db.add_chat(match_id, user['id'], body.text)
        request.app.state.hub.publish(match_id, {'type': 'chat', 'message': message})
        return {'message': message}

    @app.post('/api/matches/{match_id}/ask')
    async def ask(match_id: str, body: AskInput, request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
        db = require_match(request, match_id)
        if credentials:
            user = await require_user(request, credentials)
            client_key = f"user:{user['id']}"
        else:
            client_key = f"ip:{request.client.host if request.client else 'unknown'}"
        if not db.reserve_ask(client_key):
            raise HTTPException(status_code=429, detail='Please wait a moment before asking another question.', headers={'Retry-After': '60'})
        score = db.match(match_id)['scoreboard']
        return await answer_question(request.app.state.ai, body.question, score, db.current_match_balls(match_id, score['innings']))

    @app.get('/api/matches/{match_id}/ai-controls')
    async def ai_controls(match_id: str, request: Request, user=Depends(require_admin)):
        require_match(request, match_id)
        return request.app.state.service.ai_status()

    @app.post('/api/matches/{match_id}/ai-controls')
    async def update_ai_controls(match_id: str, body: AIControlsInput, request: Request, user=Depends(require_admin)):
        db = require_match(request, match_id)
        db.update_ai_controls(body.enabled, body.daily_budget)
        return request.app.state.service.ai_status()

    @app.post('/api/matches/{match_id}/simulate')
    async def simulate(match_id: str, request: Request, body: SimulateInput | None = None, user=Depends(require_admin)):
        require_match(request, match_id)
        return {'ball': request.app.state.service.tick(body.outcome if body else None)}

    frontend = ROOT / 'frontend' / 'dist'
    if frontend.is_dir():
        @app.get('/sw.js', include_in_schema=False)
        async def service_worker():
            path = frontend / 'sw.js'
            if not path.is_file():
                raise HTTPException(status_code=404, detail='Service worker unavailable')
            return FileResponse(path, media_type='text/javascript', headers={'Cache-Control': 'no-cache, no-store, must-revalidate'})

        app.mount('/', StaticFiles(directory=frontend, html=True), name='frontend')
    return app


app = create_app()

