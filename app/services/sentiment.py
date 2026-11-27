"""Sentimentul mențiunilor Reddit față de un ticker.

Două metode (SENTIMENT_MODEL în .env):
- `vader`    — VADER + lexicon WSB: tonul cuvintelor („great", „tendies", „bagholder").
- `ensemble` — (implicit) media dintre VADER și FinTwitBERT. FinTwitBERT e un model mic
  (~440 MB, rulează local pe CPU), antrenat pe tweet-uri financiare. Clasifică poziția
  autorului (bullish/bearish), nu doar tonul: „am deschis short pe SOXX" sau
  „Time to exit TSLA?" ies negative, deși VADER le dă scor pozitiv sau neutru.

Testul din 2026-11-15 (95 de mențiuni etichetate manual, 63 valide) a dat:
- VADER singur: Spearman 0.36, 21/26 bullish și 4/7 bearish prinse.
- Media cu FinTwitBERT: Spearman 0.39, 23/26 bullish și 6/7 bearish prinse.
- FinBERT și FinSense (antrenate pe știri) au considerat neutră majoritatea textelor de pe Reddit.

Dacă torch/transformers lipsesc sau modelul nu se poate încărca, se folosește doar
VADER (cu un singur avertisment în log), fără să oprească procesarea.
"""

from __future__ import annotations

import logging
import os
import re
import threading
from collections import OrderedDict
from dataclasses import dataclass

from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

from app.services.ticker_extractor import split_sentences

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────────────────────
# Lexicon financiar WSB (2026-06)
#
# VADER nu înțelege limbajul specific subreddit-urilor de investiții:
# "tendies", "mooning", "bagholder", "guh" sunt invizibile pentru lexiconul de bază.
# Adăugăm un strat de termeni financiari cu valențe în scala VADER (-4..+4).
# Doar token-uri simple (VADER funcționează pe cuvinte, nu fraze) și doar termeni
# cu sens clar în context financiar, pentru a evita zgomotul.
#
# Dezactivare: WSB_LEXICON_ENABLED=false în .env
# ─────────────────────────────────────────────────────────────────────────────

WSB_LEXICON: dict[str, float] = {
    # Bullish / pozitiv
    "tendies": 2.6,
    "moon": 2.3,
    "mooning": 2.6,
    "rocket": 2.4,
    "stonks": 1.8,
    "hodl": 1.6,
    "hodling": 1.6,
    "brrr": 1.4,
    "undervalued": 2.0,
    "breakout": 1.7,
    "squeeze": 1.6,
    "moass": 2.2,
    "rally": 1.8,
    "rallying": 1.8,
    "upgrade": 1.9,
    "upgraded": 1.9,
    "gains": 1.9,
    "printing": 1.3,
    "bull": 1.5,
    "bullish": 2.4,
    "calls": 0.8,
    # Bearish / negativ
    "bagholder": -2.6,
    "bagholders": -2.6,
    "bagholding": -2.5,
    "guh": -2.8,
    "drilling": -2.2,
    "drilled": -2.2,
    "tanking": -2.4,
    "tanked": -2.4,
    "nuked": -2.6,
    "dump": -2.0,
    "dumping": -2.2,
    "rugpull": -3.0,
    "overvalued": -2.0,
    "downgrade": -1.9,
    "downgraded": -1.9,
    "selloff": -2.0,
    "bankruptcy": -3.0,
    "dilution": -1.8,
    "halted": -1.5,
    "bear": -1.5,
    "bearish": -2.4,
    "puts": -0.8,
    "delisted": -2.8,
    "capitulation": -1.8,
}


def _wsb_enabled() -> bool:
    try:
        from app.core.config import get_settings

        return bool(get_settings().WSB_LEXICON_ENABLED)
    except Exception:
        return True


_analyzer = SentimentIntensityAnalyzer()
if _wsb_enabled():
    _analyzer.lexicon.update(WSB_LEXICON)


@dataclass(frozen=True)
class SentimentResult:
    compound: float
    label: str


def _label(compound: float) -> str:
    if compound >= 0.05:
        return "positive"
    if compound <= -0.05:
        return "negative"
    return "neutral"


