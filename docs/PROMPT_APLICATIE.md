# Invest2: what I want from the app

I am building **Invest2**, a personal research tool for US stocks. It is mine alone, it runs locally, and it is already working.
Below is what I want it to do and how well, plus the constraints, the current design and what research on similar tools found.
The section "Your task" at the end says what I want from you.

Tags: **[built]** works today · **[partial]** partly done · **[missing]** wanted, not built · **[proposed]** suggested, not yet confirmed by me.

---

## 1. Purpose

The app answers two questions:

1. **What deserves my attention now?** (discovery). It starts from the stocks discussed on investing subreddits, combines them
   with analyst expectations and ranks them in an explainable way.
2. **What do I think about company X?** (analysis). On request it builds an analysis from verified data (official sources),
   plus an AI-written report in which every number is checked.

It supports decisions. It does not decide, trade or give financial advice. Every page has a disclaimer.

### Principles

| # | Principle | In practice |
|---|---|---|
| P1 | Signal quality before speed and UI | A slow, correct analysis beats a fast, weak one. No feature may lower data quality. |
| P2 | No number without provenance | Every value shows its source: verified data, a cited source, or an "unverified" label. |
| P3 | Libraries first, AI only for what is missing | Gemini free tier gives ~20 requests/day. Whatever yfinance, SEC or RSS provide is not asked from AI. |
| P4 | Local first; quality before speed | The local model has priority when loaded. I chose a 27B model with "thinking" over a faster, weaker one. |
| P5 | Explainable | Every score breaks down into components and formulas. |
| P6 | English first, Romanian one click away | UI, AI prompts and reports are in English; an EN/RO switch translates the UI. |

## 2. User and environment

- One user (me), on a Windows 11 PC, in the browser at `127.0.0.1:8000`. No accounts.
- Hardware: AMD RX 9070 XT (16 GB VRAM), 48 GB RAM. The app starts LM Studio and loads the model when a local report
  needs it, and the model unloads itself after 60 idle minutes.
- Main interest: AI companies (chips, equipment, infrastructure, hyperscalers, software).
- The app does not run continuously yet (an autostart script exists but is not installed), so live data has gaps.
- Budget: 0 per month. Free data sources only.

## 3. Use cases

1. See which stocks are discussed and how they rank; filter by period, source, minimum mentions; export CSV.
2. See what changed since yesterday (risers, fallers, new entries).
3. Open a ticker: mentions and sentiment over time, source posts, AI summary of the discussion, fundamentals.
4. Request a full company analysis and read the report.
5. Choose who writes the report (auto / local / Gemini), whether the local model searches the web, and the sector profile.
6. Follow a watchlist and an earnings calendar.
7. Check whether the score predicted returns.
8. Change subreddits, weights and thresholds without restarting.
9. See job status and run jobs manually.

## 4. Functional requirements

### 4.1 Reddit collection

