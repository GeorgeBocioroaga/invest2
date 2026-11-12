from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", case_sensitive=False)

    APP_NAME: str = "Invest2"
    ENV: str = "dev"
    LOG_LEVEL: str = "INFO"

    DATABASE_URL: str = "sqlite:///./data/app.db"
    AUTO_CREATE_DB: bool = True

    SCHEDULER_ENABLED: bool = True
    INGEST_INTERVAL_MIN: int = 30

    SUBREDDITS: str = "wallstreetbets,stocks,investing,valueinvesting"
    REDDIT_LISTING: str = "hot"
    REDDIT_TOP_TIME: str = "day"
    REDDIT_LIMIT: int = 50
    REDDIT_MAX_PAGES: int = 2
    REDDIT_MODE: str = "public_json"
    REDDIT_BASE_URL: str = "https://www.reddit.com"
    REDDIT_USER_AGENT: str = "invest2-mvp (public json)"
    REDDIT_TIMEOUT_SEC: int = 15
    REDDIT_MIN_DELAY_SECONDS: float = 1.2
    REDDIT_MAX_RETRIES: int = 2
    REDDIT_BACKOFF_BASE_SECONDS: int = 2
    REDDIT_BACKOFF_MAX_SECONDS: int = 30
    REDDIT_MAX_REQUESTS_PER_MIN: int = 60
    STORE_SELFTEXT: bool = False

    JOB_REDDIT_ENABLED: bool = True
    JOB_REDDIT_INTERVAL_MINUTES: int = 10
    JOB_FINANCE_ENABLED: bool = True
    JOB_FINANCE_INTERVAL_MINUTES: int = 60

    FUNDAMENTALS_INTERVAL_HOURS: int = 24
    EARNINGS_INTERVAL_HOURS: int = 24
    RANKING_INTERVAL_MIN: int = 60
    BACKTEST_INTERVAL_HOURS: int = 24

    METRICS_ENABLED: bool = True

    GEMINI_API_KEY: str = ""

    TICKER_EXCLUSIONS: str = "US,USA,YOLO,CEO,CFO,AI,DD,ETF,IPO,ATH,USD,SEC,FED"

    SCORE_WEIGHT_TREND: float = 0.4
    SCORE_WEIGHT_SENTIMENT: float = 0.3
    SCORE_WEIGHT_FUNDAMENTAL: float = 0.3
    LOW_MENTIONS_THRESHOLD: int = 5
    PENALTY_LOW_MENTIONS: float = 10.0
    MICROCAP_THRESHOLD: float = 2_000_000_000
    PENALTY_MICROCAP: float = 10.0
    MICROCAP_PENALTY_ENABLED: bool = True

    # NOU (2026-06): tratarea acțiunilor fără date analyst (Future Score gol/parțial).
    # În loc ca Future Score = 0 să îngroape acțiunea (70% din scor pierdut),
    # ponderile se redistribuie automat spre semnalul Reddit, iar lipsa datelor
    # se reflectă printr-o penalizare proporțională cu acoperirea lipsă.
    PENALTY_LOW_DATA: float = 8.0
    LOW_DATA_PENALTY_ENABLED: bool = True

    # NOU (2026-06): lexicon financiar WSB pentru VADER (tendies, bagholder, mooning...).
    # Îmbunătățește sentimentul pe limbajul specific subreddit-urilor de investiții.
    WSB_LEXICON_ENABLED: bool = True

    @property
    def subreddits_list(self) -> list[str]:
        return [s.strip() for s in self.SUBREDDITS.split(",") if s.strip()]

    @property
    def ticker_exclusions_set(self) -> set[str]:
        return {s.strip().upper() for s in self.TICKER_EXCLUSIONS.split(",") if s.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()
