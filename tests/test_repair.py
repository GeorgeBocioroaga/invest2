"""ANL-20: one short call rewrites the sentences with red figures; a fix is kept only if it has fewer red figures."""

import json

import pytest

from app.core.config import Settings
from app.services.analysis import builder, repair
from app.services.analysis import report_writer
from app.services.analysis.facts import build_facts
from app.services.analysis.progress import Progress
from app.services.analysis.verify import NumberChecker
from tests.test_facts import VERIFIED

FACTS = build_facts(VERIFIED)  # F1 = +20.0% upside to the mean target


def checkers():
    return (NumberChecker([100.0, 120.0] + [f["value"] for f in FACTS]), None, NumberChecker([]))


def report():
    return {
        "verdict": {"valuation": {"rating": "fair", "reason": "Price 100 vs target 120: upside of 23% to the mean."}},
        "summary": "Solid quarter, margin 77.7% and growth everywhere.",
        "fundamentals": [{"text": "Price 100", "evidence": "price_usd"}, {"text": "Backlog of 99 billion", "evidence": "x"}],
        "sector": [], "strengths": [], "risks": [{"detail": "Customer share 31%", "title": "t"}],
        "catalysts": [{"text": "Order worth 10 billion", "effect": "up"}],
    }


def test_red_sentences_lists_the_checked_texts_with_red_figures_only():
    items = repair.red_sentences(report(), checkers())
    assert [i["path"] for i in items] == [("verdict", "valuation", "reason"), ("summary",), ("fundamentals", 1, "text"),
                                         ("risks", 0, "detail")]
    assert items[0]["red"] == ["23%"] and items[1]["red"] == ["77.7%"]  # catalysts (news) are not repaired


def test_repair_keeps_only_the_fixes_that_improve():
    prompts = []

    def ask(prompt):
        prompts.append(prompt)
        return {"fixes": [
            {"id": 1, "text": "Price 100 vs target 120: upside of {F1} to the mean."},  # red → calculated id
            {"id": 2, "text": "Solid quarter, margin 81.2% and growth everywhere."},  # still red: rejected
            {"id": 3, "text": "Backlog"},  # gutted: rejected
            {"id": 4, "text": "Customer share {F99}"},  # unknown id: rejected
            {"id": 9, "text": "out of range"}, "junk",
        ]}

    original = report()
    fixed, summary = repair.repair_report(original, FACTS, VERIFIED, checkers(), ask)
    assert fixed["verdict"]["valuation"]["reason"] == "Price 100 vs target 120: upside of +20.0% to the mean."
    assert fixed["summary"] == original["summary"] and fixed["fundamentals"][1]["text"] == "Backlog of 99 billion"
    assert summary["tried"] == 4 and summary["fixed"] == 1 and summary["error"] is None
    assert summary["changes"] == [{"before": "Price 100 vs target 120: upside of 23% to the mean.",
                                   "after": "Price 100 vs target 120: upside of +20.0% to the mean."}]
    assert original["verdict"]["valuation"]["reason"].endswith("23% to the mean.")  # the input is not changed
    prompt = prompts[0]
    assert "1. Price 100 vs target 120: upside of 23% to the mean.\n   unverified: 23%" in prompt
    assert "F1 = +20.0%" in prompt and "between X and Y" in prompt and "English" in prompt


def test_repair_failure_or_nothing_to_fix_leaves_the_report():
    def boom(prompt):
        raise RuntimeError("LM Studio stopped")

    fixed, summary = repair.repair_report(report(), FACTS, VERIFIED, checkers(), boom)
    assert fixed == report() and summary["error"] == "LM Studio stopped" and summary["fixed"] == 0

    clean = {"verdict": {}, "summary": "Price 100.", "catalysts": [{"text": "10 billion"}]}
    called = []
    fixed, summary = repair.repair_report(clean, FACTS, VERIFIED, checkers(), lambda p: called.append(p))
    assert fixed is clean and summary["tried"] == 0 and called == []


class FakeProgress(Progress):
    def __init__(self, saved=None):
        self.stages, self._saved, self.stored = [], saved, {}

    def stage(self, name, status, detail=None):
        self.stages.append((name, status))

    def saved(self, name):
        return self._saved

    def save(self, name, data, seconds=None):
        self.stored[name] = data


