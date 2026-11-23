# Stock-ranking signals from Reddit and social-media mentions and sentiment: methods, evidence, evaluation (as of Nov 2026)

Scope note: Researched 2026-11-22. Where a source predates the 2023 Reddit API changes or the 2021 GameStop (GME) episode, it is flagged. Many "current Reddit API" facts are available only from third-party blogs, because Reddit's help-center pages returned HTTP 403 to automated fetches. These are flagged.

---

## 1. What do existing tools do, and what metrics do they publish?

### Takeaway
Public WSB and Reddit trackers mostly publish **attention** metrics: mention counts, upvotes, rank, and rank or mention change versus 24h ago. Sentiment, where offered, is a crude ratio or a VADER-style score. None of the tools I found publishes evidence that its ranking predicts returns. invest2's design (mentions over 24h and 7d windows, trend, lexicon sentiment) is essentially the same as these tools.

### Cited Findings
- **ApeWisdom** (free; aggregates mentions across finance subreddits): its API returns per-ticker `rank`, `mentions`, `upvotes`, `rank_24h_ago`, `mentions_24h_ago`, and gainers/losers derived from `rank_change` and `mention_change`. Confirmed only through a third-party wrapper's documentation, not ApeWisdom's own docs — [oanor ApeWisdom API wrapper](https://oanor.com/api/apewisdom-api)
- An open-source MCP tool ranks "top trending tickers" by pulling the ApeWisdom API (upvotes plus mentions, default filter `wallstreetbets`), then validates the symbols against NASDAQ-listed symbols — [glama wsb-analyst-mcp](https://glama.ai/mcp/servers/ferdousbhai/wsb-analyst-mcp/tools/get_top_trending_tickers)
- **Quiver Quantitative WSB dataset**: built by scraping the r/WallStreetBets *daily discussion threads* and parsing comments for ticker mentions. It covers about 6,000 equities, daily frequency, from August 2018, and is distributed through QuantConnect — [QuantConnect: Quiver WallStreetBets](https://www.quantconnect.com/data/quiver-quantitative-wallstreetbets). Quiver says it tracks "which companies retail investors are mentioning the most, and the sentiment of the discussion around each ticker" — [Quiver WSB page](https://www.quiverquant.com/wallstreetbets/)
- Quiver also publishes **call versus put mention counts**, for example 1,872 call mentions against 700 put mentions for NVDA over a 30-day window — [Benzinga (Quiver-sourced)](https://www.benzinga.com/content/44627260/the-3-most-talked-about-investments-on-wallstreetbets-right-now)
- **TrendSpider** (redistributes Quiver WSB data) scores sentiment with **VADER** and uses the **median daily sentiment** over a time window to sort tickers into watch lists — [TrendSpider help: WSB mentions](https://help.trendspider.com/kb/other-data-types/wall-street-bets-mentions-data)
- A commercial Apify actor defines `engagement_ratio = upvotes per mention` and adds its own bullish/bearish labels — [Apify Stock Sentiment Intelligence](https://apify.com/benthepythondev/stock-sentiment-intelligence)
- One WSB analytics newsletter defines sentiment as a **ratio P/(P+S)** of bullish to (bullish + bearish) comments — [WSB Daily Substack](https://wsbdaily.substack.com/p/analyzing-wsb-sentiment)

### Inferences
- The tools converge on four ingredients: raw mention count, engagement-weighted mentions (upvotes), **change versus a trailing baseline** (24h ago, rank change), and a sentiment ratio or median. invest2 already has the first, third, and fourth. Adding upvote or score weighting and an explicit **abnormal-mentions** measure (today versus trailing 7–30d mean) would match common practice.
- Quiver's choice to parse daily discussion threads (comments), not just posts, is relevant: invest2's RSS feed mostly sees posts, which are a small and biased slice of the conversation.

### Gaps
- I found no official methodology pages for **SwaggyStocks, Stocktwits Trending, AltIndex, or Tradestie**. Their exact formulas, and whether they publish any predictive validation, remain unknown.
- ApeWisdom's terms of use and rate limits for its free API were not verified.

---

## 2. How do builders get Reddit data after 2023? Current Reddit API terms; alternatives

### Takeaway
The free Reddit Data API (OAuth, about 100 queries per minute per client ID) still exists for **already-approved** apps. Since **Nov 2025**, self-service app creation has been replaced by a **pre-approval process** under Reddit's "Responsible Builder Policy". Vendor blogs further claim that intake of new requests closed on **2026-10-31**, with remaining public access ending in early 2027, but I could not verify this against an official page. For history, the practical substitute for Pushshift is **Arctic Shift**: monthly dumps via Academic Torrents plus an API.

### Cited Findings
- Free-tier limit: **100 queries per minute per OAuth client ID, averaged over a 10-minute window**. Every request needs a registered OAuth token, and Reddit may throttle or block clients it cannot identify. This is reported as coming from Reddit's Data API Wiki, but I read it through a vendor page because the wiki returned 403 — [redditapipricing.com (vendor; cites support.reddithelp.com Data API Wiki)](https://redditapipricing.com/); same figure in [prowlo.com](https://prowlo.com/blog/reddit-data-api). Official URL (blocked to automated fetch): [Reddit Data API Wiki](https://support.reddithelp.com/hc/en-us/articles/16160319875092-Reddit-Data-API-Wiki)
- The **Responsible Builder Policy** was announced on r/redditdev on **11 Nov 2025**. Self-service access to the public data API was closed, and developers, moderators, and researchers now need approval, with a stated target of about a 7-day turnaround. Existing compliant access was not affected. Developers are steered to the Developer Platform ("Devvit"). Commenters reported rejections (one dated 19 Nov 2025) and long waits — [r/redditdev announcement (mirror)](https://r.datuan.dev/r/redditdev/s/gquSJqMgrM); [policy text (mirror)](https://kapook.pages.dev/bl-https://support.reddithelp.com/hc/articles/42728983564564)
- The policy bans selling, licensing, or commercializing Reddit data without express written approval. Commercial use needs a contract, and no rate card is published. The only public price was **$0.24 per 1,000 calls (2023 – outdated)** — [policy mirror](https://kapook.pages.dev/bl-https://support.reddithelp.com/hc/articles/42728983564564); [imisofts blog](https://imisofts.com/blog/reddit-api-pricing/); [reddireach blog](https://www.reddireach.com/blog/reddit-api-pricing)
- **Unverified, vendor-reported:** a Reddit staff post on r/redditdev ("Moving Data API Apps to the Developer Platform", about 2026-09-30) reportedly says new public Data API access requests stopped on **2026-10-31**, unregistered apps start losing access from **2027-01-12**, and remaining public access ends around **March 2027** — [redditapipricing.com (vendor, PrimaryAPI)](https://redditapipricing.com/); [imisofts blog](https://imisofts.com/blog/reddit-api-pricing/)
- **Unverified:** a Medium post claims unauthenticated `.json` endpoints began returning 403 on 30 May 2026. This matches invest2's observed 403s — [Medium](https://medium.com/@alex_79882/reddits-api-is-officially-dead-in-2026-here-s-what-i-use-instead-f88ee5b809c8)
- **Pushshift**: the original dumps held 651M submissions and 5.6B comments (2005–2019) — [Baumgartner et al., The Pushshift Reddit Dataset](https://arxiv.org/abs/2001.08435). Public access ended in May 2023 — [redditapis.com (vendor)](https://www.redditapis.com/blogs/best-pushshift-alternatives-2026)
- **Arctic Shift** makes Reddit data available "through large dumps, an API or web interface". Monthly dumps go out via Academic Torrents. The API has no uptime guarantees, and the docs recommend working with the compressed files directly — [GitHub ArthurHeitmann/arctic_shift](https://www.github.com/ArthurHeitmann/arctic_shift). A Hugging Face card lists comments and submissions in Parquet — [HF "Arctic Shift Reddit Archive"](https://huggingface.co/datasets/Dk587/arctic/blob/main/README.md). A vendor claims dumps lag about 4–6 weeks (unverified) — [redditapis.com](https://www.redditapis.com/blogs/best-pushshift-alternatives-2026)
- Academic WSB studies built their datasets on Pushshift. For example, one covers Apr 2012–Jun 2022 with 202,681 submissions and 6.32M comments — [Wisdom of the Crowds or Ignorance of the Masses? A data-driven guide to WSB](https://ar5iv.labs.arxiv.org/html/2308.09485)

### Inferences
- For a single-user local app in Nov 2026, "just configure OAuth" may no longer be possible for a new app. Check Reddit's official help page in a browser first. If new script-app approval is closed or slow, the robust options are:
  - (a) **ApeWisdom's free aggregated mention API** for current attention data, since it already computes counts and 24h deltas across many subreddits.
  - (b) **Arctic Shift** dumps or API for historical backfill, which makes a multi-year backtest possible instead of 2 capture dates.
  - (c) Keep RSS only as a supplementary text source for sentiment.
- The RSS 429s are consistent with Reddit throttling clients it cannot identify. Lower-frequency polling with backoff is the only lever without OAuth.

### Gaps
- I could not retrieve Reddit's official Data API Wiki or Responsible Builder Policy pages (HTTP 403). The 2026-10-31 and 2027 dates come only from a vendor citing an r/redditdev post.
- I did not verify the current status of the Stocktwits public API (new key registration) or of X/Twitter API pricing for 2026.

---

## 3. Ticker extraction: ambiguity, cashtags, blacklists

### Takeaway
Standard practice: match upper-case tokens against an exchange symbol list. Require a **$cashtag** for symbols that are also common words. Keep a **blacklist** of slang and acronyms (DD, YOLO, SI, and so on). Exclude index or ETF baselines such as SPY. Academic work often keeps only posts that mention **exactly one** ticker, so sentiment can be attributed cleanly.

### Cited Findings
- Academic WSB pipeline:
  - Symbols come from a Yahoo Finance/Compustat list, matched in upper case.
  - Symbols that are also common words or acronyms (example: WISH) count only with a `$` prefix.
  - "SI" is excluded because it almost always means "short interest".
  - SPY is ignored so it can serve as the baseline.
  - Only NYSE and NASDAQ listings are kept, and posts must mention **exactly one stock**.
  - [WSB data-driven guide](https://ar5iv.labs.arxiv.org/html/2308.09485)
- Open-source scrapers keep blacklists because words like "A", "FOR", and "HOW" are real symbols, and they discard tokens longer than 5 characters — [WallStreetTexts README](https://github.com/trentstauff/WallStreetTexts/blob/main/README.md). Another project needed a second database of common English words and acronyms after "it", "for", and "so" showed up as tickers — [SubredditStockScraper](https://github.com/BenTheNetizen/SubredditStockScraper)
- **reticker** (PyPI) is a packaged regex extractor with a configurable blacklist of common false positives and ticker remapping — [reticker](https://pypi.org/project/reticker/3.1.1)
- Authors concede residual errors. Words like "ARE" still slip through, and posts sometimes get the wrong ticker assigned — [GitHub search results summary: WallStreetTexts / SubredditStockScraper](https://github.com/trentstauff/WallStreetTexts/blob/main/README.md)

### Inferences
- invest2's regex plus yfinance validation confirms that a symbol *exists*, but not that the token *refers* to it. Validation alone does not fix the "IT/ALL/DD/YOLO/CEO/USA/EV/AI" problem. Add a cashtag-required list for ambiguous symbols, a slang blacklist, and per-ticker false-positive audits. Mention spikes in ambiguous tickers will otherwise create spurious "trend" signals.
- Restricting sentiment attribution to single-ticker posts or sentences reduces noise.

### Gaps
- I found no published accuracy benchmark (precision or recall) for ticker extraction on WSB text, and no source on company-name matching (for example "Nvidia" to NVDA) in these tools.

---

## 4. Sentiment methods and their accuracy on WSB-style text

### Takeaway
Even a FinBERT **fine-tuned on hand-labeled WSB posts** reaches only about 69% three-class accuracy. Zero-shot LLMs on financial tweets land in a similar range (about 68–69%). Lexicon methods (VADER, Loughran-McDonald) are known to miss WSB sarcasm and meme language. Sentiment labels will be noisy whatever the model.

### Cited Findings
- WSB study: 4,000 posts hand-coded bullish, bearish, or neutral. A FinBERT fine-tuned on them reached **69.2% test accuracy versus a 40.7% majority baseline**. Net sentiment was defined as P(bullish) − P(bearish), normalized by the trailing 7-day post count and then differenced — [WSB data-driven guide](https://ar5iv.labs.arxiv.org/html/2308.09485)
- A 2026 arXiv paper compares VADER with an LLM-based sentiment framework for tail-risk detection in meme stocks. It flags sarcasm and meme language in communities like r/WallStreetBets as a known weakness of lexicon methods — [arXiv 2607.24072](https://arxiv.org/pdf/2607.24072)
- On financial tweets, zero-shot ChatGPT accuracy was about **68.5%** and GPT-4 about **69.1%**. Removing emoji lowered both (to about 64.4% and 67.3%), so emoji carry signal. This is as reported in a search excerpt of this paper, and I did not verify it in the full text — [Li et al., "Are ChatGPT and GPT-4 General-Purpose Solvers for Financial Text Analytics?"](https://arxiv.org/pdf/2305.05862)
- Practitioner tools still use **VADER**, for example TrendSpider's use of the median daily VADER score on Quiver WSB data — [TrendSpider](https://help.trendspider.com/kb/other-data-types/wall-street-bets-mentions-data)
- Seeking Alpha research (pre-meme era, 2005–2012) used a simple **fraction of negative words** (Loughran-McDonald style). It found that a 1 percentage-point higher negative-word share predicts 0.38% lower abnormal returns for articles and 0.19% for comments. This comes from secondary summaries — [CFA Institute digest](https://rpc.cfainstitute.org/research/cfa-digest/2014/10/wisdom-of-crowds-the-value-of-stock-opinions-transmitted-through-social-media-digest-summary); [Alpha Architect](https://alphaarchitect.com/2018/01/academic-research-insight-surprise-seeking-alpha-opinions-have-investment-value/)

### Inferences
- Given Gemini's free tier of about 20 requests per day, the cost and benefit of an LLM is poor for bulk labeling. Sentiment accuracy tops out near 70% even with fine-tuning, and (section 5) sentiment's return predictability is weak anyway.
- A sensible split: a lexicon with a WSB slang add-on (calls/puts, "to the moon", rocket emoji, "bagholder", and so on) for everything, with the LLM reserved for a handful of top-ranked tickers or for building a small labeled validation set.
- Call versus put mention ratios (Quiver) are a cheap, less ambiguous "direction" proxy than generic sentiment.

### Gaps
- I found no head-to-head WSB benchmark of VADER versus FinBERT versus a zero-shot LLM with sarcasm or emoji breakdowns. A 2024 labeled WSB sentiment dataset reportedly exists, but I did not locate its URL.

---

## 5. Academic evidence on predictive power (sign, horizon, magnitude, decay)

### Takeaway
The evidence is consistent on one point. **Attention spikes (mention or volume or herding surges) predict *negative* short-horizon abnormal returns**: next day to about 20 trading days, strongest in small and meme stocks. They also tend to **follow** price run-ups rather than lead them. **Sentiment or expert content** had modest positive predictive value in older or curated settings: Seeking Alpha 2005–12, WSB due-diligence (DD) posts before GME. That value **disappeared after GME** on WSB and decays within days on Stocktwits. Mention *growth* is therefore better treated as a **contrarian** or overpricing flag at 1–4 week horizons, not a buy signal.

### Cited Findings
**Attention / herding: negative**
- Barber, Huang, Odean & Schwarz (J. Finance 2022, 77(6):3141–3190; Robinhood data May 2018–Aug 2020): intense buying by Robinhood users forecasts negative returns. Average **20-day abnormal return about −4.7%** for the top stocks bought each day. Outages show Robinhood users trade more on attention than other retail traders — [EconPapers record](https://econpapers.repec.org/RePEc:bla:jfinan:v:77:y:2022:i:6:p:3141-3190); [working-paper PDF](https://iimb.ac.in/sites/default/files/inline-files/attention-induced-trading.pdf). A university summary says stocks with the largest daily rise in holders underperform by **about 5% over the next month**, about twice as large in Mar–Aug 2020 — [UC Davis GSM](https://gsm.ucdavis.edu/news/what-effect-brokerage-robinhood-having-stock-market)
- Cookson, Lu, Mullins & Niessner, "The Social Signal" (Stocktwits): **sentiment predicts positive next-day returns, attention predicts negative next-day returns**. Sentiment-driven trade predicts positive returns that quickly revert, while attention-driven trade predicts large negative returns. I could not read the PDF, so these come from the abstract-level search excerpt — [The Social Signal (PDF)](https://runi.ac.il/media/bolmq0ci/the-social-signal.pdf)
- Cookson, Engelberg & Mullins, "Echo Chambers" (Stocktwits): bullish (bearish) declarations are associated with about **1.9% lower (higher) abnormal returns over the next 5 days**, per a search excerpt that I did not verify in the full text — [Echo Chambers (PDF)](https://rady.ucsd.edu/faculty/directory/engelberg/pub/portfolios/ECHO_CHAMBERS.pdf)
- A 2026 AEA conference paper builds daily market-level sentiment and attention indexes from millions of posts. It finds that negative returns after high sentiment reflect a **reversal of a run-up over the prior 5 days** — [AEA 2026 program](https://www.aeaweb.org/conference/2026/program/paper/9K6d53DN)
- Da, Engelberg & Gao, "In Search of Attention" (J. Finance 2011; Russell 3000, 2004–2008, **pre-social-media era**): an increase in Google search volume (SVI) predicts **higher prices over the next 2 weeks and an eventual reversal within the year**. SVI captures the attention of less sophisticated retail investors. Note that the short-run sign is positive here, unlike the post-2018 retail-app evidence — [Da, Engelberg & Gao (PDF)](https://rady.ucsd.edu/faculty/directory/engelberg/pub/portfolios/GOOGLE.pdf)

**WSB-specific**
- Bradley, Hanousek, Jame & Xiao, "Place Your Bets?" (RFS 2024, 37(5):1409–1459):
  - Before the GME squeeze, WSB DD recommendations "are significant predictors of returns and cash-flow news".
  - "This predictability is eliminated post-GME".
  - After GME, reports emphasizing price pressure or attention-grabbing stocks "dramatically" increase, and the decline in informativeness is concentrated in them.
  - [RePEc abstract](https://ideas.repec.org/a/oup/rfinst/v37y2024i5p1409-1459..html)
  - Press coverage of the working paper (2018–2020 sample, about 2,000 posts with a clear buy or sell call) cited **about 1.1% returns within two days for buy recommendations**, with some estimates not reliably different from zero — [Money.com](https://money.com/reddit-wallstreetbets-investing-skill/?xid=mcclatchy); [Epoch Times](https://www.theepochtimes.com/business/wallstreetbets-investor-forum-gave-good-buy-advice-on-average-researchers-say-3828663)
- WSB data-driven guide (Pushshift, 2012–Jun 2022) — [ar5iv 2308.09485](https://ar5iv.labs.arxiv.org/html/2308.09485):
  - Average next-day log return after **all** WSB submissions is **−1.77%** (n=199,104), and about −2.9% in 2021. Flaired DD posts average **+0.74%** (p=0.02), and hand-labeled DD posts +0.54% (p=0.08).
  - Granger tests on the top 22 tickers at lags of 1, 2, 5, and 10 days: sentiment does **not** forecast returns for most stocks. Exceptions are mostly meme stocks (GME, AMC, BB, NOK) and SNAP. The authors note that about 4–5 of 88 tests would pass by chance.
  - **Changes in monthly normalized sentiment negatively predict next-month returns.** Short-run effects are negative but turn positive beyond about 6 weeks, with high uncertainty.
  - Seven-day cumulative abnormal return (CAR) **rises before posts and drops sharply after**. The authors call WSB "reactive to, rather than predictive of," returns, strongest for meme stocks and nearly flat for AAPL and MSFT.
  - Shorting after posts is not a clean strategy, because sentiment keeps rising while CAR is high (SNDL tripled after its spike).
  - Conclusion: WSB metrics are "at best weak signals".

**Curated opinion / sentiment: positive (older)**
- Chen, De, Hu & Hwang, "Wisdom of Crowds" (RFS 2014; Seeking Alpha 2005–2012, about 100k articles and comments): negative-word share in articles and comments predicts lower future returns and negative earnings surprises. Summaries say the predictability is concentrated in the following **~3 months** — [CFA Institute digest](https://rpc.cfainstitute.org/research/cfa-digest/2014/10/wisdom-of-crowds-the-value-of-stock-opinions-transmitted-through-social-media-digest-summary); [Alpha Architect](https://alphaarchitect.com/2018/01/academic-research-insight-surprise-seeking-alpha-opinions-have-investment-value/)

### Inferences
- **Sign by horizon (synthesis):**

  | Horizon | Evidence |
  |---|---|
  | Next day | Sentiment slightly positive; attention negative (Stocktwits) |
  | 1–20 trading days | Attention or herding negative, about −2% to −5% for extreme names (Robinhood, WSB) |
  | ~1 month | Sentiment changes negative (WSB guide) |
  | 6+ weeks to 1 year | Weak or uncertain partial reversal of the reversal (WSB guide), or a reversal of the initial pop (Google SVI) |

- invest2's results (trend −0.17, sentiment −0.14 at 30 days) are **directionally consistent** with this literature: attention and hype are followed by underperformance. With 2 capture dates they are statistically uninformative (section 6).
- Because attention follows returns ("reactive"), a mention-trend factor partly **proxies for short-term past return** (a run-up). Its 30-day IC may just be short-term reversal. Test it controlling for prior 5–20 day returns and size.
- The post-GME loss of DD informativeness implies that sentiment from 2021+ WSB text should not be expected to carry positive alpha. Do not up-weight it on the basis of older studies.

### Gaps
- I found no study of ApeWisdom-style **cross-subreddit mention rank** as a cross-sectional factor with reported ICs.
- I found no post-2023 out-of-sample replication of WSB attention effects. Most samples end in 2020–2022.
- I could not read exact t-stats, decay curves, or long-short spreads from the full texts of Barber et al., Cookson et al., or Da et al. (PDFs not parseable).

---

## 6. Evaluation methodology: IC, sample size, overlap, biases, costs

### Takeaway
Practitioners judge a factor by the **time series of per-date cross-sectional ICs**: their mean, standard deviation, t-stat, and hit rate. They also check monotonic quantile spreads, decay across horizons, and survival after costs. Pooled correlations do not count. Typical "good" equity-factor ICs are small, about 0.02–0.10. Detecting them needs **dozens of independent periods**, not hundreds of pooled observations from two dates.

### Cited Findings
- There is "no cut-off" that makes a factor objectively useful. Compare it with alternatives — [Quantopian Factor Analysis lecture](https://nbviewer.jupyter.org/github/quantopian/research_public/blob/factor-aggregation-draft/notebooks/lectures/Factor_Analysis/notebook.ipynb)
- Rules of thumb: most effective equity factors have a mean IC of about 0.05–0.15 (vendor-blog claim) — [IBKR Campus / PyQuant](https://www.interactivebrokers.com/campus/?p=260461). An IC below 0.05 is "low but significant" and can still produce positive residual returns — [Machine Learning for Algorithmic Trading (excerpt)](https://m.appbook.qq.com/read/1036697987/31). Real IC distributions are narrow and centered near zero — [arXiv 2010.08601 (Wells Fargo)](https://arxiv.org/pdf/2010.08601v1.pdf)
- Fundamental law (Grinold & Kahn): **IR ≈ IC × √breadth**, where breadth is the number of *independent* bets per year — [CFI](https://corporatefinanceinstitute.com/resources/capital-markets/fundamental-law-of-active-management/). Caveats: the ex-ante IC is uncertain and "independent decisions" is a conceptual definition — [CFA Institute reading](https://www.cfainstitute.org/insights/professional-learning/refresher-readings/2026/analysis-active-portfolio-management). IC and breadth are not independent in practice — [arXiv 2010.08601](https://arxiv.org/pdf/2010.08601v1.pdf)
- Practitioners note that a decent IC can still come with non-monotonic quantile returns, so both checks are needed — [Quantopian forum archive](https://quantopian-archive.netlify.app/forum/threads/good-ic-but-poor-quantiles-when-to-move-from-research-to-backtest)
- Multiple-testing awareness: the WSB guide notes that about 4–5 of its 88 Granger tests would be significant by chance. Across 3,744 specifications, sentiment was significant in only about 19%, with negative coefficients outnumbering positive ones about 3:1 — [WSB data-driven guide](https://ar5iv.labs.arxiv.org/html/2308.09485)

### Inferences
These are standard statistics or my own calculations. The assumptions are stated, and I found no single source covering all of them.
- **Unit of observation is the date, not the stock.** All stocks on one capture date share the same market shock, so 429 outcomes from 2 dates are about 2 cross-sections.
  - Naively pooled, n=429 gives a Spearman SE of about 1/√428 ≈ 0.048, which would make −0.17 look like t≈−3.5. That is spurious precision.
  - Per date (about 215 stocks), the sampling SE of one IC is about 0.068. With N=2 dates the across-date IC standard deviation cannot be estimated.
- **Dates needed:** t ≈ mean(IC)/sd(IC) × √N.
  - Assuming per-period IC sd of 0.10–0.15 (my assumption; typical for monthly cross-sectional ICs), a true IC of 0.05 needs N ≈ (2·sd/IC)² ≈ **16–36 independent periods** for t≈2.
  - A true IC of 0.03 needs about **44–100**.
  - At a 30-day horizon with non-overlapping periods that means about 1.5–8 years. At a 5-day horizon it is about 4–20 months, which is another reason to test shorter horizons where the literature finds the effect.
- **Overlapping windows:** with daily captures and 30-day forward returns, consecutive observations share about 29/30 of the window. Either sample every about 21 trading days, or use Newey-West / Hansen-Hodrick standard errors with lag ≥ h−1. Never treat overlapping daily ICs as independent.
- **Look-ahead and survivorship:**
  - yfinance `.info` fundamentals are a *current* snapshot, so backtests of the fundamental component on past dates are look-ahead-biased unless the values were stored at capture time.
  - Delisted or renamed tickers drop out of yfinance (survivorship), which biases toward survivors. This matters for meme and small-cap names.
  - The universe is "stocks that got mentioned", which is a selection effect. Report ICs within the mentioned universe and compare with a random or size-matched control.
- **Confounders:** report partial or residual ICs controlling for prior 5–20 day return, size, and volatility. The WSB evidence shows mentions follow run-ups.
- **Costs:** the names where attention effects are strongest (small caps, meme stocks) have the widest spreads and costliest borrow. A short-the-hype strategy also faces squeeze risk, and the WSB guide explicitly says shorting after posts is not a clean strategy.
- **Decision rule practitioners use:**
  - Mean IC of consistent sign across sub-periods, with t > 2 (stricter with many trials).
  - Monotonic quantile spread.
  - A sensible decay curve.
  - Robustness to controls.
  - Positive after realistic costs.
  - Out-of-sample confirmation after weights are frozen.

### Gaps
- I found no authoritative source giving typical *time-series standard deviations* of monthly ICs, or a canonical minimum number of periods. The 16–100 range above is a calculation under stated assumptions.
- I did not retrieve the Alphalens documentation text itself (for its exact IC t-stat and decay outputs).

---

## 7. Implications for invest2

### Takeaway
The evidence says: treat mention spikes as a **contrarian / overpricing flag at 1–20 trading-day horizons**, expect little from sentiment, evaluate on **per-date ICs over dozens of non-overlapping dates**, and fix data continuity through **historical dumps plus an aggregated mention API** rather than RSS scraping. Until then the current weights (and the 0.03 / 0.07 / −0.14 / −0.17 ICs) carry essentially no evidential weight.

### Cited Findings (evidence behind each suggestion)
- **Flip or neutralize the sign of mention trend; do not reward it.** Attention or herding predicts about −4.7% 20-day abnormal returns for top Robinhood buys — [Barber et al.](https://econpapers.repec.org/RePEc:bla:jfinan:v:77:y:2022:i:6:p:3141-3190). Attention predicts negative next-day returns on Stocktwits — [Cookson et al.](https://runi.ac.il/media/bolmq0ci/the-social-signal.pdf). WSB CAR peaks around posts, then drops — [WSB guide](https://ar5iv.labs.arxiv.org/html/2308.09485).
- **Test horizons of 1, 5, 10, 20 and 30 trading days and plot IC decay.** The documented effects sit at next-day to about 1 month — [Cookson et al.](https://runi.ac.il/media/bolmq0ci/the-social-signal.pdf); [Barber et al.](https://iimb.ac.in/sites/default/files/inline-files/attention-induced-trading.pdf); [WSB guide](https://ar5iv.labs.arxiv.org/html/2308.09485).
- **Down-weight sentiment (or set it to 0) until it shows a consistent IC.** WSB DD informativeness was eliminated after GME — [Bradley et al.](https://ideas.repec.org/a/oup/rfinst/v37y2024i5p1409-1459..html). WSB sentiment fails Granger tests for most tickers, and monthly sentiment changes predict *negative* next-month returns — [WSB guide](https://ar5iv.labs.arxiv.org/html/2308.09485).
- **Harden ticker extraction:** a cashtag-required list for ambiguous symbols, a slang blacklist (DD, YOLO, SI, CEO, IT, ALL, and so on), excluding SPY and other ETFs from the ranking, and single-ticker attribution for sentiment — [WSB guide](https://ar5iv.labs.arxiv.org/html/2308.09485); [reticker](https://pypi.org/project/reticker/3.1.1); [WallStreetTexts](https://github.com/trentstauff/WallStreetTexts/blob/main/README.md).
- **Data-source fix:**
  - Use **ApeWisdom's API** (mentions, upvotes, `mentions_24h_ago`, `rank_24h_ago`) for current cross-subreddit attention — [oanor wrapper docs](https://oanor.com/api/apewisdom-api).
  - Use **Arctic Shift** dumps or API to backfill 2018–2026 history, enabling a backtest over 100+ monthly dates without waiting for live capture — [arctic_shift](https://www.github.com/ArthurHeitmann/arctic_shift).
  - Treat Reddit OAuth as possibly unavailable for new apps: approval has been required since Nov 2025, and intake closure is reported for 2026-10-31 but unverified — [r/redditdev mirror](https://r.datuan.dev/r/redditdev/s/gquSJqMgrM); [redditapipricing.com](https://redditapipricing.com/).
- **Add an engagement-weighted, baseline-relative attention measure:** upvote-weighted mentions, and abnormal mentions versus a trailing 7–30 day mean. This mirrors ApeWisdom and Quiver practice and the WSB guide's normalization by the trailing 7-day post count — [WSB guide](https://ar5iv.labs.arxiv.org/html/2308.09485); [oanor](https://oanor.com/api/apewisdom-api).
- **Reserve the LLM** for a small labeled validation set or the top few tickers. Even fine-tuned FinBERT reaches only 69.2% on WSB — [WSB guide](https://ar5iv.labs.arxiv.org/html/2308.09485). Zero-shot GPT-4 reaches about 69% on financial tweets — [Li et al.](https://arxiv.org/pdf/2305.05862).

### Inferences
- **Minimum sample before trusting weights:** at least about 30–50 non-overlapping cross-sections, for example weekly captures with 5-day returns, or monthly with 30-day returns. Report mean IC, IC t-stat, % of positive-IC dates, and quartile spreads per date, never pooled. Until then use equal-weighted z-scores, or fundamentals plus a contrarian-attention penalty, instead of optimized weights.
- **Run captures on a fixed schedule** (for example a scheduled task at the same time daily). Store point-in-time fundamentals and prices at capture, because gaps and current-snapshot fundamentals make the backtest biased.
- **Separate "attention" from "past return":** add prior 5- and 20-day return as a control or a competing factor. If the trend IC vanishes after the control, the mention signal is just short-term reversal, which is cheaper to compute from prices alone.
- **Consider a "hype risk" flag rather than a score component:** high abnormal mentions in small caps, after a run-up, lowers the score or blocks a buy. This matches the most robust finding (attention, then underperformance) while avoiding the cost and squeeze risk of shorting.

### Gaps
- No source gives an IC for an ApeWisdom-style or Reddit-mention cross-sectional factor after 2023, so invest2's own backtest, once adequately sampled, is the only way to know the current sign and size.
- Reddit's official 2026 access status for new personal script apps needs manual verification on support.reddithelp.com, which blocked automated fetches.
