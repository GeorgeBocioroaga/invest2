"""The Gemini part of the runtime settings: API key profiles and model choices, stored in settings_kv.

Precedence: a per-request override → settings_kv (saved on /settings) → .env. runtime_settings.py re-exports every
public name, so the rest of the app keeps importing them from there.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.i18n import _
from app.db import kv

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
    from_env = {"id": ENV_KEY_ID, "label": _("Default (.env)"), "masked": mask_api_key(env_key),
                "configured": bool(env_key), "source": "env"}
    return [from_env, *({"id": item["id"], "label": item["label"], "masked": mask_api_key(item["key"]),
                         "configured": True, "source": "saved"} for item in _stored_gemini_keys(db))]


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


def save_gemini_settings(db: Session, *, active_key_id: str | None = None, model: str | None = None,
                         research_model: str | None = None) -> None:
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


def resolve_gemini_config(db: Session, settings: Settings, *, key_id: str | None = None,
                          model: str | None = None) -> GeminiConfig:
    """Resolves the active Gemini API key and models (per-request override → settings_kv → .env)."""
    stored_keys = {i["id"]: i for i in _stored_gemini_keys(db)}
    env_key = (settings.GEMINI_API_KEY or "").strip()

    chosen_id = (key_id or "").strip().lower()
    if not chosen_id:
        chosen_id = (kv.get_raw(db, KEY_GEMINI_ACTIVE_KEY) or "").strip().lower() or ENV_KEY_ID

    api_key, resolved_id, key_label = "", ENV_KEY_ID, _("Default (.env)")
    if chosen_id != ENV_KEY_ID and chosen_id in stored_keys:
        entry = stored_keys[chosen_id]
        api_key, resolved_id, key_label = entry["key"], entry["id"], entry["label"]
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

    return GeminiConfig(api_key=api_key, key_id=resolved_id, key_label=key_label, model=resolved_model,
                        research_model=resolved_research)


def apply_gemini_override(settings: Settings, cfg: GeminiConfig) -> Settings:
    """Returns a copy of `settings` with the resolved Gemini API key and models applied."""
    return settings.model_copy(update={"GEMINI_API_KEY": cfg.api_key, "GEMINI_MODEL": cfg.model,
                                       "GEMINI_RESEARCH_MODEL": cfg.research_model})