- [built] Collect posts and comments from configurable subreddits, without duplicates, no HTML scraping. Default source
  since 2026-11-23: the Arctic Shift archive (new posts and the newest comments, captured seconds after posting, minus
  moderator-removed ones; no usable vote counts). Reddit RSS and public JSON are blocked since 2026-11-15; OAuth is
  implemented but not configured (new apps need Reddit's approval).
- [built] Polite limits with an honest User-Agent: Arctic Shift at most 1 request/s with back-off; RSS 6.5 s between
  requests, stop after 3× HTTP 429.
- [built] Show data coverage: last successful ingest and days without data (`/admin/status`, sidebar).
- [built] Current attention (mentions per ticker across Reddit, last 24 h) from the ApeWisdom API; its top 100 become
  ranking candidates.
- [built] Arctic Shift history import: post titles from the active subreddits over the last 2 years (~446,000 posts),
  kept as daily totals, plus a historical backtest of the Reddit components (result in 4.3). No comments; not 2018–2026.

### 4.2 Tickers and sentiment

- [built] Extract symbols from title, body and comments ($cashtag, exchange:symbol, uppercase), with exclusions for acronyms and common words.
- [built] Accept only real stocks/ETFs on major US exchanges (price ≥ $0.50, market cap ≥ $50M), validated via yfinance and cached.
  A network error must not mark a symbol invalid.
- [built] Sentiment per mention and per ticker, from the sentences that mention it: average of VADER and FinTwitBERT (VADER only
  without torch). Low-mention tickers are shrunk toward neutral.
- [built] Measured precision: ≥ 90% of accepted mentions are real tickers, on a hand-labelled sample kept in the repo.
  200 mentions: 94.6% real tickers; the errors got new rules.
- [built] The 95 hand-labelled sentiment mentions are kept with a command that re-runs the method comparison (VADER
  Spearman 0.36; VADER + FinTwitBERT 0.39, but it pushes neutral text toward bullish).
- [built] Ambiguous symbols that are also words are accepted only as $cashtags; "SI" is not a ticker; SPY and index ETFs are
  benchmarks, not ranked; sentiment only from single-ticker posts.

### 4.3 Score and ranking

- [built] Future Score 0–100 from analyst data (upside, EPS and revenue growth, consensus, PEG), with data coverage reported.
- [built] Reddit Score over 7 days: trend (volume, 24h burst, quality, author diversity) plus sentiment.
- [built] Total score with coverage-adapted weights and penalties (few mentions, microcap, missing data); the breakdown is saved with each score.
- [built] Weights and thresholds editable from `/settings` without restart.
- [built] Daily capture of every score, compared with the excess return over SPY at +7 and +30 days; `/performance` shows
  correlation per component and returns by quartile.
- [built] Evaluation done the way quant practitioners do it: correlation (IC) per capture date, then mean, t-stat and % of
  positive dates; quartiles per date; horizons +1/+5/+10/+20/+30 days; control for the prior 5–20 day return.
- [partial] `/performance` states how solid the evaluation is: number of **independent (non-overlapping) periods**, confidence
  interval, and a "not enough data" message below a threshold. No weight calibration before the threshold.
- [built] Do not reward the Reddit trend until proven: default weight 0, and a sudden mention spike on a small stock after a
  price run-up shows as a "hype risk" warning. Sentiment weight 0 too.
- [built] A price momentum component (12-1 month momentum and the distance from the 52-week high, as percentiles within
  each run; neutral 50 without price history), chosen after a 9-year price-factor backtest. Default weights since
  2026-11-24: Future 0.5, Momentum 0.5, Reddit trend 0, sentiment 0.
- [partial] Measure the trend as **abnormal** mentions vs the ticker's 30-day average, upvote-weighted when available; show the
  call/put mention ratio separately.

Current evidence (2026-11-27):
- Live capture: 2,521 outcomes from 11 capture dates (June 1 to Nov 26), below the 20 independent periods needed for a verdict.
- Reddit, on 100 weeks of archived history (161 symbols): attention, abnormal attention and tone show no signal at 5 or
  20 trading days (mean IC −0.015 to +0.038, all |t| ≤ 1.2).
- Price, on 474 weeks (2017–2026): 12-1 month momentum IC +0.052 (t 2.9) and the 52-week-high distance IC +0.049 (t 2.2)
  at 20 trading days, same sign in both halves; probably overstated, since the universe is today's discussed stocks.
- The analyst (Future) score has no free history, so it can only be checked live.

### 4.4 Signal pages

- [built] Dashboard (ranking, filters, summary, movers, CSV), ticker page (charts, source posts, fundamentals, link to analysis),
  on-demand AI summary of a Reddit thread, watchlist, earnings calendar, EN/RO switch remembered in a cookie.
- [built] Direct links to the company analysis from the dashboard and the watchlist.

### 4.5 Company analysis

- [built] On-demand analysis for any US ticker, cached 24h; "Regenerate" makes a new one; old analyses stay in history.
- [built] Structured data without AI: consensus estimates and revisions, analyst targets and actions, balance sheet and scores
  (Piotroski, Altman, Beneish), insiders (SEC Form 4), holders (13F), news, SEC filings.
- [built] Charts of actual vs estimate for 8 past and 4 future quarters (EPS, revenue, OCF, gross margin, sector KPIs), with the
  provenance of each estimate.
- [built] A VERIFIED DATA block built only from yfinance and SEC; comparisons (e.g. vs peer median) are computed by the app, not the model.
- [built] Fixed report structure: verdict on 3 axes (valuation, momentum, confidence); summary; fundamentals; sector analysis on
  the profile's themes; catalysts; 3 strengths and 3 risks with an early-warning signal; "what to watch" (indicator + threshold
  + when); discrepancies; sources.
