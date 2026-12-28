from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Configurare statică din .env.

    Valorile care se pot modifica din UI (ponderi scoring, prag microcap, sortări
    Reddit) au doar valoarea implicită aici; valoarea efectivă se citește prin
    `app.services.runtime_settings`, care suprascrie din tabela `settings_kv`.
    """

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    APP_NAME: str = "Invest2"
    # Interface and report language: en (primary) or ro; each visitor can switch it from the header
    DEFAULT_LANGUAGE: str = "en"
    ENV: str = "dev"
    LOG_LEVEL: str = "INFO"

    DATABASE_URL: str = "sqlite:///./data/app.db"
    AUTO_CREATE_DB: bool = True

    # ── Scheduler ────────────────────────────────────────────────────────────
    SCHEDULER_ENABLED: bool = True
    INGEST_INTERVAL_MIN: int = 30
    RANKING_INTERVAL_MIN: int = 60
    FUNDAMENTALS_INTERVAL_HOURS: int = 24
    EARNINGS_INTERVAL_HOURS: int = 24
    BACKTEST_INTERVAL_HOURS: int = 24
    ALERTS_INTERVAL_MIN: int = 60  # the alert engine (app/services/alerts.py): no AI calls
    # Daily copy of the database (VACUUM INTO) in BACKUP_DIR; the newest BACKUP_KEEP automatic copies are kept
    BACKUP_DIR: str = "data/backups"
    BACKUP_KEEP: int = 7
    # Retention, run before each backup (python -m app.cli compact): score snapshots older than this many days
    # keep only the last one per symbol and day; analysis stage outputs of runs finished longer ago are dropped
    RETENTION_HOURLY_SCORE_DAYS: int = 14
    RETENTION_RUN_STAGE_DAYS: int = 30
    # Other host names this app is opened under (comma-separated), besides 127.0.0.1 / localhost / ::1: a POST whose
    # Origin is not one of them is refused (app/web/security.py)
    LOCAL_HOSTS: str = ""
    # Who may set the client address and scheme through X-Forwarded-For / X-Forwarded-Proto (comma-separated IPs or
    # networks): a reverse proxy on this PC. Behind a proxy elsewhere (Docker's gateway, another host) add its
    # address; "*" believes anyone, so only when nothing but the proxy can reach the app
    TRUSTED_PROXY_HOSTS: str = "127.0.0.1,::1"
    # Disk cache of SEC answers (app/services/sec_cache.py): company list 7 days, filing index 6 h, XBRL facts 24 h,
    # parsed Form 4 forever (filed forms never change)
    SEC_CACHE_DIR: str = "data/cache/sec"
    SEC_CACHE_ENABLED: bool = True

    # ── Reddit ───────────────────────────────────────────────────────────────
    SUBREDDITS: str = "wallstreetbets,stocks,investing,valueinvesting"
    # auto = OAuth if REDDIT_CLIENT_ID/SECRET are set, otherwise the Arctic Shift archive (arctic).
    # Other values: oauth | arctic | public_json | rss. The /settings page can override it (stored in the database).
    REDDIT_MODE: str = "auto"
    REDDIT_LISTING: str = "hot,new"
    REDDIT_TOP_TIME: str = "day"
    REDDIT_LIMIT: int = 100
    REDDIT_MAX_PAGES: int = 2
    REDDIT_BASE_URL: str = "https://www.reddit.com"
    REDDIT_OAUTH_BASE_URL: str = "https://oauth.reddit.com"
    REDDIT_USER_AGENT: str = "invest2/1.0 (personal research app)"
    REDDIT_CLIENT_ID: str = ""
    REDDIT_CLIENT_SECRET: str = ""
    REDDIT_TIMEOUT_SEC: int = 15
    # ApeWisdom (decision D2): mentions of each ticker across the stock subreddits in the past 24 hours, counts only
    APEWISDOM_ENABLED: bool = True
    APEWISDOM_FILTER: str = "all-stocks"  # all-stocks / wallstreetbets / stocks / investing / options …
    APEWISDOM_PAGES: int = 2  # 100 tickers per page, most mentioned first
    APEWISDOM_VALIDATE_PER_RUN: int = 15  # new symbols checked with yfinance per run
    APEWISDOM_TOP_RANK: int = 100  # tickers ranked this high become candidates for the ranking
    APEWISDOM_TREND_SCALE: int = 2000  # ApeWisdom mentions in 7 days that give a trend score of 100 (log scale)
    REDDIT_MIN_DELAY_SECONDS: float = 1.2
    # Feed-urile neautentificate sunt limitate la ~10 cereri/minut
    REDDIT_RSS_MIN_DELAY_SECONDS: float = 6.5
    REDDIT_MAX_RETRIES: int = 2
    REDDIT_BACKOFF_BASE_SECONDS: int = 2
    REDDIT_BACKOFF_MAX_SECONDS: int = 30
    REDDIT_MAX_REQUESTS_PER_MIN: int = 60
    # Câte postări (cele mai comentate) per subreddit primesc fetch de comentarii în modul OAuth
    REDDIT_COMMENT_POSTS_PER_SUB: int = 5
    REDDIT_COMMENTS_PER_POST: int = 100
    STORE_SELFTEXT: bool = True
    # Arctic Shift live (reddit_arctic.py): Reddit posts and comments from the archive, in place of the blocked feeds
    ARCTIC_BACKFILL_DAYS: int = 7  # the first run reads the posts of the past week (the window of the Reddit score)
    ARCTIC_POST_PAGES: int = 40  # pages of 100 posts, per subreddit and run
    ARCTIC_COMMENT_HOURS: int = 24
    ARCTIC_COMMENT_PAGES: int = 3  # the newest 300 comments per subreddit and run
    ARCTIC_OVERLAP_MINUTES: int = 60  # re-read each run, for rows that reach the archive late
    ARCTIC_SCORE_MIN_AGE_HOURS: float = 12  # votes captured sooner after posting (almost always 0-1) are not kept

    METRICS_ENABLED: bool = True

    # ── AI ───────────────────────────────────────────────────────────────────
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-4-hydrogen"
    # Model pentru analiza de companie (cu Google Search); gol = GEMINI_MODEL
    GEMINI_RESEARCH_MODEL: str = ""

    # ── Model local (LM Studio, API compatibil OpenAI) pentru raportul de analist ──
    # auto = modelul încărcat în LM Studio dacă serverul răspunde, altfel Gemini; local = doar local; gemini = doar Gemini
    REPORT_PROVIDER: str = "auto"
    LOCAL_LLM_URL: str = "http://localhost:1234"
    # gol = modelul de chat încărcat în LM Studio; altfel id-ul lui (ex. qwen/qwen3.8-27b), folosit doar dacă e încărcat
    LOCAL_LLM_MODEL: str = ""
    # What the "Start the local model" button loads (lms load <key>), and with what context (thinking needs 32768)
    LOCAL_LLM_LOAD_MODEL: str = "qwen/qwen3.8-27b"
    LOCAL_LLM_CONTEXT: int = 32768
    # LM Studio unloads the model after this many minutes without use (frees the GPU memory); 0 = keep it loaded
    LOCAL_LLM_IDLE_MINUTES: int = 60
    # a report with "Local model" chosen starts LM Studio and loads the model by itself when it is not ready
    LOCAL_LLM_AUTOSTART: bool = True
    # medium = „gândește" înainte (pe AVGO: 46 de cifre verificate vs. 24, dar ~20 min în loc de ~6; cere context 32768);
    # none = răspunde direct; low / high = mai puțină / mai multă gândire
    LOCAL_LLM_REASONING: str = "medium"
    # secunde; un model de 27B care nu încape complet pe placa video scrie ~5 token/s (cu gândire: 20+ minute)
    LOCAL_LLM_TIMEOUT: int = 3600
    # Modelul local caută singur pe internet înainte de raport (căutare web/știri + citirea paginilor, fără cheie)
    LOCAL_LLM_WEB: bool = True
    LOCAL_LLM_WEB_MAX_CALLS: int = 6
    # Pages read by the local model are cached on disk this many days (0 = no cache); refusals for a day
    PAGE_CACHE_DIR: str = "data/cache/pages"
    PAGE_CACHE_DAYS: float = 7.0
    # After the check, one short call rewrites the sentences with unverified figures: local = only the local
    # model's reports (no Gemini request spent), all = also Gemini (1 request of the daily limit), off
    REPORT_REPAIR: str = "local"
    # „Gândirea" la alegerea căutărilor și la scrierea notelor (raportul folosește LOCAL_LLM_REASONING)
    LOCAL_LLM_RESEARCH_REASONING: str = "low"
    # The answer is read as it is written: progress, tokens/s, cancel (closing the stream stops LM Studio)
    LOCAL_LLM_STREAM: bool = True
    # The local report in 3 short passes with a KV-cache-friendly prefix and a checkpoint each (WP-06); False = one
    # long answer as before. Gemini always writes it in one call (its free tier has ~20 requests a day).
    LOCAL_LLM_SECTIONED: bool = True
    # seconds without any new token before a call counts as stuck (prompt processing alone can take minutes)
    LOCAL_LLM_READ_TIMEOUT: int = 900

    # ── Background analysis runs (time budgets per stage, decision D1 c) ─────
    # minutes for the local model's web research; when it runs out the report is written with what was found
    ANALYSIS_WEB_BUDGET_MIN: int = 20
    # minutes for writing the local report; when it runs out the partial answer is kept if usable
    ANALYSIS_REPORT_BUDGET_MIN: int = 90
    # minutes for the whole run (all stages); 0 = no global limit
    ANALYSIS_TOTAL_BUDGET_MIN: int = 150
    # Gemini free tier: requests per day (Pacific time); the counter blocks new calls at the limit; 0 = no limit
    GEMINI_DAILY_LIMIT: int = 20

    # ── Analiză companie (/analiza) ──────────────────────────────────────────
    # SEC EDGAR cere un email de contact în User-Agent; gol = fără date SEC
    SEC_CONTACT_EMAIL: str = ""
    ANALYSIS_CACHE_HOURS: int = 24
    # Cercetarea web Gemini (consens istoric, KPI de sector, profil) se refolosește cât timp nu s-a raportat
    # alt trimestru, dar cel mult atâtea zile; 0 = caută din nou la fiecare generare
    ANALYSIS_RESEARCH_CACHE_DAYS: int = 30

    # ── NLP ──────────────────────────────────────────────────────────────────
    TICKER_EXCLUSIONS: str = ""
    WSB_LEXICON_ENABLED: bool = True
    # "ensemble" = media VADER + FinTwitBERT (poziția bullish/bearish, local pe CPU); "vader" = doar VADER.
    # Fără torch/transformers instalate, "ensemble" revine automat la VADER.
    SENTIMENT_MODEL: str = "ensemble"
    SENTIMENT_HF_MODEL: str = "StephanAkkerman/FinTwitBERT-sentiment"

    # ── Scoring (valori implicite; suprascrise din /settings) ───────────────
    # The Reddit trend is not rewarded until it proves itself (SCR-07): studies find attention spikes are followed by
    # negative returns over 1–20 days, and the app's own backtest has too few dates to say otherwise. Spikes are
    # shown as a "hype risk" warning instead. Sentiment keeps a small weight (accuracy on Reddit text tops out ~69%).
    # 2026-11-24, from the backtests: Reddit attention and tone predicted nothing over two years (history_backtest),
    # price momentum did over nine (price_factors); the analysts' Future Score is still being measured live
    # WP-08 (Quant v2): the score also takes the EPS estimate revisions and the quality of the business; the insider
    # factor (SEC Form 4) is computed and stored with weight 0 until /performance has enough independent periods
    SCORE_WEIGHT_FUNDAMENTAL: float = 0.30
    SCORE_WEIGHT_REVISIONS: float = 0.25
    SCORE_WEIGHT_QUALITY: float = 0.20
    SCORE_WEIGHT_MOMENTUM: float = 0.25
    SCORE_WEIGHT_INSIDER: float = 0.0
    SCORE_WEIGHT_TREND: float = 0.0
    SCORE_WEIGHT_SENTIMENT: float = 0.0
    # The daily fundamentals job refreshes the Form 4 filings of the watchlist plus this many top-ranked stocks
    INSIDER_REFRESH_TOP: int = 30
    LOW_MENTIONS_THRESHOLD: int = 5
    PENALTY_LOW_MENTIONS: float = 10.0
    MICROCAP_THRESHOLD: float = 2_000_000_000
    PENALTY_MICROCAP: float = 10.0
    MICROCAP_PENALTY_ENABLED: bool = True
    # Acțiunile fără date analyst: ponderea Future se redistribuie spre Reddit,
    # iar lipsa datelor se penalizează proporțional cu acoperirea lipsă.
    PENALTY_LOW_DATA: float = 8.0
    LOW_DATA_PENALTY_ENABLED: bool = True

    # Câte zile în urmă contează o mențiune pentru ranking
    RANKING_LOOKBACK_DAYS: int = 7

    @property
    def subreddits_list(self) -> list[str]:
        return [s.strip() for s in self.SUBREDDITS.split(",") if s.strip()]

    @property
    def extra_local_hosts(self) -> list[str]:
        return [s.strip().lower() for s in self.LOCAL_HOSTS.split(",") if s.strip()]

    @property
    def trusted_proxy_hosts(self) -> list[str]:
        return [s.strip() for s in self.TRUSTED_PROXY_HOSTS.split(",") if s.strip()]

    @property
    def ticker_exclusions_set(self) -> set[str]:
        return {s.strip().upper() for s in self.TICKER_EXCLUSIONS.split(",") if s.strip()}

    @property
    def reddit_oauth_configured(self) -> bool:
        return bool(self.REDDIT_CLIENT_ID and self.REDDIT_CLIENT_SECRET)

    @property
    def effective_reddit_mode(self) -> str:
        mode = (self.REDDIT_MODE or "auto").strip().lower()
        if mode == "rss_fallback":  # denumire veche
            return "rss"
        if mode == "auto":
            return "oauth" if self.reddit_oauth_configured else "arctic"
        if mode == "oauth" and not self.reddit_oauth_configured:
            return "arctic"
        return mode


@lru_cache
def get_settings() -> Settings:
    return Settings()
