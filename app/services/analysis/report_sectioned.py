"""The local report in 3 short passes instead of one long answer (WP-06, ADR-3; ANL-21, defect F-10).

One answer of 10 sections with "thinking" took the local model (~4 tok/s on a 16 GB GPU) 20–60+ minutes, and a
budget that ran out near the end left a half-written JSON. Here the same context is written once and every pass
extends the same conversation, so the first messages are byte-for-byte identical across passes and LM Studio /
llama.cpp reuse their KV cache (no second prefill of ~10k tokens):
  [system, context] → pass 1: fundamentals + discrepancies
  [system, context, pass 1 question, pass 1 answer] → pass 2: sector + catalysts + strengths + risks + sources
  [… pass 2 question, pass 2 answer] → pass 3: verdict + summary + watch (with structured predicates)
Each pass has a small JSON schema (the local report schema restricted to its fields), its own token budget and its
own checkpoint in analysis_run_stages: a resumed run starts at the first pass without one. When the stage's time
budget runs out in pass 2 or 3, the passes already written make a partial report (`partial` = True).
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from typing import Any

from app.services import local_llm
from app.services.analysis import progress as stages
from app.services.analysis.progress import NULL as NO_PROGRESS
from app.services.analysis.progress import Progress

logger = logging.getLogger(__name__)

SYSTEM = ("You are a senior equity analyst (fundamental analysis, 6–12 month horizon). The user gives you the data "
          "once, then asks for the report one part at a time. Answer each part ONLY with valid JSON.")


@dataclass(frozen=True)
class Pass:
    name: str  # the checkpoint name (analysis_run_stages.stage, ≤ 30 characters)
    label: str
    fields: tuple[str, ...]
    max_tokens: int
    question: str


PASSES = (
    Pass("report_fundamentals", "fundamentals", ("fundamentals", "discrepancies"), 4096,
         'Write PART 1 of the report: "fundamentals" (4–6 items: valuation vs. benchmarks, profitability, growth, '
         "balance-sheet health with the Piotroski / Altman / Beneish scores, the reverse DCF, capex vs. depreciation "
         'and owner earnings when present; each with "evidence") and "discrepancies" (empty list if none).'),
    Pass("report_sector", "sector, catalysts, strengths, risks", ("sector", "catalysts", "strengths", "risks",
                                                                   "sources"), 5120,
         'Write PART 2: "sector" (one item for EACH theme of Section 1b, in order, "theme" copied exactly), '
         '"catalysts" (3–5, including recent rating / target changes), "strengths" (EXACTLY 3), "risks" (EXACTLY 3, '
         'each with its early "signal") and "sources" (only the sources you cite).'),
    Pass("report_verdict", "verdict and what to watch", ("verdict", "summary", "watch"), 2048,
         'Write PART 3, from parts 1 and 2: "verdict" (valuation: cheap / fair / expensive; momentum: positive / '
         'neutral / negative; confidence: high / medium / low; each with a one-sentence "reason" with figures), '
         '"summary" (3–4 sentences) and "watch" (3–4 measurable items: indicator, threshold, when, and a '
         '"predicate" with the metric_key from its list, or custom_qualitative when none fits).'),
)


def base_messages(context: str) -> list[dict[str, str]]:
    """The immutable prefix of every pass (built once per report)."""
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": context}]


def answer_text(data: dict[str, Any]) -> str:
    """A pass's answer as it is put back into the conversation: always the same bytes for the same data."""
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def pass_schema(full: dict[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
    return {"type": "object", "properties": {f: full["properties"][f] for f in fields}, "required": list(fields)}


def _usage_add(total: dict[str, int], usage: dict[str, Any] | None) -> None:
    for key, value in (usage or {}).items():
        if isinstance(value, int):
            total[key] = total.get(key, 0) + value


def run_sectioned(provider: Any, context: str, schema: dict[str, Any], reasoning: str = "none",
                  progress: Progress | None = None) -> dict[str, Any]:
    """The 3 passes → {"data" (the report answer, all parts), "usage", "speed", "partial", "passes"}.

    `provider`: an LLMProvider (LocalOpenAIProvider in the app, a fake in the tests); `schema`: the full local
    report schema (with the news / source ids and the profile's themes); `progress`: the run's checkpoints."""
    progress = progress or NO_PROGRESS
    messages = base_messages(context)
    merged: dict[str, Any] = {}
    usage: dict[str, int] = {}
    speed, partial, done = None, False, []
    for number, step in enumerate(PASSES, start=1):
        question = {"role": "user", "content": step.question}
        saved = progress.saved(step.name)
        if isinstance(saved, dict) and saved:
            data, status = saved, "reused"
        else:
            progress.stage(stages.REPORT, "running", f"pass {number}/3: {step.label}")
            started = time.monotonic()
            # pass 3 summarises parts 1 and 2: little thinking is needed
            effort = "low" if number == 3 and reasoning not in ("", "none") else reasoning
            try:
                result = provider.chat_json(messages + [question], pass_schema(schema, step.fields), name=step.name,
                                            reasoning=effort, max_tokens=step.max_tokens)
            except local_llm.LocalLLMTimeout as exc:
                data = {k: v for k, v in (local_llm.repair_partial_json(exc.partial) or {}).items()
                        if k in step.fields}
                if number == 1 and not data.get("fundamentals"):
                    raise  # nothing usable yet: the caller decides (fallback to Gemini, or the error)
                logger.warning("sectioned_report_budget_used", extra={"pass": step.name, "kept": sorted(data)})
                merged.update(data)
                done.append({"name": step.name, "status": "partial"})
                partial = True
                break
            data = {k: v for k, v in result["data"].items() if k in step.fields}
            _usage_add(usage, result.get("usage"))
            speed = result.get("speed") or speed
            progress.save(step.name, data, round(time.monotonic() - started, 1))
            status = "done"
        merged.update(data)
        done.append({"name": step.name, "status": status})
        messages = messages + [question, {"role": "assistant", "content": answer_text(data)}]
    return {"data": merged, "usage": usage, "speed": speed, "partial": partial, "passes": done}
