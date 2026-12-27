"""Per-brand settings from config/brands.json, validated before the agent uses them."""
from __future__ import annotations

import json
import string

from .config import ROOT
from .copy import T
from .nlu import PROMISE
from .security import logger

ACTIONS = {"reattempt", "address", "prepaid", "rto"}
TONES = {"friendly", "formal"}
KEYS = {"allowed_actions", "languages", "tone", "wording"}
WORDING = {"signoff"}
PATH = ROOT / "config" / "brands.json"
# A formal tone changes only the salutation; facts and instructions stay identical.
FORMAL = {"en": ("Hello {name}", "Dear {name}"), "hinglish": ("Namaste {name}", "Aadarniya {name}"),
          "hi": ("नमस्ते {name}", "आदरणीय {name}"), "ta": ("வணக்கம் {name}", "அன்புள்ள {name}")}


class ConfigError(ValueError):
    pass


def validate(cfg: dict, label: str) -> dict:
    if not isinstance(cfg, dict) or set(cfg) - KEYS:
        raise ConfigError(f"{label}: unknown or malformed settings")
    for key, allowed in (("allowed_actions", ACTIONS), ("languages", set(T))):
        value = cfg.get(key)
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value) or set(value) - allowed:
            raise ConfigError(f"{label}: invalid {key}")
    if not cfg["languages"]:
        raise ConfigError(f"{label}: languages must not be empty")
    if cfg.get("tone") not in TONES:
        raise ConfigError(f"{label}: invalid tone")
    wording = cfg.get("wording", {})
    if not isinstance(wording, dict) or set(wording) - set(T):
        raise ConfigError(f"{label}: wording must be keyed by language")
    for lang, texts in wording.items():
        if not isinstance(texts, dict) or set(texts) - WORDING:
            raise ConfigError(f"{label}: only {sorted(WORDING)} may be overridden")
        for text in texts.values():
            if not isinstance(text, str) or len(text) > 120 or PROMISE.search(text) \
                    or any(field for _, field, _, _ in string.Formatter().parse(text)):
                raise ConfigError(f"{label}: wording for {lang} is too long, has placeholders or promises money")
    return cfg


def load(data: dict) -> tuple[dict, dict, list[str]]:
    """An invalid default is fatal. An invalid brand may only hand over to a person."""
    default = validate(data.get("default"), "default")
    brands, errors = {}, []
    for name, override in data.get("brands", {}).items():
        try:
            brands[name] = validate({**default, **override}, name)
        except (ConfigError, TypeError) as e:
            errors.append(str(e))
            brands[name] = {**default, "allowed_actions": []}
    return default, brands, errors


def brand_config(brand: str) -> dict:
    default, brands, errors = load(json.loads(PATH.read_text(encoding="utf-8")))
    for error in errors:
        logger().error("brand config rejected: %s", error)
    return brands.get(brand, default)
