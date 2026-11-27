"""Setări modificabile din UI — o singură sursă de adevăr.

Ordinea de precedență: `settings_kv` (salvat din /settings) → `.env` → valori implicite.
Toate citirile/scrierile setărilor runtime trec prin acest modul, ca pagina de
setări și serviciile (ranking, ingest) să folosească exact aceleași chei.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.i18n import _
from app.db import kv
from app.db.models import SubredditConfig

KEY_WEIGHT_TREND = "score.weight.trend"
KEY_WEIGHT_SENTIMENT = "score.weight.sentiment"
KEY_WEIGHT_FUTURE = "score.weight.fundamental"  # nume istoric, păstrat pentru compatibilitate
KEY_WEIGHT_MOMENTUM = "score.weight.momentum"
KEY_LOW_MENTIONS_THRESHOLD = "score.low_mentions_threshold"
KEY_PENALTY_LOW_MENTIONS = "score.penalty.low_mentions"
KEY_MICROCAP_THRESHOLD = "score.microcap_threshold"
KEY_PENALTY_MICROCAP = "score.penalty.microcap"
KEY_MICROCAP_ENABLED = "score.microcap_penalty_enabled"
KEY_PENALTY_LOW_DATA = "score.penalty.low_data"
KEY_LOW_DATA_ENABLED = "score.low_data_penalty_enabled"
KEY_QUALITY_WEIGHTING = "score.quality_weighting_enabled"
KEY_REDDIT_SORTS = "reddit.sorts"
KEY_REDDIT_MODE = "reddit.mode"

KEY_GEMINI_KEYS = "ai.gemini_keys"
KEY_GEMINI_ACTIVE_KEY = "ai.gemini_active_key"
KEY_GEMINI_MODEL = "ai.gemini_model"
KEY_GEMINI_RESEARCH_MODEL = "ai.gemini_research_model"
ENV_KEY_ID = "env"

_MODEL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
_KEY_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")

# Curated defaults shown offline; /settings can also refresh the live list directly from Google's API.
GEMINI_MODEL_CHOICES: tuple[dict[str, str], ...] = (
    {"id": "gemini-4-hydrogen", "name": "Gemini 4 Hydrogen"},
    {"id": "gemini-3.8-flash", "name": "Gemini 3.8 Flash"},
    {"id": "gemini-3.5-flash", "name": "Gemini 3.5 Flash"},
    {"id": "gemini-3.5-flash-lite", "name": "Gemini 3.5 Flash Lite"},
    {"id": "gemini-4-neon", "name": "Gemini 4 Neon"},
    {"id": "gemini-4-carbon", "name": "Gemini 4 Carbon"},
    {"id": "gemini-4-argon", "name": "Gemini 4 Argon"},
    {"id": "gemini-3.1-pro-preview", "name": "Gemini 3.1 Pro Preview"},
    {"id": "gemini-pro-latest", "name": "Gemini Pro Latest"},
    {"id": "gemini-flash-latest", "name": "Gemini Flash Latest"},
)

REDDIT_MODES = ("arctic", "oauth", "public_json", "rss")

VALID_SORTS = ("hot", "new", "top", "rising")
_TRUE = {"1", "true", "yes", "y", "on"}


def _float(db: Session, key: str, default: float) -> float:
    raw = kv.get_raw(db, key)
    if raw is None:
        return float(default)
    try:
        return float(raw)
    except ValueError:
        return float(default)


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

    @property
    def weights(self) -> dict[str, float]:
        return {"trend": self.weight_trend, "sentiment": self.weight_sentiment, "future": self.weight_future,
                "momentum": self.weight_momentum}


def load_scoring_config(db: Session, settings: Settings) -> ScoringConfig:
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


def save_scoring_weights(db: Session, trend: float, sentiment: float, future: float, momentum: float = 0.0) -> None:
    for key, value in ((KEY_WEIGHT_TREND, trend), (KEY_WEIGHT_SENTIMENT, sentiment), (KEY_WEIGHT_FUTURE, future),
                       (KEY_WEIGHT_MOMENTUM, momentum)):
        if value < 0:
            raise ValueError(_("Weights cannot be negative"))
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


# ── Gemini AI (API key profiles + model choices, stored in settings_kv) ──────

@dataclass(frozen=True)
class GeminiConfig:
    api_key: str
    key_id: str
    key_label: str
    model: str
    research_model: str

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    @property
    def effective_analysis_model(self) -> str:
        return self.research_model or self.model


def mask_api_key(key: str) -> str:
    clean = (key or "").strip()
    if not clean:
        return ""
    if len(clean) <= 10:
        return "***"
    return f"{clean[:6]}…{clean[-4:]}"


def validate_model_id(value: str | None) -> str:
    clean = (value or "").strip()
    if not clean:
        return ""
    if not _MODEL_ID_RE.match(clean):
        raise ValueError(_("Invalid Gemini model name"))
    return clean


def _stored_gemini_keys(db: Session) -> list[dict[str, str]]:
    raw = kv.get_json(db, KEY_GEMINI_KEYS, default=[])
    if not isinstance(raw, list):
        return []
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        kid = str(entry.get("id") or "").strip().lower()
        key = str(entry.get("key") or "").strip()
        label = str(entry.get("label") or kid).strip()
        if not kid or kid == ENV_KEY_ID or not key or kid in seen:
            continue
        seen.add(kid)
        items.append({"id": kid, "label": label[:50], "key": key})
    return items


def list_gemini_keys(db: Session, settings: Settings) -> list[dict[str, Any]]:
    """Safe key list for the UI (keys are always masked, never returned in raw form)."""
    env_key = (settings.GEMINI_API_KEY or "").strip()
    entries: list[dict[str, Any]] = [{
        "id": ENV_KEY_ID,
        "label": _("Default (.env)"),
        "masked": mask_api_key(env_key),
        "configured": bool(env_key),
        "source": "env",
    }]
    for item in _stored_gemini_keys(db):
        entries.append({
            "id": item["id"],
            "label": item["label"],
            "masked": mask_api_key(item["key"]),
            "configured": True,
            "source": "saved",
        })
    return entries


def _slug_key_id(label: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")[:28] or "key"
    if base == ENV_KEY_ID:
        base = "key"
    candidate = base
    n = 2
    while candidate in taken or not _KEY_ID_RE.match(candidate):
        candidate = f"{base}-{n}"
        n += 1
    return candidate


def add_gemini_key(db: Session, label: str, api_key: str, *, activate: bool = True) -> dict[str, Any]:
    clean_label = (label or "").strip()[:50]
    clean_key = (api_key or "").strip()
    if not clean_label:
        raise ValueError(_("API key label is required"))
    if not clean_key or any(ch.isspace() for ch in clean_key):
        raise ValueError(_("API key cannot be empty or contain spaces"))
    items = _stored_gemini_keys(db)
    taken = {ENV_KEY_ID, *(i["id"] for i in items)}
    kid = _slug_key_id(clean_label, taken)
    items.append({"id": kid, "label": clean_label, "key": clean_key})
    kv.set_json(db, KEY_GEMINI_KEYS, items)
    if activate:
        kv.set_raw(db, KEY_GEMINI_ACTIVE_KEY, kid)
    db.flush()
    return {"id": kid, "label": clean_label, "masked": mask_api_key(clean_key), "configured": True, "source": "saved"}


def delete_gemini_key(db: Session, key_id: str) -> bool:
    kid = (key_id or "").strip().lower()
    if not kid or kid == ENV_KEY_ID:
        return False
    items = _stored_gemini_keys(db)
    kept = [i for i in items if i["id"] != kid]
    if len(kept) == len(items):
        return False
    kv.set_json(db, KEY_GEMINI_KEYS, kept)
    if (kv.get_raw(db, KEY_GEMINI_ACTIVE_KEY) or "").strip().lower() == kid:
        kv.set_raw(db, KEY_GEMINI_ACTIVE_KEY, ENV_KEY_ID)
    db.flush()
    return True


def save_gemini_settings(
    db: Session,
    *,
    active_key_id: str | None = None,
    model: str | None = None,
    research_model: str | None = None,
) -> None:
    if active_key_id is not None:
        kid = active_key_id.strip().lower() or ENV_KEY_ID
        valid_ids = {ENV_KEY_ID, *(i["id"] for i in _stored_gemini_keys(db))}
        if kid not in valid_ids:
            raise ValueError(_("Unknown Gemini API key profile"))
        kv.set_raw(db, KEY_GEMINI_ACTIVE_KEY, kid)
    if model is not None:
        kv.set_raw(db, KEY_GEMINI_MODEL, validate_model_id(model))
    if research_model is not None:
        kv.set_raw(db, KEY_GEMINI_RESEARCH_MODEL, validate_model_id(research_model))
    db.flush()


def gemini_model_choices(current_models: tuple[str, ...] = ()) -> list[dict[str, str]]:
    """Curated Gemini model list plus any custom model currently configured."""
    items = [dict(m) for m in GEMINI_MODEL_CHOICES]
    seen = {m["id"] for m in items}
    for model_id in current_models:
        clean = (model_id or "").strip()
        if clean and clean not in seen:
            items.insert(0, {"id": clean, "name": clean})
            seen.add(clean)
    return items


def resolve_gemini_config(
    db: Session,
    settings: Settings,
    *,
    key_id: str | None = None,
    model: str | None = None,
) -> GeminiConfig:
    """Resolves the active Gemini API key and models (per-request override → settings_kv → .env)."""
    stored_keys = {i["id"]: i for i in _stored_gemini_keys(db)}
    env_key = (settings.GEMINI_API_KEY or "").strip()

    chosen_id = (key_id or "").strip().lower()
    if not chosen_id:
        chosen_id = (kv.get_raw(db, KEY_GEMINI_ACTIVE_KEY) or "").strip().lower() or ENV_KEY_ID

    api_key = ""
    key_label = _("Default (.env)")
    resolved_id = ENV_KEY_ID
    if chosen_id != ENV_KEY_ID and chosen_id in stored_keys:
        entry = stored_keys[chosen_id]
        api_key, resolved_id, key_label = entry["key"], entry["id"], entry["label"]
    elif chosen_id == ENV_KEY_ID and env_key:
        api_key, resolved_id, key_label = env_key, ENV_KEY_ID, _("Default (.env)")
    elif env_key:
        api_key, resolved_id, key_label = env_key, ENV_KEY_ID, _("Default (.env)")
    elif stored_keys:
        first = next(iter(stored_keys.values()))
        api_key, resolved_id, key_label = first["key"], first["id"], first["label"]

    raw_model = (kv.get_raw(db, KEY_GEMINI_MODEL) or "").strip()
    raw_research = kv.get_raw(db, KEY_GEMINI_RESEARCH_MODEL)
    resolved_model = raw_model if raw_model and _MODEL_ID_RE.match(raw_model) else settings.GEMINI_MODEL
    if raw_research is not None:
        clean_res = raw_research.strip()
        resolved_research = clean_res if clean_res and _MODEL_ID_RE.match(clean_res) else ""
    else:
        resolved_research = settings.GEMINI_RESEARCH_MODEL

    override_model = (model or "").strip()
    if override_model and _MODEL_ID_RE.match(override_model):
        resolved_research = override_model

    return GeminiConfig(
        api_key=api_key,
        key_id=resolved_id,
        key_label=key_label,
        model=resolved_model,
        research_model=resolved_research,
    )


def apply_gemini_override(settings: Settings, cfg: GeminiConfig) -> Settings:
    """Returns a copy of `settings` with the resolved Gemini API key and models applied."""
    return settings.model_copy(update={
        "GEMINI_API_KEY": cfg.api_key,
        "GEMINI_MODEL": cfg.model,
        "GEMINI_RESEARCH_MODEL": cfg.research_model,
    })
