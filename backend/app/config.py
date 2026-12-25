import os
from dataclasses import dataclass
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def load_env() -> None:
    path = ROOT / '.env'
    if path.exists():
        for line in path.read_text(encoding='utf-8').splitlines():
            key, separator, value = line.partition('=')
            if separator and key.strip() and not key.lstrip().startswith('#'):
                os.environ.setdefault(key.strip(), value.strip().strip('"\''))


@dataclass(frozen=True)
class Settings:
    database: str
    ball_interval: float = 2.5
    overs: int = 5
    jwt_secret: str = ''
    admin_email: str = ''
    admin_password: str = ''
    gemini_key: str = ''
    gemini_model: str = 'gemini-3.5-flash-lite'
    ai_daily_budget: int = 200
    origins: tuple[str, ...] = ('http://localhost:5173', 'http://127.0.0.1:5173')
    simulator: bool = True

    @classmethod
    def from_env(cls) -> 'Settings':
        load_env()
        database = os.getenv('DATABASE_PATH', 'data/krikbuzz.sqlite3')
        if database != ':memory:' and not Path(database).is_absolute():
            database = str(ROOT / database)
        return cls(
            database=database,
            ball_interval=min(3.0, max(0.2, float(os.getenv('BALL_INTERVAL_SECONDS', '2.5')))),
            overs=max(1, min(20, int(os.getenv('OVERS_PER_INNINGS', '5')))),
            jwt_secret=os.getenv('JWT_SECRET', ''),
            admin_email=os.getenv('ADMIN_EMAIL', '').strip().lower(),
            admin_password=os.getenv('ADMIN_PASSWORD', ''),
            gemini_key=os.getenv('GEMINI_API_KEY', ''),
            gemini_model=os.getenv('GEMINI_MODEL', 'gemini-3.5-flash-lite'),
            ai_daily_budget=max(1, min(100000, int(os.getenv('AI_DAILY_BUDGET', '200')))),
            origins=tuple(origin.strip() for origin in os.getenv(
                'FRONTEND_ORIGINS', 'http://localhost:5173,http://127.0.0.1:5173'
            ).split(',') if origin.strip()),
            simulator=os.getenv('SIMULATOR_ENABLED', 'true').lower() != 'false',
        )

