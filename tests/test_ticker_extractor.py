import pytest
from app.services.ticker_extractor import extract_tickers


def _symbols(matches):
    return {m.symbol for m in matches}


def test_extract_dollar_and_exchange():
    text = "Buying $TSLA and (NASDAQ:AAPL) plus NYSE:IBM."
    matches = extract_tickers(text)
    symbols = _symbols(matches)
    assert {"TSLA", "AAPL", "IBM"}.issubset(symbols)


def test_extract_plain_symbols():
    text = "I like MSFT and GOOGL but not USA."
    matches = extract_tickers(text)
    symbols = _symbols(matches)
    assert "MSFT" in symbols
    assert "GOOGL" in symbols
    assert "USA" not in symbols


def test_exclusions_and_one_letter():
    text = "CEO said GDP and AI are up. $A $I should not match."
    matches = extract_tickers(text)
    symbols = _symbols(matches)
    assert "CEO" not in symbols
    assert "GDP" not in symbols
    assert "AI" not in symbols
    assert "A" not in symbols
    assert "I" not in symbols
