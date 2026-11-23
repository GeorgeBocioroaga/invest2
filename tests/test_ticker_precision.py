"""TKR-03: the extraction rules on the hand-labelled mentions (eval/ticker_precision.jsonl) and the cases found there."""

import pytest

from app.services import ticker_precision as tp
from app.services.ticker_extractor import extract_tickers


def _symbols(text):
    return [m.symbol for m in extract_tickers(text)]


def test_labelled_set_precision_and_no_real_ticker_lost():
    header, rows = tp.load()
    assert len(rows) == 200 and header["_population"]["plain"] > 1000
    result = tp.evaluate(rows, header["_population"])
    assert result["before"] >= tp.TARGET  # the app's mentions as labelled (94.6% on 23.11)
    assert result["now"] >= tp.TARGET and result["now"] >= result["before"]
    assert result["lost_true"] == []  # a rule change must not drop a labelled real ticker


@pytest.mark.parametrize("text, expected", [
    ("I like $NVDA's earnings", ["NVDA"]),  # possessive kept
    ("$py'd with my lil sleepy eye", []),  # contraction: a word
    ("watching $JBH.AX and $WES.AX", []),  # foreign listings, not the US tickers
    ("RRU.DE (Rolls-Royce) and BRK.B", ["BRK.B"]),  # share class kept
    ("it broke the 200-day MA today", []),
    ("MA beat earnings and Visa too", ["MA"]),
    ("LENNAR CORP CL A rose", []),
    ("eschewing SBC helps margins", []),
    ("SPY/ES 7650 target", ["SPY"]),
    ("$GOOGL, BYD, Tencent, CATL", ["GOOGL"]),
    ("having a goal of $xxx per year", []),
])
def test_cases_from_the_labelled_set(text, expected):
    assert sorted(_symbols(text)) == sorted(expected)
