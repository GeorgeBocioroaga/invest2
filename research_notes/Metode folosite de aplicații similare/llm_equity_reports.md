# How others build LLM-generated equity research reports, with a focus on number accuracy and hallucination control

Research date: 2026-11-22. Results from before 2026 are flagged with their year. All web searches were generic and contained no user-specific information.

**Source quality notes.**
- Several 2026 arXiv items were read only as abstracts, or through search-engine extracts of the PDF. Each is marked where it is used.
- Blog and vendor-comparison material on Perplexity and Fiscal.ai is low quality. It is used only for qualitative points.

---

## 1. Open-source projects and products: how are they structured?

### Takeaway
The open-source equity-report systems share one pipeline:
- Fixed data collection from structured APIs and filings.
- Pre-summarization of news and announcements.
- Several narrow LLM "analyst" agents, one per section.
- A final synthesis/rating agent.

Bull/bear debate (TradingAgents) is used by trading-decision frameworks, not by report generators. In the published report generators, the critic/corrector passes appear in dataset construction, not at inference time.

### Cited Findings

**FinRobot equity-research agent (AI4Finance, arXiv Nov 2024, older).**
- Three chained "CoT" layers:
  - **Data-CoT** collects and summarizes data.
  - **Concept-CoT** derives revenue drivers, margins and risks, and is described as computing ROIC/WACC and building a DCF.
  - **Thesis-CoT** writes the thesis and the report. — [FinRobot paper](https://arxiv.org/html/2411.08804v1)
- Inputs: 10-K/10-Q, earnings releases, call transcripts, sell-side reports, competitor filings, Google Trends, Amazon sentiment and internet search results. Storage is PostgreSQL/OceanBase plus file storage. — [FinRobot paper](https://arxiv.org/html/2411.08804v1)
- The paper lists explicit formulas: revenue growth, contribution margin, SG&A margin, EBITDA margin, CAGR, EV multiple, and naive projections such as "growth +1%, margin +0.5%". It does not say whether code or the LLM computes them. — [FinRobot paper](https://arxiv.org/html/2411.08804v1)
- Evaluation covers one company only (Waste Management):
  - Seven expert reviewers scored it 0–10. The extraction tool averaged their scores to about 9.6 for accuracy, 9.4 for logic and 8.4 for storytelling.
  - GPT-4 as judge gave 9 / 8 / 7.
  - There is no hallucination analysis.
  - Reviewers flagged repetitive wording and possible valuation inaccuracy from using a single valuation method. — [FinRobot paper](https://arxiv.org/html/2411.08804v1)

**FinRpt (arXiv Nov 2025): a dataset, evaluation system and multi-agent framework for equity research report (ERR) generation (Chinese A-shares, English translation provided).**
- The pipeline has 9 agents in 3 modules, run in order:
  1. Extraction: a news agent that ranks news and keeps the top 10, plus income, balance-sheet and cash-flow agents.
  2. Analysis: finance, news, "status" (management and development) and risk agents. The risk agent integrates the other analyses.
  3. Prediction: one agent that writes the investment assessment and a buy/sell rating from the analyses plus price and index history. — [FinRpt](https://arxiv.org/html/2511.07322v1)
- Data sources: Yahoo Finance (company info), AKShare (statements, prices, index), and crawled announcements and news. — [FinRpt](https://arxiv.org/html/2511.07322v1)
- Pre-processing:
  - GPT-4o-mini summarizes announcements and news and filters out irrelevant news.
  - Near-duplicate news is removed with BERTScore and MinHash.
  - Samples are dropped if they have fewer than 2 news items or missing financial indicators. — [FinRpt](https://arxiv.org/html/2511.07322v1)
- There is no reviewer/critic agent at inference. Rating correctors, an "expert-report corrector" and a polisher (all GPT-4o) are used only to build the training dataset. — [FinRpt](https://arxiv.org/html/2511.07322v1)
- Ablation (accuracy of the rating):
  - Full framework: 55%.
  - Without the finance-extraction agent: 47%.
  - Without the news-extraction agent: 49%.
  - With the three analysis agents collapsed into a single GPT-4o: 51%.
  - So structured extraction of financials matters most. — [FinRpt](https://arxiv.org/html/2511.07322v1)
- Cost: about 3–4 minutes per report, made up of 120–160 s of (cacheable) crawling, about 60 s for 9 API calls, and about 1 s for the PDF. — [FinRpt](https://arxiv.org/html/2511.07322v1)

**TradingAgents (Tauric Research / UCLA / MIT, arXiv Dec 2024, revised Jun 2025, older).**
- Mirrors a trading firm:
  - Fundamental, sentiment/news and technical analyst agents.
  - **Bull and Bear researcher agents debating over several rounds.**
  - A trader agent.
  - A risk-management team that checks exposure.
- Structured outputs are combined with natural-language debate. — [TradingAgents arXiv](https://arxiv.org/abs/2412.20138v6)
- Reported gains (cumulative return, Sharpe, max drawdown) are trading backtests, not measures of factual accuracy. — [TradingAgents arXiv](https://arxiv.org/abs/2412.20138v6)

**virattt/ai-hedge-fund.**
- The current README describes a terminal app (`aihf`) with paper-trading and backtesting modes, and an approval step before any (simulated) trade.
- Data comes from the Financial Datasets API, covering prices, fundamentals and earnings.
- Supported providers: Anthropic, OpenAI, DeepSeek, Google, xAI and Kimi.
- The README is explicitly educational and "does not actually make any trades". — [ai-hedge-fund GitHub](https://github.com/virattt/ai-hedge-fund)

**Commercial tools.**
- Fiscal.ai (formerly FinChat) is described as structured-database-first. Its API documents standardized and as-reported financials with links to the source filings. Comparisons rate its hallucination risk lower for dataset numbers and higher for open-ended chat. — [AI Learning Guides comparison](https://ailearningguides.com/perplexity-finance-vs-fiscal-ai-stock-research/); [ThesisCheck comparison](https://thesischeck.io/ai-stock-research-tools-compared) (low-quality blog sources)
- Perplexity Finance is positioned as cited, real-time web Q&A. A hands-on review found it good for on-demand questions but "not yet a full portfolio research tool". The consistent advice is that citations are not correctness, so the cited filing should be checked. — [Techpoint review](https://techpoint.africa/guide/perplexity-finance-review/); [ThesisCheck](https://thesischeck.io/ai-stock-research-tools-compared)
- Blog posts give precise accuracy numbers, such as "Perplexity 92% factual accuracy" or "37% citation error rate". They cite no verifiable study and should not be used. — [ThesisCheck](https://thesischeck.io/ai-stock-research-tools-compared) (aggregated by search)

### Inferences
- invest2's design already matches the dominant pattern:
  - Deterministic collection, then a verified data block, then LLM writing.
  - Its post-hoc number verifier goes further than the published open-source report generators. FinRpt has no numeric correctness metric, and FinRobot does no hallucination analysis.
- The FinRpt ablation suggests the biggest quality lever is structured financial extraction placed into the prompt, not more agents.

### Gaps
- ai-hedge-fund's internal agent list (persona agents, risk/portfolio manager) and its code/LLM split are not on the README. This was not verified this session.
- These were not researched in this session for lack of budget: OpenBB Copilot/agents, FinGPT, the financial-datasets MCP, and publicly described internal assistants at Morgan Stanley, BlackRock and Microsoft. No claims are made about them here.

---

## 2. Number accuracy: how do they keep numbers right?

### Takeaway
The strongest 2026 evidence favours "LLM as planner/writer, deterministic code as calculator and verifier":
- Arithmetic done by the model is the main error source.
- Deterministic tools cut arithmetic hallucinations several-fold, even with a small open model.
- Verification against XBRL with tolerance rules, or a solver, is the emerging pattern.

### Cited Findings
- **The scale of the problem.**
  - FinVerBench (2026) cites the FAITH work (2025): top models drop from very high accuracy on simple tabular lookups to near zero on multi-step calculations. — [FinVerBench](https://arxiv.org/pdf/2605.29586); [FAITH](https://arxiv.org/pdf/2508.05201)
  - Only the search extract was read, so the exact percentages were not verified.
- **CIFQA (arXiv Jun 2026).**
  - Agents handle interpretation, routing, parameter extraction and computation planning. Deterministic Python tools do all calculations and rule application. It "separates language understanding from numerical execution."
  - Accuracy is 95.54% on calculation-intensive queries and 90.87% overall.
  - A 17B open-weight backbone inside the framework beats much larger frontier models that were given the same formulas and rate cards.
  - Ablations show every deterministic component is critical.
  - Domain caveat: fixed-deposit queries, not equities. — [CIFQA abstract](https://arxiv.org/abs/2608.26114)
- **CIFQA arithmetic hallucination rates** (from the search extract of the PDF table, not the abstract):

  | System | Arithmetic hallucination rate |
  |---|---|
  | CIFQA (Llama-Scout-17B backbone) | 4.46% |
  | Claude Sonnet 4.6 | 16.34% |
  | GPT-5.3 | 54.95% |

  — [CIFQA PDF](https://arxiv.org/pdf/2608.26114) (search-extracted; treat as indicative)
- **VeriFin (arXiv Aug 2026), neurosymbolic verification.** The LLM proposes an answer *and a verification plan*. Filed **XBRL facts, source-backed formulas and an SMT solver (Z3)** then decide whether the claim holds. — [VeriFin](https://arxiv.org/pdf/2608.10213) (search extract)
- **Open-source claim checker (ts3363/financial-hallucination-detector).**
  - Cross-checks LLM financial claims against SEC and NSE filings with three match modes: **exact match, rounding tolerance and currency conversion**.
  - Auto-patches wrong numbers with citations.
  - Computes Piotroski F-Score and Altman Z-Score in code. — [GitHub](https://github.com/ts3363/financial-hallucination-detector)
- **Formatting and transcription errors are real.**
  - A UK XBRL hallucination benchmark recorded a "silent digit error": ground truth 42,998,000,000 was output as "43.998 billion", a roughly £1bn error caused purely by reformatting. — [fdjutant/llm-financial-hallucination-benchmark](https://github.com/fdjutant/llm-financial-hallucination-benchmark)
- **Hallucination detection from model internals** (probing internal states on FinQA and TAT-QA) is being researched. It is not applicable to a black-box LM Studio setup. — [Confidently Wrong](https://arxiv.org/pdf/2607.11414)
- **Domain fine-tuning does not fix numerical hallucination.** This is suggested by the title "When Financial Fine-tuning Fails: … Numerical Hallucination in Domain-Adapted Language Models"; only the title and snippet were seen. — [arXiv 2609.04806](https://arxiv.org/pdf/2609.04806)
- **Unsourced "general knowledge" numbers are a named failure mode.** In Vals AI's sample answer, a model admitted some thresholds came "from my general knowledge of the rules, not from the filings". — [Vals Finance Agent](https://www.vals.ai/benchmarks/fabv2-1)
- **Hedging between candidate values is graded as a fail** in Vals AI's Finance Agent benchmark. — [Vals Finance Agent](https://www.vals.ai/benchmarks/fabv2-1)
- **Report generators use weak numeric metrics.**
  - FinRpt's "NumberRate" measures how many numbers appear relative to a reference, not whether they are correct.
  - FinRpt's "Financial Numeric" score is an LLM-judge preference, not a verified check. — [FinRpt](https://arxiv.org/html/2511.07322v1)

### Inferences
- The red share in invest2 probably comes from a mix of four causes:
  1. Derived figures computed by the model, such as growth rates, margins and per-share or multiple values. The verifier cannot match them unless the same derivation is in the verified block.
  2. Unit and rounding mismatches (B vs M, % vs bp, fiscal vs calendar periods).
  3. Numbers from web research whose source text was not captured.
  4. Genuine hallucinations.

  Only cause 4 needs model-side fixes. Causes 1–3 are fixable in code: precompute, apply tolerance and derivation rules, and capture snippets.
- "Fact IDs in, digits out" is the logical endpoint of the CIFQA and VeriFin pattern. The model writes `{F17}` or `{revenue_yoy}` placeholders, and code renders the formatted number. This also removes formatting errors like the 42.998 → 43.998 slip.

### Gaps
- No public, quantified hallucination rate was found for a full equity-research *report* (as opposed to QA answers), from either open-source or commercial tools.
- No source was found describing field-level source enums in a report schema, the way invest2 does it.

---

## 3. Benchmarks and evidence: open-weight vs frontier; retrieval vs long context

### Takeaway
- On agentic financial research (Vals AI Finance Agent v2.1, Nov 2026), the best open-weight API models are within about 3–5 points of the frontier, at a fraction of the cost.
- Retrieval or coverage failure, not reasoning, is the largest error source on filing QA.
- Classic results (FinanceBench 2023) showing that long context beats naive RAG are dated but directionally consistent.

### Cited Findings
- **Vals AI Finance Agent v2.1 (leaderboard as of 19 Nov 2026).**
  - The harness gives the agent six tools: `edgar_search`, `web_search`, `parse_html_page`, `retrieve_information` (a query over the fetched HTML), `calculator` and `price_history`.
  - Limit: **2 hours per task**, with a timeout scored as 0.
  - Nine task categories: qualitative, quantitative, market analysis, comparables, precedents, adjustments, earnings analysis, disclosure analysis and financial modelling.
  - Questions use weighted checks with "dealbreakers" that zero the question. Grading is by a three-LLM jury. The test set has 449 private tasks. — [Vals Finance Agent v2.1](https://www.vals.ai/benchmarks/fabv2-1)
- **Vals v2.1 scores:**

  | Rank | Model | Accuracy | Cost per task | Time per task |
  |---|---|---|---|---|
  | 1 | Claude Fable 5.2 | 69.47% | $4.83 | 3.5 min |
  | 3 | Claude Opus 5.5 | 67.85% | $8.91 | 33 min |
  | 9 | Qwen 4 Max | 66.68% | $1.74 | 24 min |
  | 12 | DeepSeek V4.1 Flash | 65.43% | $0.37 | 16 min |
  | 15 | GLM 5.3 | 65.00% | — | — |
  | 32 | Kimi K3 | 60.01% | — | — |

  - Vals: "the accuracy premium at the frontier is modest relative to the price gap."
  - Top performers made relatively many tool calls.
  - Scores fall substantially under the stricter all-checks-pass metric.
  - Category ceilings are low: Financial Modeling tops out at 57.0% and Precedents at 49.3%. — [Vals Finance Agent v2.1](https://www.vals.ai/benchmarks/fabv2-1)
- **Even cloud frontier agents take a long time.** Per-task durations on Vals range from about 1.5 to 55 minutes, and many top models need 15–35 minutes for a *single* research question. — [Vals Finance Agent v2.1](https://www.vals.ai/benchmarks/fabv2-1)
- **First Finance Agent Benchmark paper (Aug 2025, older).** The best model at the time (o3) reached only about 46.8% accuracy, at about $3.79 per query. — [Finance Agent Benchmark arXiv 2508.00828](https://arxiv.org/pdf/2508.00828) (figure recalled from the abstract, not re-fetched this session)
- **"Can Open-Weight Models Compete on Financial Text Comprehension?" (Spörer, arXiv Aug 2026, FinLLM@IJCAI 2026).** Dataset: 2,967 question-context-answer triplets from 495 annual reports (updated Financial Touchstone); 20 models from 10 providers.
  - Claude Opus 4.6 is top at 88.4%.
  - Kimi K2.6 is 3rd.
  - Non-reasoning GLM 5 (4th) and Mistral 3 (5th) rank highly, so reasoning mode is "not a prerequisite".
  - **Information retrieval causes 48.9% of all failures.** — [arXiv 2608.08634 abstract](https://arxiv.org/abs/2608.08634)
- **Detail from the same paper's PDF** (search extract, not verified by direct reading):
  - Pooled accuracy is about 78% when the retrieved top-5 chunks contain the answer, and about 12% when retrieval fails.
  - The DeepSeek models cluster at 75–76%. R1 is more accurate but hallucinates more than V3.1 and V3.2. — [arXiv 2608.08634 PDF](https://arxiv.org/pdf/2608.08634v1)
  - The abstract summary also gave both a "lowest hallucination rate 0.08%" (Gemini 2.5 Pro) and a "0.08% refusal rate" for Chinese models' content filters. One of these may be an extraction error.
- **FinanceBench (Patronus, Nov 2023, older; 150-case evaluation sample).**
  - GPT-4-Turbo with a retrieval system answered incorrectly or refused **81%** of questions.
  - With the full document in long context it was **79% correct, about 17% wrong and 3–4% refused** (CNBC and Fortune differ slightly on refusals).
  - Long context was better but judged impractical for production. — [FinanceBench arXiv](https://arxiv.org/abs/2311.11944v1); [Patronus press release](https://prnewswire.com/news-releases/patronus-ai-launches-industry-first-llm-benchmark-for-finance-to-address-hallucinations-301990858.html); [Fortune](https://fortune.com/2023/12/21/chatgpt-understand-sec-filings-anthropic-meta-llama2-openai-finance-ai/)
- **FinRpt (Nov 2025) model comparison** (rating accuracy on 100 test samples):

  | Setup | Rating accuracy |
  |---|---|
  | Qwen2.5-7B alone | 45% |
  | Qwen2.5-72B alone | 46% |
  | Llama3.1-70B alone | 46% |
  | GPT-4o alone | 48% |
  | Gemini-2.5-Pro alone | 50% |
  | FinRpt-Gen framework (GPT-4o) | 51% |
  | FinRpt-Gen framework (Qwen2.5-7B, SFT+RL) | 55% |

  - Architecture plus fine-tuning beat model scale.
  - An LLM judge (GPT-4o, order-swapped pairwise) agreed with the human majority on 45 of 50 pairs (90%).
  - Human ratings were 4.20 for FinRpt reports vs 4.30 for expert-written reports, on a 0–5 scale. — [FinRpt](https://arxiv.org/html/2511.07322v1)
- **"Financial Statement Analysis with LLMs" (Kim, Muhn, Nikolaev).** The headline claim was that GPT-4 beats analysts at predicting earnings direction from anonymized statements. **The paper was withdrawn in v3 (20 Feb 2025)** after a co-author found data and analysis inconsistencies during replication. Do not rely on it. — [arXiv 2407.17866](https://arxiv.org/abs/2407.17866)
- **Other 2026 finance-agent benchmarks** (titles only, not read):
  - FinRetrieval (financial data retrieval by agents) — [arXiv 2603.04403](https://arxiv.org/pdf/2603.04403)
  - Fin-RATE (SEC-filings analytics) — [arXiv 2602.07294](https://arxiv.org/pdf/2602.07294)
  - FrontierFinance — [arXiv 2608.11683](https://arxiv.org/pdf/2608.11683)
  - Investor's Last Exam (look-ahead-free equity investing) — [arXiv 2610.38342](https://arxiv.org/pdf/2610.38342)

### Inferences
- invest2 already pre-collects verified data deterministically, which removes the dominant error source (retrieval failure) for the facts it covers. The remaining risk is facts the report needs that are not in the block, which then come from web research or from memory.
- The open-weight models near the frontier on Vals are large MoE/API models. None is about 27B, so a local 27B at Q3/Q4 should be expected to sit noticeably lower. No benchmark quantifies the gap directly (see Gaps).

### Gaps
- No 2025–2026 benchmark found reports ~14–32B local models (Qwen3.x-27B/32B, Gemma, Llama) on FinanceBench-style or agentic finance tasks.
- FinQA, TAT-QA, DocFinQA, SEC-QA and FinBen leaderboard values were not fetched this session.
- The Databricks "Long Context RAG Performance" study (arXiv 2411.03538, 2024) includes FinanceBench and is a known source on context-length degradation. It was not read this session.

---

## 4. Local ~14–32B open-weight models: quality, context, tool calling, speed

### Takeaway
Practitioner evidence on Qwen3.x-27B in LM Studio on 16 GB is anecdotal and conflicting:
- It fits only at a Q3-class quant for fully on-GPU inference.
- Tool calling ranges from "noticeably more reliable than most open models" to "loops or skips tools".
- Chat-template and quant choices matter.

No rigorous finance-specific evaluation of local 27B models was found.

### Cited Findings
- LM Studio lists Qwen3.8-27B as "trained for tool use", with a 16 GB minimum system-memory figure. — [LM Studio model page](https://lmstudio.ai/models/qwen/qwen3.8-27b)
- **Quant sizes on 16 GB VRAM.** Practitioner guides point 16 GB cards to a Q3-class quant (about 13 GB) to keep all weights on the GPU. One guide puts the Q4_K_M file at about 16.8 GB, above 16 GB before any vision projector. — [Pasquale Pillitteri](https://pasqualepillitteri.it/en/news/11335/qwen3-8-27b-run-local-16gb-lm-studio-unsloth); [AceCloud guide](https://acecloud.ai/blog/qwen3-8-27b-guide/); [Teamvoy](https://teamvoy.com/blog/qwen-3-8-27b/)
  - Attribution of each number to a specific guide comes from the search summary.
- **Conflicting tool-calling reports:**
  - A week-long personal review found tool calling "noticeably more reliable than with most open-weight models", provided an updated chat template is used to avoid parsing issues. — [GyanAangan review](https://gyanaangan.in/blog/qwen38-27b-on-lm-studio-bionic-i-ran-the-model-everyones-talking-about-for-a-week-full-setup-honest-review)
  - An older guide (about 100 days old) warns that the model may fail to call tools, loop, or skip them. It also says thinking should stay at least on "low", because non-thinking mode can return empty responses. — [search across Qwen3.8-27B guides](https://www.modemguides.com/blogs/modemguides-blog/run-qwen-3-8-locally-hardware-requirements) (exact attribution uncertain)
  - Guides note that agent workloads are especially sensitive to quantization losses, which cause more failed tool calls and retries. — [AceCloud guide](https://acecloud.ai/blog/qwen3-8-27b-guide/) (via search summary)
- **Small open models can work inside good scaffolding.**
  - A 17B open backbone in CIFQA's deterministic-tool framework beat larger frontier models on calculation-heavy QA. — [CIFQA](https://arxiv.org/abs/2608.26114)
  - A fine-tuned Qwen2.5-7B in FinRpt's multi-agent pipeline beat GPT-4o and Gemini-2.5-Pro used alone, on rating accuracy. — [FinRpt](https://arxiv.org/html/2511.07322v1)
- **Latency patterns in published systems:**
  - FinRpt bounds its pipeline at 9 LLM calls, pre-summarizes news and announcements with a small model, keeps only the top 10 news items, and caches crawling. The result is about 3–4 minutes per report on cloud APIs. — [FinRpt](https://arxiv.org/html/2511.07322v1)
  - Vals imposes a hard 2-hour cap per task. — [Vals](https://www.vals.ai/benchmarks/fabv2-1)

### Inferences
- A run of more than an hour is consistent with Vals cloud agents taking 15–35 minutes per single question, multiplied by a slower local 27B and many tool calls. The fix is a fixed budget and smaller contexts, not a faster model.
- Q3 vs Q4 is a real trade-off for tool reliability. Partial CPU offload at Q4 for the *writing* step (no tools, one long generation), with Q3 or a smaller model for tool-heavy research, is a plausible split. It has not been tested.

### Gaps
- No measured tokens/s, context-length degradation or tool-call success-rate data was found for Qwen 27B-class models on financial tasks.
- No source quantified the effect of a thinking budget on accuracy vs latency for these models in finance.

---

## 5. Constraining web research for agents

### Takeaway
Published finance agents constrain research through:
- A small, typed tool set (filings search, web search, page fetch, retrieval *over* the fetched page, calculator).
- Wall-clock caps.
- Pre-ranking and deduplication of news.

Explicit domain allow-lists and tool-call caps were not documented in the sources found.

### Cited Findings
- Vals harness design:
  - `web_search` is separate from `parse_html_page`.
  - `retrieve_information` queries the fetched HTML, so whole pages are not dumped into context.
  - EDGAR access is a dedicated tool.
  - Tasks are limited to 2 hours, with no numeric tool-call cap stated.
  - Top performers used relatively many tool calls. — [Vals Finance Agent v2.1](https://www.vals.ai/benchmarks/fabv2-1)
- FinRpt news pipeline:
  - Ranks news and keeps the top 10.
  - A small model filters irrelevant items and summarizes.
  - Near-duplicates are removed with BERTScore and MinHash.
  - Samples with fewer than 2 news items are excluded. — [FinRpt](https://arxiv.org/html/2511.07322v1)
- FinRobot lists "internet search results" as one input among structured filings and APIs. It gives no stated constraints. — [FinRobot](https://arxiv.org/html/2411.08804v1)
- Perplexity-style tools are only as good as the sources they pull. Practitioners advise checking the cited primary filing. — [Techpoint](https://techpoint.africa/guide/perplexity-finance-review/); [ThesisCheck](https://thesischeck.io/ai-stock-research-tools-compared)

### Inferences
- More tool calls correlate with higher Vals scores, but under a cloud model's speed. Locally, the marginal tool call costs minutes, so a budget is the main lever.
- A "retrieve over fetched page" tool, which returns the top-k relevant chunks instead of the full page, is the standard way to keep context small.

### Gaps
- No source documented domain allow-lists, source-ranking schemes, or per-run tool-call caps for finance research agents.

---

## 6. Report structure and diffing against previous reports

### Takeaway
AI-generated equity reports converge on a sell-side-like skeleton:
- Financial analysis.
- News and catalysts.
- Management and strategy.
- Risks.
- Valuation with a target or rating.
- Investment thesis.
- Peer benchmarking.

Multi-agent systems usually generate one section per agent. No source was found that diffs a new report against the previous one.

### Cited Findings
- FinRpt defines six sections: financial analysis, news analysis, management and development analysis, risk analysis, investment potential assessment, and a buy/sell rating. — [FinRpt](https://arxiv.org/html/2511.07322v1)
- FinRobot's report has: overview, financial performance, investment thesis with a buy/hold/sell rating, financial projections, valuation with target price, risk analysis, and competitor benchmarking. — [FinRobot](https://arxiv.org/html/2411.08804v1)
- In TradingAgents, separate analyst reports (fundamental, sentiment, news, technical) feed a bull-vs-bear debate, then a trader decision, then a risk review. That is an explicit bull/bear case structure. — [TradingAgents](https://arxiv.org/abs/2412.20138v6)
- FinRpt runs weekly analysis dates per company (10 per company), but treats each report independently. No diff or "what changed" section is described. — [FinRpt](https://arxiv.org/html/2511.07322v1)

### Inferences
- A "what changed since last report" section, computed in code by diffing the stored previous report JSON and the previous verified data block, would be a differentiator. It is cheap: deterministic, with no extra LLM calls beyond narration.

### Gaps
- No public source was found describing report-to-report diffing in AI equity research tools.
- Sell-side report templates were not researched beyond the AI systems above.

---

## Implications for invest2

Each item is tied to the evidence above. Items marked "(inference)" are design judgments, not measured results.

1. **Move every derived number into code and make the model reference IDs, not digits.**
   - What to compute: YoY and QoQ growth, margins, CAGR, per-share figures, multiples (P/E, EV/EBITDA, P/S, FCF yield), insider net buy/sell totals, price returns over windows, and peer medians and ranks.
   - Put each into the verified block with an ID, period and unit.
   - Have the local model emit placeholders such as `{F17}`, which a renderer formats.
   - Evidence:
     - Deterministic tools cut arithmetic hallucination from about 16–55% (frontier models) to about 4.5% (CIFQA, 17B backbone).
     - Multi-step calculations are where frontier models collapse (FAITH, via FinVerBench).
     - Reformatting alone can produce £1bn digit errors (XBRL benchmark).
   - This attacks the likely largest red bucket: derived figures the model computed itself.
2. **Make the verifier smarter before making the model smarter.**
   - Add tolerance and derivation rules to the checker, as ts3363 and VeriFin do:
     - Rounding tolerance.
     - Unit normalization (B/M/K, %, bp).
     - Fiscal vs calendar period aliases.
     - Currency conversion.
     - "Derivable from verified facts by a whitelisted formula" (for example, a growth rate from two verified revenues). Mark these green or a separate "derived" color.
   - Re-measure the 11% red rate after this. Part of it is probably a false-positive artifact of matching (inference).
3. **Blue numbers need captured evidence.**
   - Store the exact fetched text snippet for every web tool result. Accept a non-verified number only if it literally appears, after normalization, in a captured snippet from that run.
   - Otherwise mark it red, or drop it.
   - "Citations are not correctness" (Perplexity reviews). Vals documents models answering "from general knowledge, not the filings".
4. **Prefer a targeted repair loop over a full critic agent.**
   - After verification, send only the sentences containing red numbers, plus the fact table, back to the model with the instruction "replace with a fact ID or delete the claim".
   - This is bounded (one short call) and deterministic in scope.
   - Evidence:
     - Published report generators put their LLM correctors in dataset building, not at inference (FinRpt).
     - Bull/bear debate (TradingAgents) is validated only on trading backtests, not factual accuracy.
   - On a local 27B, a full-report critic pass would roughly double writing time for unproven gain (inference).
   - If a second opinion is wanted, one Gemini free-tier call as a final checker fits the 20 requests/day budget better than another local pass (inference). Gemini Flash-class models score competitively on Vals.
5. **Invest in coverage of the verified block, not more web research.**
   - Retrieval failure is the largest error source: 48.9% of failures, and accuracy of about 78% vs about 12% depending on retrieval success (Spörer 2026).
   - Removing the structured financial-extraction agent cost FinRpt 8 points of accuracy.
   - Audit which red numbers concern facts that EDGAR XBRL, the 8-K or yfinance could have supplied, and add them to the block. Examples: segment revenue, guidance ranges from the 8-K, share count, buybacks, debt maturities.
6. **Bound local runtime with hard budgets.**
   - Even cloud frontier agents spend about 15–35 minutes per single research question on Vals, and FinRpt reaches 3–4 minutes by capping at 9 calls with pre-summarized inputs.
   - Concretely (inference):
     - A research phase with max N tool calls (about 8–12) and a wall-clock cap (about 15–20 minutes), after which writing is forced.
     - A `retrieve_over_page` tool that returns the top-k chunks instead of whole pages.
     - Caching of fetched URLs across runs.
     - News pre-ranked and deduplicated, top ~10 (MinHash/embedding), and pre-summarized before the main model sees it.
     - Thinking kept at "low" for tool turns: non-thinking mode reportedly returns empty responses on Qwen3.8-27B.
     - Writing the report section by section with small contexts, instead of one huge JSON generation.
7. **Treat quant and template as reliability settings.**
   - On 16 GB, Q3 fits fully on the GPU, but agents are sensitive to quant losses.
   - Validate the LM Studio chat template for tool calls (reported parsing issues).
   - Consider Q4 with partial offload for the no-tools writing step (inference).
   - Constrain the report output with a JSON schema, so malformed output does not trigger retries (inference).
8. **Force commitment and forbid hedging.** Vals fails answers that give multiple candidate values. Instruct the model to pick one value with a fact ID, or to state "not available".
9. **Add a deterministic "what changed since last report" section.** Diff the previous report JSON and the previous verified block against the current ones: rating, thesis bullets, key metrics, new 8-K and Form 4 events. No surveyed tool does this, and it costs no extra model calls beyond narration.
10. **Build a small regression evaluation.**
    - Use about 10 fixed tickers. Track red, blue and green rates, runtime and tool-call counts per version.
    - Optionally add an order-swapped pairwise LLM judge on narrative quality. In FinRpt this agreed 90% with human analysts.
    - Add Vals-style "dealbreaker" checks, for example a wrong latest-quarter revenue fails the report.
11. **Do not cite Kim/Muhn/Nikolaev (2024)** as evidence that LLMs out-analyze analysts. The paper is withdrawn.
