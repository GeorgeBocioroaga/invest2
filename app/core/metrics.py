from prometheus_client import Counter, Gauge

REDDIT_HTTP_REQUESTS = Counter(
    "reddit_http_requests_total",
    "Total Reddit HTTP requests",
    ["status"],
)
REDDIT_INGEST_RUNS = Counter("reddit_ingest_runs_total", "Reddit ingestion runs")
REDDIT_INGEST_ERRORS = Counter("reddit_ingest_errors_total", "Reddit ingestion errors")
REDDIT_POSTS_INGESTED = Counter("reddit_posts_ingested_total", "New Reddit posts ingested")
REDDIT_SUBREDDITS_UNAVAILABLE = Counter(
    "reddit_subreddit_unavailable_total",
    "Subreddits marked unavailable",
)
LAST_REDDIT_INGEST_TS = Gauge(
    "reddit_last_ingest_timestamp",
    "Unix timestamp of last successful Reddit ingest",
)

FINANCE_REFRESH_RUNS = Counter("finance_refresh_runs_total", "Finance refresh runs")
FINANCE_REFRESH_ERRORS = Counter("finance_refresh_errors_total", "Finance refresh errors")
FINANCE_TICKERS_REFRESHED = Counter("finance_tickers_refreshed_total", "Tickers refreshed")
LAST_FINANCE_REFRESH_TS = Gauge(
    "finance_last_refresh_timestamp",
    "Unix timestamp of last finance refresh",
)
