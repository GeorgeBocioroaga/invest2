# Long (10–90+ min) LLM report jobs in a small Python web app: patterns and options (as of Nov 2026)

Source note: items marked "(not re-verified this session)" come from well-known official docs that were not fetched during this research pass. Everything else was checked against the cited page or search result on 2026-11-22. Some sources are secondary (community mirrors, forum posts, blogs); this is flagged inline.

## 1. Background-job options in FastAPI/Python without Redis; crash recovery

### Takeaway
Almost every "real" Python task queue (RQ, arq, SAQ, Dramatiq, Celery, Procrastinate) needs a broker or Postgres plus a separate worker process. For one node and one user with SQLite, the realistic choices are: (a) a hand-rolled DB table plus an in-process executor, (b) Huey with SqliteHuey (needs its own consumer process, and loses in-flight tasks on a crash), or (c) DBOS Transact, an in-process library with a SQLite system DB that resumes workflows step by step. APScheduler 4 is still pre-release, and FastAPI BackgroundTasks has no durability at all.

### Cited Findings
- **FastAPI BackgroundTasks** run in the same process after the response is sent. The docs recommend "bigger tools like Celery" for heavy background computation. There is no persistence, no status, and no cancel. (not re-verified this session) — [FastAPI docs: Background Tasks](https://fastapi.tiangolo.com/tutorial/background-tasks/)
- **APScheduler 4.x is still a pre-release.** The docs warn that "the v4.0 series is provided as a pre-release and may change in a backwards incompatible fashion". The newest alpha found was 4.0.0a6, whose notes list breaking changes to the data-store lease/cleanup API. 4.x data stores include PostgreSQL, MySQL, SQLite and MongoDB. The 4.x job-store format is incompatible with 3.x data. — [APScheduler migration/docs](https://apscheduler.readthedocs.io/en/master/migration.html); [4.0.0a6 release notes](https://newreleases.io/project/pypi/APScheduler/release/4.0.0a6); [README](https://raw.githubusercontent.com/agronholm/apscheduler/HEAD/README.rst)
- **Huey:**
  - A task interrupted by SIGKILL or a power loss is lost. Tasks running when SIGTERM arrives are "lost" and not retried by default.
  - A `SIGNAL_INTERRUPTED` handler can call `huey.enqueue(task)` to re-enqueue interrupted work.
  - Task locks can stay stuck after a consumer crash; the fix is `flush_locks()` or the consumer's `-f` flag.
  - SqliteHuey polls the database.
  - Sources: [Huey deployment](https://huey.readthedocs.io/en/latest/deployment.html); [Huey signals](https://huey.readthedocs.io/en/latest/signals.html); [Huey recipes](https://huey.readthedocs.io/en/latest/recipes.html); [Huey troubleshooting](https://huey.readthedocs.io/en/latest/troubleshooting.html)
- **DBOS Transact (Python):**
  - **Storage.** The system DB "may be either Postgres or SQLite, though Postgres is recommended for production" (connection string `sqlite:///path`). With no URL, DBOS uses a SQLite file named after the app. On SQLite, LISTEN/NOTIFY is ignored and DBOS always polls. — [DBOS configuration](https://docs.dbos.dev/python/reference/configuration)
  - **Queues.** Queues are persisted in the system DB. `worker_concurrency` and `global_concurrency` limit concurrency (`global_concurrency=1` gives in-order processing). Deduplication IDs are supported, as is a "return-existing" singleton policy.
  - **Timeouts.** "Timeouts are durable: they are stored in the database and persist across restarts", and the timeout clock starts at dequeue.
  - **Cancellation** "preempts its execution at the beginning of its next step". It does not interrupt a step that is already running.
  - Source for the three bullets above: [DBOS queue tutorial](https://docs.dbos.dev/python/tutorials/queue-tutorial)
  - **Recovery.** `DBOS.launch()` recovers all incomplete workflows. After too many failed recoveries a workflow is marked ERROR (default `max_recovery_attempts` is 50; this figure comes from a mirror of the docs). Workflows can be cancelled or resumed via `DBOS.cancel_workflow`, the CLI, or the UI. — [DBOS durability concept (mintlify mirror)](https://www.mintlify.com/dbos-inc/dbos-transact-py/concepts/durability); [DBOS workflow management](https://docs.dbos.dev/python/tutorials/workflow-management)
  - **Ecosystem.** Pydantic AI and LlamaIndex both ship DBOS integrations that use a SQLite system DB for durable agents. — [Pydantic AI + DBOS](https://ai.pydantic.dev/durable_execution/dbos); [LlamaIndex + DBOS](https://developers.llamaindex.ai/python/llamaagents/workflows/dbos/)
- **Broker-based or Postgres-only queues** (not re-verified this session): Procrastinate is Postgres-only. RQ and arq require Redis. SAQ requires Redis or Postgres. Dramatiq requires RabbitMQ or Redis. All of them run workers as separate processes. — [Procrastinate](https://procrastinate.readthedocs.io/); [RQ](https://python-rq.org/); [arq](https://arq-docs.helpmanual.io/); [SAQ](https://github.com/tobymao/saq); [Dramatiq](https://dramatiq.io/)
- **persist-queue** offers SQLite-backed queues, including an ack/nack variant (`SQLiteAckQueue`). It is a queue primitive only: no workers, scheduling, or status UI. (not re-verified this session) — [persist-queue](https://github.com/peter-wangxu/persist-queue)
- **ThreadPoolExecutor caveats:** Python threads "cannot be destroyed, stopped, suspended, resumed, or interrupted". `Future.cancel()` fails once the call is running. All threads queued to a `ThreadPoolExecutor` are joined before the interpreter exits. (not re-verified this session) — [threading docs](https://docs.python.org/3/library/threading.html); [concurrent.futures docs](https://docs.python.org/3/library/concurrent.futures.html)

### Inferences
- For a single uvicorn process with one user, a broker adds nothing a `runs` table cannot provide. Crash recovery for broker queues means re-delivering a message, which does not help a 60-minute LLM job: a redelivered job starts over from zero anyway. What actually helps is checkpointing stage outputs.
- Huey adds a second process plus SQLite storage, and it loses in-flight tasks on a crash. For this use case that is worse than a hand-rolled table, where the app at least records "interrupted".
- DBOS is the only library found whose model (an in-process library, SQLite, step checkpoints, durable timeouts, cancel/resume) matches invest2's needs. Its costs:
  - Workflow code must be deterministic, with side effects inside steps.
  - It brings a second SQLite file and its own schema and migrations.
  - Cancellation is still only at step boundaries, so the app needs its own in-step cancel flag for streaming LLM calls.
- Executor gotcha: because executor threads are joined at interpreter exit, a running 90-minute job can make Ctrl+C or uvicorn shutdown hang. The lifespan shutdown handler must set the run's cancel event (and mark the run interrupted) before exit.

### Gaps
- Not verified: exactly what APScheduler 3.x does with a one-off `date` job (SQLAlchemyJobStore) that was mid-execution when the process died. It is believed to be removed from the store when it is submitted, which would make it not crash-safe, but this was not confirmed from source.
- No source found on DBOS-on-Windows specifics, or on how DBOS behaves when its SQLite file sits next to an app SQLite DB under heavy write load.
- Not checked: whether RQ's worker now runs natively on Windows (older versions relied on `fork()`).

## 2. Progress reporting: polling vs SSE vs WebSockets; how research/chat apps do it

### Takeaway
FastAPI now has native SSE (since 0.135.0), and it supports sync generators. Even so, for a stage-level progress bar on a job of 10+ minutes, polling a status endpoint every 2–5 s is the simplest option that survives restarts. Chat apps (LibreChat, Open WebUI) decouple generation from the connection: the server-side job keeps running and records output, and the client reattaches. GPT Researcher pushes logs over a WebSocket. LangGraph exposes stream modes plus checkpointed state.

### Cited Findings
- **FastAPI SSE:**
  - Added in FastAPI 0.135.0. Use `from fastapi.sse import EventSourceResponse, ServerSentEvent` with `response_class=EventSourceResponse` and `yield`.
  - It sends a keep-alive `ping` comment every 15 s and sets `Cache-Control: no-cache` and `X-Accel-Buffering: no`.
  - Resume works through the `Last-Event-ID` header plus your own event IDs.
  - Plain `def` generators are allowed: "FastAPI will make sure it's run correctly so that it doesn't block the event loop."
  - The tutorial does not document disconnect or cleanup behaviour.
  - Sources: [FastAPI SSE tutorial](https://fastapi.tiangolo.com/tutorial/server-sent-events/); [FastAPI SSE reference](https://fastapi.tiangolo.com/reference/sse/)
- **HTMX polling:** `hx-trigger="every 2s"` polls an endpoint. A server response with HTTP 286 stops the polling. (not re-verified this session) — [htmx docs: polling](https://htmx.org/docs/#polling)
- **LibreChat "resumable streams":**
  - Each send creates a generation job that records every streamed delta.
  - On reconnect, the server rebuilds the content so far and sends it in one sync event, then continues the live stream.
  - Redis is only needed to move jobs between instances; single-instance mode uses a local cache.
  - Source: [LibreChat Resumable Streams](https://www.librechat.ai/docs/features/resumable_streams)
- **Open WebUI:**
  - Running generations are kept as asyncio tasks in a dict (`tasks.py`). A stop request cancels the local task, or broadcasts via Redis when there are multiple instances. This was read from a community mirror of the source.
  - Users report that responses finish server-side and are visible after a reload, even when the client went away.
  - Sources: [Open WebUI tasks.py (HF mirror)](https://huggingface.co/spaces/oki692/Webui/blob/main/backend/open_webui/tasks.py); [Open WebUI discussion #19548](https://github.com/open-webui/open-webui/discussions/19548)
- **Disconnect vs stop:** The Vercel AI SDK docs recommend that closing a tab should *not* cancel generation, and that user cancellation should go through a separate explicit stop endpoint. — [AI SDK: abort breaks resumable streams](https://ai-sdk.dev/docs/troubleshooting/abort-breaks-resumable-streams); [AI SDK: stopping streams](https://ai-sdk.dev/docs/advanced/stopping-streams)
- **GPT Researcher:** The backend emits progress through `stream_output()` over a WebSocket ("logs" event type), and the Next.js frontend consumes it in `useWebSocket.ts`. These are secondary or community sources. — [GPT Researcher skill guide](https://skillselion.com/skills/assafelovic/gpt-researcher); [websocket_manager.py (HF mirror)](https://huggingface.co/spaces/Shreyas094/GPT-Researcher/blame/main/backend/server/websocket_manager.py)
- **LangGraph:** stream modes (`values`, `updates`, `messages` for LLM tokens, `custom` via `get_stream_writer()`, `debug`) are separate from persistence. Progress can therefore be streamed live while state is checkpointed per step. (not re-verified this session) — [LangGraph streaming docs](https://docs.langchain.com/oss/python/langgraph/streaming)
- **STORM:**
  - The pipeline is split into explicit stages (research → outline → article → polish), each switched on by flags (`do_research`, `do_generate_outline`, `do_generate_article`, `do_polish_article`).
  - Intermediate artifacts are written to an output directory, so later stages can be re-run from saved earlier outputs.
  - (not re-verified this session) — [stanford-oval/storm README](https://github.com/stanford-oval/storm)

### Inferences
- The robust pattern shared by LibreChat and Open WebUI is: **the job's lifetime is independent of the HTTP connection, and its output is recorded server-side**. invest2's `analysis_runs` plus polling already does this.
- SSE pays off only if token-level live preview is wanted.
  - Caution: a sync SSE generator holds one AnyIO threadpool thread for the whole connection. Prefer an async generator that reads in-memory state.
  - For a 90-minute job, a cheaper alternative is to keep a throttled "last N characters of report text" in memory and return it in the poll JSON.
- Polling at 2–5 s against SQLite is trivial load for a single user. It also tolerates page reloads, sleep/wake, and app restarts without any reconnect logic.

### Gaps
- Perplexica/Vane internals (how it streams research steps) were not examined in this pass.
- Not confirmed: whether FastAPI's native SSE cancels the generator promptly on client disconnect.

## 3. Cancellation: threads, streaming requests, LM Studio / llama.cpp behaviour, timeout layering

### Takeaway
Python threads can only be cancelled cooperatively: check a `threading.Event` between stages, between tool calls, and per streamed chunk. For the local LLM, the effective "kill" is to **close the streaming HTTP response**. LM Studio logs "Client disconnected. Stopping generation…" and stops. llama-server releases the slot on disconnect for streamed requests, but non-streamed requests and prompt processing were historically harder to abort. httpx timeouts apply per operation, not to the whole call, so a wall-clock deadline needs its own check.

### Cited Findings
- **LM Studio, server side:** Users report that LM Studio's log shows "Client disconnected. Stopping generation…" when the caller disconnects. One report on LM Studio 0.3.34 saw "[LM STUDIO SERVER] Client disconnected" during long reasoning runs that hit client timeouts. These are user reports; no official doc on HTTP-level disconnect behaviour was found. — [Elastic forum](https://discuss.elastic.co/t/elastic-openai-connector-local-llm/375228); [Cursor forum](https://forum.cursor.com/t/request-timeout-adjustment-in-cursor-ide/146080)
- **LM Studio SDK:** documents explicit cancellation via `AbortController`; the stop reason is reported as `userStopped`. — [LM Studio docs: cancelling predictions](https://www.lmstudio.ai/docs/typescript/llm-prediction/cancelling-predictions)
- **llama.cpp:**
  - Issue #9679 is titled "server: cancel prompt processing & non-streamed requests when connection closed", which shows those cases were not covered initially. Its final state was not confirmed.
  - Server logs show "srv stop: cancel task" on cancellation.
  - A secondary blog (which cites no sources) states that llama-server "has cancellation built into its slot model", releasing the slot when the connection closes, at decode-step granularity.
  - A recent llama.cpp commit reportedly adds an *opt-in* SSE replay buffer in which generation continues after the client drops. This comes from a search summary only; the page fetch failed with HTTP 429.
  - Sources: [llama.cpp #9679](https://github.com/ggml-org/llama.cpp/pull/9679); [llama.cpp #20921](https://github.com/ggml-org/llama.cpp/issues/20921); [Contra Collective blog](https://contracollective.com/blog/local-llm-request-cancellation-abort-disconnect-m5-max-2026); [commit via semanticdiff](https://app.semanticdiff.com/gh/ngxson/llama.cpp/commit/c3aae38c79b0db5495c2c81d40500b2cfb7331c0)
- **Proxies in front of llama-server must propagate the disconnect.** The llamactl fork added backend cancellation because "otherwise the backend keeps generating tokens". In ik_llama.cpp, a disconnect on a queued request once aborted another client's active decode under `--parallel 1` (a fork-specific bug). — [llamactl fork](https://codeberg.org/beugul/llamactl); [ik_llama.cpp PR #1941](https://github.com/ikawrakow/ik_llama.cpp/pull/1941)
- **Closing the HTTP connection only cancels generation if the server propagates it.** Both the AI SDK docs and Ably note this; it is a server feature, not something the protocol guarantees. — [AI SDK: stopping streams](https://ai-sdk.dev/docs/advanced/stopping-streams); [Ably: stop vs disconnect](https://ably.com/blog/stop-vs-disconnect-canceling-ai-streaming)
- **httpx timeouts** (connect/read/write/pool) apply per operation. The read timeout is the maximum wait between received chunks, so a steadily streaming response never hits a "total" timeout. (not re-verified this session) — [httpx timeouts](https://www.python-httpx.org/advanced/timeouts/)
- **DBOS** cancellation takes effect only at the start of the next step. **OpenAI Agents SDK** runs can be stopped with `cancel(mode="after_turn")` and resumed from `RunState`. Both are boundary-level cancels. — [DBOS queue tutorial](https://docs.dbos.dev/python/tutorials/queue-tutorial); [OpenAI Agents SDK: running agents](https://raw.githubusercontent.com/openai/openai-agents-python/main/docs/running_agents.md)

### Inferences
- **Use `stream=True` for every LM Studio call**, even when the UI shows no tokens. Streaming gives:
  - a per-chunk point to check the cancel flag and the deadline,
  - a way to abort (close the stream or exit the `with` block, which closes the socket and makes LM Studio stop and free the GPU),
  - stall detection through the read timeout.
- A non-streamed 20-minute call cannot be cleanly aborted from a worker thread.
- Set the read timeout generously for the first token. Prompt processing of a long research context on a ~27B model on a 16 GB GPU can take minutes before any byte arrives.
- Use three timeout layers:
  - **per-read timeout:** stall detection;
  - **per-stage wall-clock deadline:** checked in loops, and passed down as "time remaining" to cap `max_tokens` or the number of tool calls;
  - **global run deadline.**
- The Gemini call cannot be interrupted mid-request in a meaningful way. On cancel, just stop waiting and discard its result.

### Gaps
- No official LM Studio documentation of disconnect semantics; the behaviour above rests on user logs.
- Not verified on the current LM Studio build: whether a disconnect during *prompt processing* (before the first token) is honoured. Test it once locally.
- Not confirmed: llama.cpp issue #9679's resolution and current master behaviour for non-streamed requests.

## 4. Time and iteration budgets for agents; graceful degradation

### Takeaway
Frameworks cap agent loops by step or turn count, not by wall clock: smolagents `max_steps=20`, OpenAI Agents SDK `max_turns` (10 by default per a secondary source), LangGraph `recursion_limit` (25 in older versions), GPT Researcher `MAX_ITERATIONS=3` and `DEEP_RESEARCH_DEPTH=2`. Wall-clock deadlines are left to the application. The best-practice fallback when the budget runs out is "produce a final answer from what was gathered" rather than an error. The OpenAI Agents SDK has a built-in hook for this (`error_handlers["max_turns"]`).

### Cited Findings
- **smolagents:** `max_steps: int = 20`, the "maximum number of steps the agent can take to solve the task". This was read from a community copy of the source. — [smolagents agents.py (HF copy)](https://huggingface.co/spaces/Duibonduil/Final_Assignment_Template3/blob/main/src/smolagents/agents.py)
- **OpenAI Agents SDK (Python):**
  - Exceeding `max_turns` raises `MaxTurnsExceeded` ("could not complete its task within the specified number of agent-loop turns (LLM calls)"), and `max_turns=None` disables the limit.
  - Runner entry points accept `error_handlers` keyed by `"max_turns"` to "return a controlled final output instead of ending the run with the corresponding error".
  - The default value was not stated on the page; a secondary blog says the JS SDK defaults to 10.
  - Sources: [Running agents (docs source)](https://raw.githubusercontent.com/openai/openai-agents-python/main/docs/running_agents.md); [Agents SDK exceptions](https://openai.github.io/openai-agents-python/ref/exceptions/); [JS maxTurns blog](https://nerdleveltech.com/openai-agents-js-maxturns-approval-resume-tested)
- **LangGraph `recursion_limit`:** it is configurable through the run config to prevent infinite loops. An older GitHub issue shows a limit of 25; the current default was not confirmed. — [LangGraph Pregel reference](https://reference.langchain.com/python/langgraph/pregel/main); [langgraph #5741](https://github.com/langchain-ai/langgraph/issues/5741)
- **GPT Researcher:** `MAX_ITERATIONS` (default 3) caps query-expansion and search-refinement iterations. `DEEP_RESEARCH_DEPTH` (default 2) sets the levels or sequential searches per research path. — [GPT Researcher config](https://docs.gptr.dev/docs/gpt-researcher/gptr/config); [GPT Researcher deep research](https://docs.gptr.dev/docs/gpt-researcher/gptr/deep_research)
- **DBOS** workflow timeouts are durable across restarts and cancel the workflow and its children. — [DBOS queue tutorial](https://docs.dbos.dev/python/tutorials/queue-tutorial)

### Inferences
- Use a **dual budget** for the research stage: `max_tool_calls` (a count, e.g. 15–30) **and** `deadline` (wall clock, e.g. 20 min), whichever comes first.
  - Check both before each new tool call; never start a tool call that cannot finish in time.
  - When the budget runs out, inject a final user or system message such as "Research budget exhausted; summarize findings now" and run a short, `max_tokens`-capped summarization call. Mark the result `research_truncated=true` instead of failing. This mirrors the Agents SDK `error_handlers` and smolagents' final-answer-on-max-steps behaviour; the smolagents part is not re-verified.
- For the report stage, compute `max_tokens` from the remaining time × the measured tokens/s, rather than relying only on a 90-minute kill. On expiry, keep the partial text and set status `done_partial` (or `failed` with the partial text saved).
- Persist the budget used (tool calls, tokens, seconds per stage) in `progress_json`. It doubles as telemetry for tuning the budgets later.

### Gaps
- The current LangGraph default `recursion_limit` and the OpenAI Agents SDK Python default `max_turns` were not confirmed from primary docs.
- No framework found that implements wall-clock budgets natively, other than DBOS timeouts at workflow level.

## 5. Durability and checkpointing: resuming instead of redoing

### Takeaway
The industry pattern (LangGraph checkpointers, DBOS steps, STORM stage files, LibreChat delta logs) is to persist each completed unit of work keyed by run and step, and on restart to skip what is done. LangGraph offers `SqliteSaver` with `sync`, `async` and `exit` durability modes. DBOS gives step-level resume on SQLite. For invest2's ~5 coarse stages, a `run_stages` table (or JSON blobs) gives most of the benefit without adopting a framework.

### Cited Findings
- **LangGraph checkpointers:**
  - Checkpointers persist "a thread's graph state as checkpoints".
  - `InMemorySaver` is lost on restart. `SqliteSaver` is a local file-based option, described as suited to development. `PostgresSaver` and `AsyncPostgresSaver` are aimed at production.
  - Checkpoints accumulate, so pruning or retention is advised.
  - Sources: [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/durable-execution); [LangGraph checkpointers](https://docs.langchain.com/oss/python/langgraph/checkpointers)
- **LangGraph durability modes:** `Durability = Literal['sync','async','exit']`.
  - `sync`: "persisted synchronously before the next step starts".
  - `async`: "persisted asynchronously while the next step executes".
  - `exit`: "persisted only when the graph exits".
  - The default is disputed between secondary sources (some say `async`, one says `sync`), and the official page does not state it.
  - Sources: [LangGraph Durability reference](https://reference.langchain.com/python/langgraph/types/Durability); [Mintlify persistence guide](https://www.mintlify.com/langchain-ai/langgraph/guides/persistence); [wikidocs](https://wikidocs.net/319030)
- **LangGraph resume semantics:** a node that was interrupted re-runs from its *start* on resume, so the work inside a node is redone. (Secondary article on interrupt/resume.) — [levelup.gitconnected article](https://levelup.gitconnected.com/your-langgraph-node-runs-twice-after-interrupt-thats-by-design-99ad00fc48ef)
- **DBOS:** functions are checkpointed into Postgres or SQLite, and `DBOS.launch()` automatically recovers incomplete workflows. Cancelled or ERROR workflows can be resumed. — [Pydantic AI + DBOS](https://ai.pydantic.dev/durable_execution/dbos); [DBOS workflow management](https://docs.dbos.dev/python/tutorials/workflow-management)
- **LibreChat** persists every streamed delta of a generation job, so it can rebuild partial output after a reconnect. — [LibreChat Resumable Streams](https://www.librechat.ai/docs/features/resumable_streams)

### Inferences
- Checkpoint granularity should match cost. Data-collection stages (yfinance, filings, Reddit) take minutes, while research and report take tens of minutes. So:
  - Save each data stage's output once it is complete.
  - In the research stage, persist each tool call and its result as it finishes. A restarted run can then either continue research with the transcript or jump straight to writing.
  - Save report text in throttled chunks (e.g. every 30–60 s) for a partial-result fallback.
- Every framework re-runs the unit that was interrupted (a LangGraph node, a DBOS step). Mid-stream LLM generation is never resumed, only re-issued, so smaller units mean less redone work.
- Key stage outputs by `(run_id, stage)`, and store an input fingerprint (ticker plus data date) so a resume does not reuse stale data from days earlier.

### Gaps
- DBOS on Windows, and SQLite-backed DBOS under load next to another SQLite DB, were not verified.
- LangGraph's `SqliteSaver` concurrency limits (it uses its own connection) were not investigated.

## 6. SQLite concurrency with a background writer plus web requests

### Takeaway
WAL lets readers and the single writer coexist, but there is still only one writer at a time. Avoiding "database is locked" requires: a busy timeout on every connection, short write transactions, and `BEGIN IMMEDIATE` for transactions that read and then write. In a deferred read→write upgrade, SQLite returns SQLITE_BUSY immediately without honouring busy_timeout.

### Cited Findings
- **Deferred transactions skip the busy timeout:** "busy_timeout allows retrying on SQLITE_BUSY, but that does not work if a read-only transaction is upgraded to a write transaction". `BEGIN IMMEDIATE` "uses the busy_timeout logic to try to wait". — [TaskChampion PR #412](https://github.com/GothenburgBitFactory/taskchampion/pull/412)
- **Simon Willison on web apps:** one of the most common SQLite gotchas when deploying it for a web application is the need to use `BEGIN IMMEDIATE` for write transactions. He adds that seeing SQLITE_BUSY in WAL mode usually means some write transactions are not using it. — [Simon Willison: SQLite busy](https://simonwillison.net/2025/Feb/17/sqlite-busy/)
- **Checkpoints and EXCLUSIVE in WAL:** a WAL checkpoint can return SQLITE_BUSY immediately if another checkpointer is running. In WAL mode, EXCLUSIVE behaves like IMMEDIATE (it blocks writers, not readers). These are SQLite forum answers. — [SQLite forum](https://sqlite.org/forum/forumpost/04ed1d235b); [SQLite forum](https://sqlite.org/forum/forumpost/931be182c2)
- **Python `sqlite3` defaults:** `timeout=5.0` seconds is the default busy wait. (not re-verified this session) — [Python sqlite3 docs](https://docs.python.org/3/library/sqlite3.html)

### Inferences
- The background job should:
  - open a **new short session per progress update** (or per stage-output write) and commit immediately;
  - **never hold a SQLAlchemy session or transaction open across an LLM call**;
  - throttle progress writes to at most one every 1–2 s.
- The job-claiming update (`queued → running`) and the cancel and startup-recovery updates are read-then-write operations. Use `BEGIN IMMEDIATE`, for example via a SQLAlchemy `begin` event on the pysqlite connection, or do a single conditional `UPDATE ... WHERE status='queued'`.
- Two writer threads can contend for the write lock: the APScheduler worker (1 thread) and the analysis executor (1 thread). Set busy_timeout to around 15–30 s, and keep each write transaction to milliseconds.

### Gaps
- The exact SQLAlchemy 2.x recipe for `BEGIN IMMEDIATE` under the Python 3.12+ `autocommit` attribute was not re-checked in this pass.

## Implications for invest2

**Overall: the proposed design is sound and matches what comparable apps do.** It has a job record (`analysis_runs`) whose lifetime is independent of the HTTP request, a single in-process executor, status polling, explicit cancel, and "mark interrupted on startup". That is the same decoupling LibreChat and Open WebUI use, scaled down to one process. No broker library is justified, because every Redis, RabbitMQ or Postgres queue adds infrastructure and still restarts a crashed 60-minute job from zero. Recommended additions and changes:

1. **Checkpoint stage outputs, not just status.** Add a `run_stages` table (or a JSON column per stage) holding each completed stage's output, the research transcript (each tool call and its result appended as it completes), and periodically flushed partial report text. At startup, mark `running` runs as `interrupted` but offer **Resume**, which skips completed stages (verify an input fingerprint or data date first). Re-enqueue `queued` runs automatically, since they never started, rather than marking them interrupted.
2. **Stream every LM Studio call and make cancel close the stream.**
   - Use one `threading.Event` per run.
   - Check it between stages, before each tool call, and on every streamed chunk.
   - On cancel or deadline, close the stream (exit the `with` block or call `stream.close()`). LM Studio logs "Client disconnected. Stopping generation…" and frees the GPU.
   - Verify once that this also works during prompt processing.
   - Don't use non-streamed calls for long generations.
   - For Gemini, stop waiting and discard the result.
3. **Use three timeout layers:**
   - httpx read timeout as stall detection, generous for the first token (minutes);
   - per-stage wall-clock deadlines (research ≤20 min, report ≤90 min) checked in loops;
   - a global run deadline.
   Remember that httpx has no total-time timeout for streams.
4. **Degrade gracefully on budget expiry.**
   - Research: cap by both tool-call count and deadline. When either runs out, force a "summarize what you have" turn and continue to the report with `research_truncated=true`. This is the `error_handlers["max_turns"]` / final-answer-on-max-steps pattern.
   - Report: derive `max_tokens` from the remaining time and the measured tokens/s. On expiry, save the partial report as `done_partial` rather than losing it.
5. **Polling first, SSE optional.**
   - Poll the status endpoint every 2–5 s (fetch or HTMX `every 2s`, stopped with HTTP 286 when the run reaches a terminal state). It is restart-proof and cheap.
   - For live token preview, return a throttled tail of the report text in the poll JSON.
   - If SSE is added later, FastAPI ≥0.135 has native `EventSourceResponse`. Use an *async* generator reading in-memory state, because a sync generator pins a threadpool thread for the whole connection.
6. **Handle shutdown explicitly.** `ThreadPoolExecutor` threads are joined at interpreter exit, so in the FastAPI lifespan shutdown handler: set every active run's cancel event, mark the runs `interrupted`, then shut down the executor. Otherwise Ctrl+C or a `--reload` can hang for up to 90 minutes. Run uvicorn with a single worker process, because the in-process queue assumes one.
7. **Avoid GPU contention.** If any APScheduler batch job also calls LM Studio, share a "GPU/LLM" lock (the existing TTL lock row) between the scheduler and the analysis executor, so two 27B generations never run concurrently on 16 GB.
8. **SQLite hygiene:**
   - Use a short new session per progress or stage write, never open across an LLM call.
   - Throttle progress writes to at most one per 1–2 s.
   - Set busy_timeout to around 15–30 s.
   - Use `BEGIN IMMEDIATE` or a single conditional `UPDATE` for claim, cancel and recovery transitions.
9. **Library choice.**
   - **Keep the hand-rolled table queue.** At ~5 coarse stages and one job at a time, it is about 150–250 lines and fits the existing SQLAlchemy/Alembic setup.
   - **DBOS Transact** is the only library that genuinely fits: in-process, SQLite, step checkpoints, durable timeouts, resume. It is worth revisiting if more multi-stage durable workflows appear, but it brings determinism rules and a second DB schema, and its cancel is still step-boundary only.
   - **Not recommended here:**
     - Huey: an extra consumer process, and in-flight tasks are lost on a crash.
     - APScheduler 4: still pre-release.
     - APScheduler 3 one-off jobs: not crash-safe for running jobs (unverified).
     - LangGraph checkpointer: only worthwhile if the research agent is rewritten as a LangGraph graph.
