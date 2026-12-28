"""Setări modificabile din UI — o singură sursă de adevăr.

Ordinea de precedență: `settings_kv` (salvat din /settings) → `.env` → valori implicite.
Toate citirile/scrierile setărilor runtime trec prin acest modul, ca pagina de
setări și serviciile (ranking, ingest) să folosească exact aceleași chei.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.i18n import _
from app.db import kv
from app.db.models import SubredditConfig
from app.services.gemini_settings import (  # noqa: F401 - re-exported (routes, pipeline, tests)
    ENV_KEY_ID,
    GEMINI_MODEL_CHOICES,
    KEY_GEMINI_ACTIVE_KEY,
    KEY_GEMINI_KEYS,
    KEY_GEMINI_MODEL,
    KEY_GEMINI_RESEARCH_MODEL,
    GeminiConfig,
    add_gemini_key,
    apply_gemini_override,
    delete_gemini_key,
    gemini_model_choices,
    list_gemini_keys,
    mask_api_key,
    resolve_gemini_config,
    save_gemini_settings,
    validate_model_id,
)

KEY_WEIGHT_TREND = "score.weight.trend"
KEY_WEIGHT_SENTIMENT = "score.weight.sentiment"
KEY_WEIGHT_FUTURE = "score.weight.fundamental"  # nume istoric, păstrat pentru compatibilitate
KEY_WEIGHT_MOMENTUM = "score.weight.momentum"
KEY_WEIGHT_REVISIONS = "score.weight.revisions"
KEY_WEIGHT_QUALITY = "score.weight.quality"
KEY_WEIGHT_INSIDER = "score.weight.insider"
KEY_LOW_MENTIONS_THRESHOLD = "score.low_mentions_threshold"
KEY_PENALTY_LOW_MENTIONS = "score.penalty.low_mentions"
KEY_MICROCAP_THRESHOLD = "score.microcap_threshold"
KEY_PENALTY_MICROCAP = "score.penalty.microcap"
KEY_MICROCAP_ENABLED = "score.microcap_penalty_enabled"
KEY_PENALTY_LOW_DATA = "score.penalty.low_data"
KEY_LOW_DATA_ENABLED = "score.low_data_penalty_enabled"
KEY_QUALITY_WEIGHTING = "score.quality_weighting_enabled"
KEY_REDDIT_SORTS = "reddit.sorts"

# The score v2 mix (WP-08) that the button on /settings saves; keywords of save_scoring_weights()
RECOMMENDED_WEIGHTS = {"future": 0.30, "revisions": 0.25, "quality": 0.20, "momentum": 0.25, "insider": 0.0,
                       "sentiment": 0.0, "trend": 0.0}

KEY_REDDIT_MODE = "reddit.mode"

REDDIT_MODES = ("arctic", "oauth", "public_json", "rss")

VALID_SORTS = ("hot", "new", "top", "rising")
_TRUE = {"1", "true", "yes", "y", "on"}


def _float(db: Session, key: str, default: float) -> float:
    raw = kv.get_raw(db, key)
    if raw is None:
        return float(default)
    try:
        value = float(raw)
    except ValueError:
        return float(default)
    return value if math.isfinite(value) else float(default)


def _bool(db: Session, key: str, default: bool) -> bool:
    raw = kv.get_raw(db, key)
    if raw is None:
        return bool(default)
    return raw.strip().lower() in _TRUE


@dataclass(frozen=True)
class ScoringConfig:
    weight_trend: float
    weight_sentiment: float
    weight_future: float
    weight_momentum: float
    low_mentions_threshold: int
    penalty_low_mentions: float
    microcap_threshold: float
    penalty_microcap: float
    microcap_enabled: bool
    penalty_low_data: float
    low_data_enabled: bool
    quality_weighting_enabled: bool
    # {subreddit in lower case: weight >= 0} from /settings; None = read them when scoring
    subreddit_weights: Mapping[str, float] | None = None
    weight_revisions: float = 0.0
    weight_quality: float = 0.0
    weight_insider: float = 0.0

    @property
    def weights(self) -> dict[str, float]:
        return {"trend": self.weight_trend, "sentiment": self.weight_sentiment, "future": self.weight_future,
                "revisions": self.weight_revisions, "quality": self.weight_quality,
                "momentum": self.weight_momentum, "insider": self.weight_insider}


def load_scoring_config(db: Session, settings: Settings) -> ScoringConfig:
    # weights saved on /settings before the v2 factors existed are the user's whole mix: a factor they did not have
    # counts 0, otherwise its default would quietly change the mix (0.5 / 0.5 → a sum of 1.45)
    saved_before_v2 = kv.get_raw(db, KEY_WEIGHT_FUTURE) is not None and kv.get_raw(db, KEY_WEIGHT_REVISIONS) is None

    def v2_default(value: float) -> float:
        return 0.0 if saved_before_v2 else value

    return ScoringConfig(
        weight_trend=_float(db, KEY_WEIGHT_TREND, settings.SCORE_WEIGHT_TREND),
        weight_sentiment=_float(db, KEY_WEIGHT_SENTIMENT, settings.SCORE_WEIGHT_SENTIMENT),
        weight_future=_float(db, KEY_WEIGHT_FUTURE, settings.SCORE_WEIGHT_FUNDAMENTAL),
        weight_momentum=_float(db, KEY_WEIGHT_MOMENTUM, settings.SCORE_WEIGHT_MOMENTUM),
        low_mentions_threshold=max(1, int(_float(db, KEY_LOW_MENTIONS_THRESHOLD, settings.LOW_MENTIONS_THRESHOLD))),
        penalty_low_mentions=_float(db, KEY_PENALTY_LOW_MENTIONS, settings.PENALTY_LOW_MENTIONS),
        microcap_threshold=_float(db, KEY_MICROCAP_THRESHOLD, settings.MICROCAP_THRESHOLD),
        penalty_microcap=_float(db, KEY_PENALTY_MICROCAP, settings.PENALTY_MICROCAP),
        microcap_enabled=_bool(db, KEY_MICROCAP_ENABLED, settings.MICROCAP_PENALTY_ENABLED),
        penalty_low_data=_float(db, KEY_PENALTY_LOW_DATA, settings.PENALTY_LOW_DATA),
        low_data_enabled=_bool(db, KEY_LOW_DATA_ENABLED, settings.LOW_DATA_PENALTY_ENABLED),
        quality_weighting_enabled=_bool(db, KEY_QUALITY_WEIGHTING, True),
        subreddit_weights=subreddit_weights(db),
        weight_revisions=_float(db, KEY_WEIGHT_REVISIONS, v2_default(settings.SCORE_WEIGHT_REVISIONS)),
        weight_quality=_float(db, KEY_WEIGHT_QUALITY, v2_default(settings.SCORE_WEIGHT_QUALITY)),
        weight_insider=_float(db, KEY_WEIGHT_INSIDER, v2_default(settings.SCORE_WEIGHT_INSIDER)),
    )


def subreddit_weights(db: Session) -> dict[str, float]:
    """The weight of each configured subreddit (lower-case name → weight, never negative), edited on /settings.
    A subreddit missing here counts 1.0."""
    weights: dict[str, float] = {}
    for name, weight in db.execute(select(SubredditConfig.subreddit, SubredditConfig.weight)).all():
        try:
            value = float(weight) if weight is not None else 1.0
        except (TypeError, ValueError):
            value = 1.0
        weights[str(name).lower()] = max(0.0, value) if value == value else 1.0  # NaN → 1.0
    return weights


def save_scoring_weights(db: Session, trend: float, sentiment: float, future: float, momentum: float = 0.0,
                         revisions: float = 0.0, quality: float = 0.0, insider: float = 0.0) -> None:
    """Saves the seven weights. All are checked before any is written, so a refused form changes nothing."""
    values = {KEY_WEIGHT_TREND: trend, KEY_WEIGHT_SENTIMENT: sentiment, KEY_WEIGHT_FUTURE: future,
              KEY_WEIGHT_MOMENTUM: momentum, KEY_WEIGHT_REVISIONS: revisions, KEY_WEIGHT_QUALITY: quality,
              KEY_WEIGHT_INSIDER: insider}
    for value in values.values():
        if not math.isfinite(value):  # JSON accepts NaN and Infinity
            raise ValueError(_("Weights must be numbers"))
        if value < 0:
            raise ValueError(_("Weights cannot be negative"))
    for key, value in values.items():
        kv.set_raw(db, key, str(float(value)))


def save_microcap_threshold(db: Session, value: float) -> None:
    if value < 0:
        raise ValueError(_("The microcap threshold cannot be negative"))
    kv.set_raw(db, KEY_MICROCAP_THRESHOLD, str(float(value)))


def parse_sorts(value: str | list | None) -> list[str]:
    if value is None:
        return []
    items = value if isinstance(value, list) else str(value).split(",")
    sorts: list[str] = []
    for item in items:
        name = str(item).strip().lower()
        if name in VALID_SORTS and name not in sorts:
            sorts.append(name)
    return sorts


def get_reddit_sorts(db: Session, settings: Settings) -> list[str]:
    stored = kv.get_json(db, KEY_REDDIT_SORTS)
    if stored is None:
        stored = kv.get_raw(db, KEY_REDDIT_SORTS)
    return parse_sorts(stored) or parse_sorts(settings.REDDIT_LISTING) or ["hot"]


def save_reddit_sorts(db: Session, sorts: list[str]) -> None:
    clean = parse_sorts(sorts)
    if not clean:
        raise ValueError(_("Valid sorts: %(sorts)s", sorts=", ".join(VALID_SORTS)))
    kv.set_raw(db, KEY_REDDIT_SORTS, ",".join(clean))


# ── Subreddits (tabela subreddit_configs) ────────────────────────────────────

def ensure_subreddits_seeded(db: Session, settings: Settings) -> None:
    """Adaugă în subreddit_configs subreddit-urile din SUBREDDITS (.env) care lipsesc.

    Cele existente nu se modifică — dacă le-ai dezactivat din UI, rămân dezactivate.
    """
    existing = {c.subreddit.lower() for c in db.execute(select(SubredditConfig)).scalars().all()}
    for name in settings.subreddits_list:
        if name.lower() not in existing:
            db.add(SubredditConfig(subreddit=name, enabled=True, weight=1.0))
            existing.add(name.lower())


def list_subreddits(db: Session) -> list[SubredditConfig]:
    return list(db.execute(select(SubredditConfig).order_by(SubredditConfig.subreddit)).scalars().all())


def get_active_subreddits(db: Session, settings: Settings) -> list[str]:
    ensure_subreddits_seeded(db, settings)
    db.flush()
    active = [c.subreddit for c in list_subreddits(db) if c.enabled]
    # Deduplicare case-insensitive (ex. valueinvesting / ValueInvesting)
    seen: set[str] = set()
    result: list[str] = []
    for name in active:
        if name.lower() not in seen:
            seen.add(name.lower())
            result.append(name)
    return result


def save_subreddits(db: Session, items: list[dict]) -> None:
    """Sincronizează subreddit_configs cu lista din UI; cele lipsă devin disabled."""
    existing = {c.subreddit.lower(): c for c in list_subreddits(db)}
    incoming: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError(_("Each subreddit must be a JSON object"))
        name = str(item.get("subreddit", "")).strip().removeprefix("r/")
        if not name:
            continue
        key = name.lower()
        if key in incoming:
            continue
        incoming.add(key)
        enabled = bool(item.get("enabled", True))
        weight = float(item.get("weight", 1.0))
        if key in existing:
            existing[key].enabled = enabled
            existing[key].weight = weight
        else:
            db.add(SubredditConfig(subreddit=name, enabled=enabled, weight=weight))
    for key, obj in existing.items():
        if key not in incoming:
            obj.enabled = False


def get_reddit_mode(db: Session, settings: Settings) -> str:
    """The Reddit source: the one chosen on /settings, otherwise REDDIT_MODE from .env (auto = OAuth or Arctic Shift).
    OAuth without credentials falls back to Arctic Shift."""
    chosen = (kv.get_raw(db, KEY_REDDIT_MODE) or "").strip().lower()
    if chosen not in REDDIT_MODES:
        return settings.effective_reddit_mode
    if chosen == "oauth" and not settings.reddit_oauth_configured:
        return "arctic"
    return chosen


def save_reddit_mode(db: Session, mode: str) -> None:
    mode = (mode or "").strip().lower()
    if mode not in REDDIT_MODES:
        raise ValueError(_("Unknown Reddit source"))
    kv.set_raw(db, KEY_REDDIT_MODE, mode)
    db.flush()