def test_run_repair_chooses_the_model_and_respects_the_setting(monkeypatch):
    calls = []

    def fake_chat_json(base_url, model, prompt, schema, **kwargs):
        calls.append((model, schema, kwargs.get("deadline")))
        return {"data": {"fixes": [{"id": 1, "text": "Price 100 vs target 120: upside of {F1} to the mean."}]}}

    monkeypatch.setattr(repair.local_llm, "chat_json", fake_chat_json)
    verified = {**VERIFIED, "valuation_and_price": {**VERIFIED["valuation_and_price"]}}
    settings = Settings(_env_file=None)
    progress = FakeProgress()
    fixed, summary = repair.run_repair(report(), {"provider": "local", "model": "qwen"}, FACTS, verified, [],
                                       settings, "en", progress, {"deadline": 123.0})
    assert calls == [("qwen", repair.REPAIR_SCHEMA, 123.0)]
    assert summary["fixed"] >= 1 and ("repair", "running") in progress.stages and ("repair", "done") in progress.stages
    assert progress.stored["repair"]["summary"] == summary

    # a Gemini report is not repaired by default (it would spend a request of the daily limit)
    assert repair.run_repair(report(), {"provider": "gemini"}, FACTS, verified, [], settings, "en",
                             FakeProgress()) == (report(), None)
    off = Settings(_env_file=None, REPORT_REPAIR="off")
    assert repair.run_repair(report(), {"provider": "local"}, FACTS, verified, [], off, "en",
                             FakeProgress())[1] is None
    # a resumed run reuses the saved repair
    # (saved before v3: its report has the old keys and is read with the canonical ones)
    saved = {"report": {"rezumat": "saved"}, "summary": {"tried": 1, "fixed": 1}}
    resumed = FakeProgress(saved=saved)
    reused, reused_summary = repair.run_repair(report(), {"provider": "local"}, FACTS, verified, [], settings, "en",
                                               resumed)
    assert reused["summary"] == "saved" and reused["risks"] == [] and reused_summary == saved["summary"]
    assert resumed.stages == [("repair", "reused")] and len(calls) == 1


def test_generation_with_repair_all_rewrites_a_gemini_report(monkeypatch):
    from tests.test_report import REPORT_JSON, _patch_network

    _patch_network(monkeypatch)
    data = json.loads(json.dumps(REPORT_JSON))
    data["rezumat"] = "Evaluare rezonabilă; creștere de 123,4% a ceva."
    monkeypatch.setattr(report_writer, "run_report", lambda *a, **k: {"data": data, "sources": [], "provider": "gemini",
                                                                "model": "gemini-2.5-flash"})
    asked = []

    def fake_gemini_ask(api_key, model):
        def ask(prompt):
            asked.append(prompt)
            return {"fixes": [{"id": i + 1, "text": "Evaluare rezonabilă."} for i in range(5)]}
        return ask

    monkeypatch.setattr(repair, "gemini_ask", fake_gemini_ask)
    payload = builder.generate_analysis("AVGO", Settings(_env_file=None, GEMINI_API_KEY="k", REPORT_REPAIR="all"))
    assert asked and payload["report_repair"]["tried"] >= 1
    assert payload["report"]["summary"] == "Evaluare rezonabilă."
    assert {"before": "Evaluare rezonabilă; creștere de 123,4% a ceva.", "after": "Evaluare rezonabilă."} in \
        payload["report_repair"]["changes"]

    default = builder.generate_analysis("AVGO", Settings(_env_file=None, GEMINI_API_KEY="k"))
    assert default["report_repair"] is None and len(asked) == 1


def test_wrong_signs_and_the_verdict_are_repaired_first_and_named_in_the_prompt():
    """WP-05: the red figures come from verify_text (no HTML parsed back); a wrong sign is a dealbreaker."""
    from app.services.analysis.verify import VerifyContext

    context = VerifyContext.from_payload(
        {"verified_data": {"profitability_and_health": {"revenue_growth_yoy_pct": -15.2}}}).as_tuple()
    report = {"verdict": {"valuation": {"rating": "fair", "reason": "Fair, P/E 99.9."}},
              "summary": "Strong year, made-up 123.4 figure.",
              "fundamentals": [{"text": "Backlog of 88 billion."}, {"text": "Revenue grew +15.2% last year."}]}
    items = repair.red_sentences(report, context)
    assert [i["path"] for i in items] == [("verdict", "valuation", "reason"), ("fundamentals", 1, "text"),
                                         ("summary",), ("fundamentals", 0, "text")]
    assert items[1]["wrong_sign"] == ["+15.2%"] and items[1]["red"] == []
    prompt = repair.build_prompt(items, [], {}, "en")
    assert "wrong sign: +15.2%" in prompt and "unverified: 99.9" in prompt