- [built] Every number in the report is checked and coloured: green = in verified data, blue = in sources read, red = not found.
- [built] Per generation I choose the provider (auto / local / Gemini), whether the local model searches the web, and the sector
  profile (auto or manual). Auto = local if a model is loaded, else Gemini; if local fails, Gemini writes. Local = the
  app starts LM Studio and loads the model if needed.
- [built] Sector profiles with mandatory themes, KPIs, risks, searches and sources: 5 for AI sub-sectors, 8 general.
- [built] The local model searches the web itself, at most 6 tool calls, read-only tools, local addresses refused, page text
  treated as material, not instructions.
- [built] The latest earnings release (SEC 8-K) enters the report as source [S1].
- [built] Gemini economy: the web research is reused until the next reported quarter (≤ 30 days), so a regeneration costs 1 request.
  At the daily limit: a clear message and the last report from the past 30 days.
- [built] The report is written in the page language at generation time.
- [built] **Long generation must not depend on an open HTTP request.** It runs as a server job with saved state (stage,
  elapsed time), visible after closing or reloading the page; it can be cancelled (which also stops LM Studio); each finished
  stage's output is saved; after a restart a started run is "interrupted" with a **Resume** button, and a queued run is re-queued.
- [built] Per-stage time budgets for local reports (web research, report) instead of one 60-minute limit. When a budget runs
  out, no error: the report is written with what was gathered, or saved as partial and labelled.
- [built] Count Gemini requests for the current day (Pacific time) and show how many remain before generating.
- [partial] Show what changed since the previous report (verdict, new catalysts, metrics, new 8-K and Form 4; watch thresholds
  shown but not evaluated), computed by the app without AI.
