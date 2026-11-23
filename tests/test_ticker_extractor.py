from app.services.sentiment import sentiment_for_symbol
from app.services.ticker_extractor import extract_tickers


def _symbols(matches):
    return {m.symbol for m in matches}


def _kinds(matches):
    return {m.symbol: m.kind for m in matches}


def test_extract_dollar_and_exchange():
    symbols = _symbols(extract_tickers("Buying $TSLA and (NASDAQ:AAPL) plus NYSE:IBM."))
    assert {"TSLA", "AAPL", "IBM"}.issubset(symbols)
    assert "NYSE" not in symbols and "NASDAQ" not in symbols


def test_extract_plain_symbols():
    symbols = _symbols(extract_tickers("I like MSFT and GOOGL but not USA."))
    assert {"MSFT", "GOOGL"}.issubset(symbols)
    assert "USA" not in symbols


def test_exclusions_and_one_letter():
    symbols = _symbols(extract_tickers("CEO said GDP and AI are up. $A $I should not match."))
    assert not symbols & {"CEO", "GDP", "AI", "A", "I"}


def test_lowercase_and_single_letter_cashtags():
    kinds = _kinds(extract_tickers("Loaded $f and $tsla calls"))
    assert kinds == {"F": "cashtag", "TSLA": "cashtag"}


def test_ambiguous_words_need_cashtag():
    assert _symbols(extract_tickers("NOW is the time, ALL in, NOT selling. My IRA and EV thesis")) == set()
    assert "NOW" in _symbols(extract_tickers("$NOW beat earnings"))


def test_shouting_sentences_are_low_confidence():
    kinds = _kinds(extract_tickers("WHY I AM BUYING MORE NVDA TODAY"))
    assert kinds.get("NVDA") == "shout"
    assert _kinds(extract_tickers("Why I am buying more NVDA today"))["NVDA"] == "plain"


def test_crypto_cashtags_ignored():
    assert _symbols(extract_tickers("$BTC to 100k, hedging with $SPY puts")) == {"SPY"}


def test_sentiment_per_symbol_in_comparisons():
    text = "NVDA is crushing it, amazing growth. INTC is a terrible disaster, awful guidance."
    assert sentiment_for_symbol(text, "NVDA", 2).compound > 0.3
    assert sentiment_for_symbol(text, "INTC", 2).compound < -0.3
    # cu un singur ticker se folosește tot textul
    assert sentiment_for_symbol(text, "NVDA", 1).compound == sentiment_for_symbol(text, "INTC", 1).compound
