"""Acțiunile analiștilor (price target-uri cu dată și firmă), consens, tendința recomandărilor, graficul."""

from datetime import datetime, timezone

import pandas as pd
import pytest

from app.services.analysis.analysts import build_analyst_view, parse_actions, parse_recommendation_trend
from app.web.charts import render_target_chart

NOW = datetime(2026, 11, 14, 12, 0, tzinfo=timezone.utc)

UPGRADES = pd.DataFrame(
    {
        "Firm": ["Rothschild & Co", "DA Davidson", "Tigress Financial", "DA Davidson", "Old Firm"],
        "ToGrade": ["Neutral", "Buy", "Buy", "Neutral", "Buy"],
        "FromGrade": ["Buy", "Neutral", "", "Neutral", "Buy"],
        "Action": ["down", "up", "init", "main", "main"],
        "priceTargetAction": ["Lowers", "Raises", "Announces", "Lowers", "Maintains"],
        "currentPriceTarget": [398.0, 400.0, 600.0, 350.0, 300.0],
        "priorPriceTarget": [595.0, 350.0, 0.0, 400.0, 300.0],
    },
    index=pd.DatetimeIndex([pd.Timestamp("2026-11-13 13:05:40"), pd.Timestamp("2026-10-27 12:54:49"),
                            pd.Timestamp("2026-10-22 13:14:59"), pd.Timestamp("2026-09-04 15:29:30"),
                            pd.Timestamp("2025-01-10 10:00:00")], name="GradeDate"),
)
TREND = pd.DataFrame({"period": ["0m", "-1m"], "strongBuy": [8, 8], "buy": [40, 41], "hold": [3, 2],
                      "sell": [0, 0], "strongSell": [0, 0]})
TARGETS = {"current": 347.01, "high": 660.0, "low": 398.47, "mean": 529.24, "median": 530.0}


def test_parse_actions_fields():
    actions = parse_actions(UPGRADES, current_price=347.0)
    first = actions[0]
    assert first["day"] == "2026-11-13" and first["date"].startswith("2026-11-13T13:05:40")
    assert first["firm"] == "Rothschild & Co" and first["action_label"] == "Downgrade"
    assert (first["from_grade"], first["to_grade"]) == ("Buy", "Neutral")
    assert (first["prior_target"], first["target"]) == (595.0, 398.0)
    assert first["target_change_pct"] == pytest.approx(-33.11, abs=0.01)
    assert first["upside_pct"] == pytest.approx(14.70, abs=0.01)
    initiation = actions[2]
    assert initiation["prior_target"] is None and initiation["target_change_pct"] is None  # 0 = fără țintă anterioară


def test_view_summary_and_latest_target_per_firm():
    view = build_analyst_view(UPGRADES, TREND, TARGETS, 347.0, 47, now=NOW)
    counts = view["summary"]["counts"]
    # ultimele 90 de zile (de la 16 aug.): 13 nov, 27 oct, 22 oct, 4 sep
    assert counts == {"raises": 1, "lowers": 2, "upgrades": 1, "downgrades": 1, "initiations": 1, "total": 4}
    latest_12m = view["summary"]["latest_per_firm_12m"]
    assert latest_12m["count"] == 3            # DA Davidson numărat o singură dată (ultima țintă: 400)
    assert latest_12m["mean"] == pytest.approx((398 + 400 + 600) / 3, abs=0.01)
    assert len(view["actions"]) == 4           # acțiunea din 2025 e mai veche de 12 luni
    assert view["total_history"] == 5
    assert view["consensus"]["upside_mean_pct"] == pytest.approx(52.51, abs=0.01)
    assert view["consensus"]["analysts"] == 47


def test_recommendation_trend():
    trend = parse_recommendation_trend(TREND)
    assert trend[0]["label"] == "current month" and trend[0]["total"] == 51
    assert trend[0]["buy_pct"] == pytest.approx(94.1)
    assert trend[0]["score"] == pytest.approx((8 * 1 + 40 * 2 + 3 * 3) / 51, abs=0.01)


def test_empty_inputs():
    view = build_analyst_view(None, None, None, None, None, now=NOW)
    assert view["actions"] == [] and view["recommendation_trend"] == [] and view["summary"]["last_action"] is None


def test_target_chart_svg(romanian):
    view = build_analyst_view(UPGRADES, TREND, TARGETS, 347.0, 47, now=NOW)
    history = {"dates": ["2025-11-14", "2026-05-14", "2026-11-13"], "prices": [380.0, 410.0, 347.0]}
    svg = str(render_target_chart(history, view["actions"], view["consensus"]))
    assert svg.startswith("<svg") and "<polyline" in svg
    assert "2026-11-13 · Rothschild &amp; Co · Downgrade Buy → Neutral · țintă $595.00 → $398.00" in svg
    assert "consens $529.24" in svg
    assert "Nu există date" in str(render_target_chart(None, [], None))