def analyze_sentiment(text: str) -> SentimentResult:
    """Doar VADER (+ lexicon WSB), indiferent de SENTIMENT_MODEL."""
    scores = _analyzer.polarity_scores(text or "")
    compound = float(scores.get("compound", 0.0))
    return SentimentResult(compound=compound, label=_label(compound))


# ─────────────────────────────────────────────────────────────────────────────
# FinTwitBERT: poziția autorului (bullish / neutral / bearish), pe fraze
# ─────────────────────────────────────────────────────────────────────────────

SENTIMENT_BACKENDS = ("vader", "ensemble")
DEFAULT_HF_MODEL = "StephanAkkerman/FinTwitBERT-sentiment"
MAX_SENTENCES = 80        # postările DD lungi: primele 80 de fraze relevante ajung
MIN_SENTENCE_CHARS = 3
_BATCH = 64
_MAX_TOKENS = 128         # modelul e antrenat pe tweet-uri; frazele mai lungi se trunchiază
_CACHE_SIZE = 20_000      # aceeași frază apare la fiecare ticker din postare și la re-scorare


class StanceClassifier:
    """Model HF de clasificare bullish/bearish, încărcat leneș la prima folosire.

    `score()` întoarce p(bullish) − p(bearish) pe fiecare frază, în [-1, 1].
    """

    def __init__(self, model_id: str) -> None:
        self.model_id = model_id
        self._lock = threading.Lock()
        self._state = "new"  # new → ready | failed
        self._tokenizer = None
        self._model = None
        self._pos = self._neg = 0
        self._cache: OrderedDict[str, float] = OrderedDict()

    def available(self) -> bool:
        if self._state == "new":
            self._load()
        return self._state == "ready"

    def _load(self) -> None:
        with self._lock:
            if self._state != "new":
                return
            try:
                from transformers import AutoModelForSequenceClassification, AutoTokenizer
                import torch

                # jumătate din nuclee: serverul web și LM Studio rulează pe aceeași mașină
                torch.set_num_threads(max(1, (os.cpu_count() or 2) // 2))
                tokenizer = AutoTokenizer.from_pretrained(self.model_id)
                model = AutoModelForSequenceClassification.from_pretrained(self.model_id).eval()
                labels = {int(i): str(name).lower() for i, name in model.config.id2label.items()}
                self._pos = next(i for i, name in labels.items() if name in ("bullish", "positive"))
                self._neg = next(i for i, name in labels.items() if name in ("bearish", "negative"))
                self._tokenizer, self._model = tokenizer, model
                self._state = "ready"
                logger.info("Sentiment: %s încărcat (etichete %s)", self.model_id, labels)
            except Exception as exc:  # lipsă torch/transformers, fără rețea la prima descărcare etc.
                self._state = "failed"
                logger.warning("Sentiment: modelul %s nu s-a putut încărca (%s: %s) — se folosește doar VADER",
                               self.model_id, type(exc).__name__, exc)

    def score(self, sentences: list[str]) -> list[float]:
        if not self.available():
            raise RuntimeError(f"modelul {self.model_id} nu e disponibil")
        import torch

        with self._lock:
            missing = [s for s in dict.fromkeys(sentences) if s not in self._cache]
            with torch.inference_mode():
                for start in range(0, len(missing), _BATCH):
                    batch = missing[start:start + _BATCH]
                    enc = self._tokenizer(batch, padding=True, truncation=True,
                                          max_length=_MAX_TOKENS, return_tensors="pt")
                    probs = self._model(**enc).logits.softmax(-1)
                    for sentence, row in zip(batch, probs):
                        self._cache[sentence] = float(row[self._pos] - row[self._neg])
            result = [self._cache[s] for s in sentences]
            while len(self._cache) > _CACHE_SIZE:
                self._cache.popitem(last=False)
        return result


_classifiers: dict[str, StanceClassifier] = {}
_classifiers_lock = threading.Lock()


def _configured() -> tuple[str, str]:
    try:
        from app.core.config import get_settings

        settings = get_settings()
        backend = (settings.SENTIMENT_MODEL or "").strip().lower()
        if backend not in SENTIMENT_BACKENDS:
            logger.warning("SENTIMENT_MODEL=%r necunoscut — se folosește 'vader'", settings.SENTIMENT_MODEL)
            backend = "vader"
        return backend, (settings.SENTIMENT_HF_MODEL or DEFAULT_HF_MODEL).strip()
    except Exception:
        return "vader", DEFAULT_HF_MODEL


def active_classifier() -> StanceClassifier | None:
    """Clasificatorul folosit acum, sau None dacă metoda e `vader` ori modelul nu se poate încărca."""
    backend, model_id = _configured()
    if backend != "ensemble":
        return None
    with _classifiers_lock:
        clf = _classifiers.setdefault(model_id, StanceClassifier(model_id))
    return clf if clf.available() else None


def backend_name() -> str:
    """Pentru log-uri și rezultatele joburilor: ce metodă s-a folosit efectiv."""
    backend, model_id = _configured()
    if backend == "vader":
        return "vader"
    clf = _classifiers.get(model_id)
    if clf is None or clf._state == "new":
        return f"ensemble ({model_id}, neîncărcat încă)"
    return f"vader+{model_id.split('/')[-1]}" if clf._state == "ready" else "vader (model indisponibil)"


def _relevant(text: str, symbol: str, symbols_in_text: int) -> tuple[str, list[str]]:
    """(textul pentru VADER, frazele pentru model).

    Cu un singur ticker în text, întregul text exprimă teza → tot textul.
    Cu mai multe tickere (comparații, liste), doar frazele care îl menționează,
    ca „NVDA crushes it, INTC is dying" să nu dea același scor ambelor.
    """
    sentences = split_sentences(text)
    if symbols_in_text > 1:
        pattern = re.compile(rf"(?<![A-Za-z])\$?{re.escape(symbol)}(?![A-Za-z])", re.IGNORECASE)
        relevant = [s for s in sentences if pattern.search(s)]
        if relevant:
            text, sentences = " ".join(relevant), relevant
    cleaned = [s.strip() for s in sentences if len(s.strip()) >= MIN_SENTENCE_CHARS]
    return text, cleaned[:MAX_SENTENCES]


def sentiment_for_symbol(text: str, symbol: str, symbols_in_text: int) -> SentimentResult:
    """Sentimentul textului față de un anumit ticker, cu metoda din SENTIMENT_MODEL."""
    vader_text, sentences = _relevant(text or "", symbol, symbols_in_text)
    vader = analyze_sentiment(vader_text)
    clf = active_classifier()
    if clf is None or not sentences:
        return vader
    try:
        stance = clf.score(sentences)
    except Exception as exc:
        logger.warning("Sentiment: %s a eșuat (%s) — doar VADER pentru %s", clf.model_id, exc, symbol)
        return vader
    compound = round((vader.compound + sum(stance) / len(stance)) / 2, 4)
    return SentimentResult(compound=compound, label=_label(compound))


def score_batch(items: list[tuple[str, str, int]]) -> list[SentimentResult]:
    """sentiment_for_symbol() for many (text, symbol, symbols_in_text) at once (WP-03, F-12): the same scores, but
    every relevant sentence of the batch goes to the model in one call (each sentence once; the model batches 64 at a
    time), instead of one call per mention. Falls back to VADER for all when the model is missing or fails."""
    prepared = [_relevant(text or "", symbol, n) for text, symbol, n in items]
    vaders = [analyze_sentiment(vader_text) for vader_text, _sentences in prepared]
    clf = active_classifier() if items else None
    unique = list(dict.fromkeys(s for _text, sentences in prepared for s in sentences))
    if clf is None or not unique:
        return vaders
    try:
        scores = dict(zip(unique, clf.score(unique)))
    except Exception as exc:
        logger.warning("Sentiment: %s a eșuat (%s) — doar VADER pentru %s mențiuni", clf.model_id, exc, len(items))
        return vaders
    results = []
    for vader, (_text, sentences) in zip(vaders, prepared):
        if not sentences:
            results.append(vader)
            continue
        stance = [scores[s] for s in sentences]
        compound = round((vader.compound + sum(stance) / len(stance)) / 2, 4)
        results.append(SentimentResult(compound=compound, label=_label(compound)))
    return results