- [built] Show the company's Reddit signal in the analysis.
- [built] App-computed checks, shown on the page and added to VERIFIED DATA: the price reaction to the last 8 earnings
  reports vs the S&P 500; the growth the price implies (reverse DCF on TTM and last-fiscal-year free cash flow); capex vs
  revenue, operating cash flow and depreciation, the implied useful life of assets, the server lives companies disclose
  and a 3-year server-life scenario (Michael Burry's depreciation argument); buybacks vs the shares given to employees,
  their market cost and the free cash flow left for shareholders (Burry's buyback argument).
- [built] A list of credible English sources (primary, financial press, specialist publications); blocked sites
  (aggregators, market-research mills) are removed from searches, news and Gemini research.
- [partial] **Code computes, the model writes**: every derived figure (growth, margins, CAGR, multiples, returns, peer medians)
  is computed by the app with an ID; the model writes the ID (e.g. `{F17}`) and the app inserts the formatted number.
  Built for the app's computed figures (`facts.py`); not every derived figure has an ID yet.
- [partial] The verifier accepts rounding, units, fiscal periods and figures derivable from verified data; a number is blue only
  if it appears in the saved text of a page read in the same run.
- [built] One short repair call only for sentences with red numbers ("replace with an ID or delete"); no hedging between values.
- [partial] Small context for the local model: only relevant chunks of pages read, cached pages, ~10 deduplicated news items
  (built); report written section by section (not built); thinking at least "low" on tool turns.

### 4.6 Operations

- [built] Periodic jobs: Reddit and ApeWisdom every 30 min, ranking every 60 min, fundamentals (with daily prices for
  momentum), earnings, backtest and backup daily. One at a time,
  with locks and history; overdue jobs run at startup.
- [built] `/health`, `/metrics` (Prometheus), JSON logs, `/admin/status` with "Run now"; CLI commands for every job and reprocessing.
- [built] Automatic daily database backup, keep the last N copies.
- [partial] Optional autostart at logon (Task Scheduler) so jobs and the backtest have no gaps: the script exists, not installed.
- [built] Stopping the app (Ctrl+C, reload) does not wait for a running generation: it cancels it, marks it interrupted and exits within seconds.

## 5. Quality requirements

| Attribute | Requirement |
|---|---|
| Correctness | Valuation, margins, consensus, balance sheet, targets and insider numbers come only from VERIFIED DATA. On a reference set of 10 tickers: ≤ 10% red numbers per report, none in the verdict's reasons. On 2026-11-27, 6 of 10 measured, 3.1% red overall: AMAT, GOOGL, JPM (local model) and NVDA (Gemini) 0%, GEV 2%, AVGO (Gemini) 17%. |
| Response time | Pages load in < 1 s; no network calls while rendering, only from generate buttons and jobs. |
| Analysis duration | Gemini ≤ 2 min. Local without web ~6 min (no thinking) to ~30 min (medium thinking). Local with web: within the chosen budget (today it can exceed 60 min). |
| Cost | 0 per month. Gemini: 3 requests for a first analysis or after a new quarter, 1 per regeneration, 1 per Reddit summary. |
| Graceful degradation | Works without Gemini key, LM Studio, SEC contact email, torch or Reddit OAuth; each gap is explained on the page. |
| Resilience | A failed external source doesn't break the page; a failed report keeps the web research and shows the previous report; a restart loses no jobs, and an interrupted generation can be resumed. |
| Security | Listens only on `127.0.0.1`; keys only in `.env`, never in logs or pages; web reading refuses local addresses; web text cannot command the model. |
| Compliance | Reddit API terms; SEC fair access (≤ 10 req/s with contact email; the app uses 5/s); honest User-Agent; disclaimer on every page. |
| Testability | Tests never touch the network, LM Studio or Gemini; all pass before any commit (376 today). |
| Maintainability | New modules under ~400 lines; UI text in English through `_()` with Romanian catalogs; docs updated with each feature. |
| Traceability | Each analysis saves its inputs (verified data, sources, research, options, model, language) so it can be re-checked. |

## 6. Constraints

- Free sources only: yfinance (unofficial, can break), SEC EDGAR, Google News and Yahoo RSS, the Arctic Shift Reddit
  archive, ApeWisdom, key-less search (`ddgs`).
- No free historical consensus for revenue, OCF or margins; yfinance estimates cover only 2 quarters and 2 fiscal years.
- Gemini free tier: ~20 requests/day, reset at midnight Pacific.
- 16 GB GPU: the 27B model doesn't fit fully and writes ~3–5 tokens/s; a 32,768-token context is needed for thinking.
- The app starts LM Studio and loads the model through the `lms` command; the model unloads after 60 idle minutes. Tests
  never touch LM Studio.
- Reddit: unauthenticated `.json` endpoints return 403; since November 2025 new OAuth apps need Reddit's approval (from secondary sources).
- Python from the Microsoft Store (long paths disabled). One developer, no CI.

## 7. Out of scope

Trading or broker connections; personalised advice; multiple users, accounts or internet exposure; non-US exchanges;
real-time prices or paid data; PostgreSQL (proposed to drop; SQLAlchemy + Alembic keep the door open).

## 8. Current design (short)

- One Python process: FastAPI + Jinja2 (sync routes in the AnyIO threadpool) and APScheduler (BackgroundScheduler, 1 worker).
- SQLite in WAL mode with SQLAlchemy and Alembic (migrations 0001–0011). Each analysis is an immutable JSON snapshot
  (`payload_version: 2` since 2026-11-22; the model uses English keys, the app maps them to internal Romanian keys).
- Two subsystems sharing only infrastructure: (A) batch Reddit signal pipeline (ingest → extract/validate → sentiment →
  aggregates → fundamentals → scoring → snapshots → backtest); (B) on-demand company analysis (market and SEC data → indicators,
  sector profile, 8-K → verified data → Gemini research ∥ local web research then report → normalise → save).
- Known problems: two key vocabularies in the payload; no autostart; `builder.py` at 436 lines (the other modules were
  split under 400 on 2026-11-22); Reddit vote counts unknown (Arctic Shift captures them too early). Work is committed
  in themed commits (the last on 2026-11-27).
- Built (2026-11-22) for the analysis job: an `analysis_runs` table plus a single-thread in-process queue, a `run_stages` table with each
  stage's output, polling every 2–5 s, cancel through a separate endpoint, streaming for every LM Studio call (needed for
  cancel), three timeout levels (read, per stage, global), statuses including `done_partial` and `interrupted`, clean shutdown.
  No Redis or Celery.

## 9. What research on similar tools found

- **Social signals.** Public trackers (ApeWisdom, Quiver, TrendSpider) publish attention metrics and VADER sentiment, with no
  evidence their ranking predicts returns. Studies (Robinhood herding, Stocktwits, WallStreetBets) find attention spikes are
  followed by **negative** abnormal returns over 1–20 trading days; WSB due-diligence posts lost predictive power after GameStop.
  Sentiment accuracy on WSB text tops out around 69%, even with fine-tuned FinBERT.
- **Evaluation.** The unit of observation is the date, not the stock. A real IC of 0.05 needs roughly 16–36 independent periods
  (a rough estimate, not a published rule), so live capture alone takes a long time; a historical backtest on archived Reddit
  data can answer much sooner, but only for the Reddit components.
- **AI reports.** Published generators (FinRobot, FinRpt) collect data deterministically and let the model write, like Invest2,
  but none verifies every number. 2026 work converges on "the model plans and writes, code calculates and checks".
  No surveyed tool diffs a report against the previous one.
- **Long jobs.** Chat apps (LibreChat, Open WebUI) keep generation on the server, independent of the browser connection.
  Broker-based queues need Redis/Postgres and a separate worker; DBOS Transact is the only in-process, SQLite-backed option.

## 10. Open decisions (not decided yet)

| # | Question | Options |
|---|---|---|
| D1 | How long may a local report with web research take? | a) 2 h limit with medium thinking; b) low thinking during web research; c) separate budgets: research ≤ 20 min, report ≤ 90 min. **Decided: c), built (budgets in `.env`).** |
| D2 | Which Reddit source? | a) apply for OAuth approval; b) RSS only; c) ApeWisdom for attention + RSS for text + Arctic Shift for history. **Decided: c), with Arctic Shift also as the live text source, since RSS is blocked.** |
| D3 | What role for the Reddit ranking while unproven? | a) main score; b) "attention radar", decisions come from the analysis; c) collect 2–3 months, then decide; d) backtest now on archived history, confirm on live data. **Decided: b) + d); the backtest found no signal, so Reddit weights are 0.** |
| D4 | Should the app run continuously? | a) autostart at logon; b) start it manually. **Still open** (the script exists). |
| D5 | Drop PostgreSQL from the requirements? | yes / no **(recommended: yes)** |

---

## Your task

*(Replace this section if you want something else.)*

1. Before proposing anything, ask me up to 5 clarifying questions where the answer would change your advice.
2. Then review these requirements: point out gaps, contradictions, requirements that are unrealistic under the constraints, and
   anything you would cut.
3. Give your view on the open decisions D1–D5 and on the **[proposed]** items: keep, change or drop, with reasons.
4. Suggest an order of work. Be concrete; don't write code unless I ask.
