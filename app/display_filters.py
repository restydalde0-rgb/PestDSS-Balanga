"""Presentation-layer Jinja filters.

Display formatting ONLY. Nothing here computes, fetches or stores anything — each
filter takes a value the backend already produced and returns how it should read
on screen. The underlying metadata is never modified: `prediction_details['method']`
still carries the full backend string (e.g. "Random Forest (probability-calibrated)"),
and the DB, the API and the analysis engines continue to see it unchanged.

Registered on the app's Jinja environment by `create_app()`.
"""
import re

# Class-name suffixes that carry no meaning for a reader. Shared with the metadata
# layer so the two cannot drift apart; extended here with the wrappers a foreign
# artifact might use.
from app.model_metadata import _DROP_TOKENS as _METADATA_DROP_TOKENS

_DROP_TOKENS = _METADATA_DROP_TOKENS | {'Estimator', 'Model'}

# Engine words that describe *how* a prediction was made rather than *which*
# algorithm made it. When one of these wraps a parenthetical, the parenthetical is
# the specific answer ("Machine Learning (Decision Tree)" → "Decision Tree").
# Anything else in front of a parenthetical is the algorithm itself, and the
# parenthetical is a qualifier to drop ("Random Forest (probability-calibrated)").
_GENERIC_WRAPPERS = {'machine learning', 'ml', 'model', 'prediction', 'algorithm'}

# Library abbreviations that a CamelCase split cannot expand on its own. Not a list
# of this project's algorithms — it stays inert unless such a model is ever loaded.
_ABBREVIATIONS = {'XGB': 'XGBoost', 'LGBM': 'LightGBM'}

_DOTTED_IDENTIFIER = re.compile(r'[\w.]+')
_PARENTHETICAL = re.compile(r'^(.*?)\s*\(([^()]*)\)\s*$')
_NAME_TOKENS = re.compile(r'[A-Z]+(?![a-z])|[A-Z][a-z0-9]*|\d+|[a-z]+')


def algorithm_name(value):
    """Reduce whatever the backend reported to the bare algorithm name.

        Random Forest (probability-calibrated)   → Random Forest
        Machine Learning (Decision Tree)         → Decision Tree
        RandomForestClassifier                   → Random Forest
        sklearn.ensemble.RandomForestClassifier  → Random Forest
        XGBClassifier                            → XGBoost

    Returns None for anything empty or unrecognisable, which the template renders
    as "Unknown" — this filter never raises.
    """
    try:
        if value is None:
            return None
        text = str(value).strip()
        if not text:
            return None

        # 1. Resolve a parenthetical to whichever half names the algorithm.
        match = _PARENTHETICAL.match(text)
        if match:
            outer, inner = match.group(1).strip(), match.group(2).strip()
            if outer.lower() in _GENERIC_WRAPPERS:
                text = inner or outer
            else:
                text = outer or inner

        # 2. Drop a module path, but only from a dotted identifier — never from
        #    prose that happens to contain a full stop.
        if ' ' not in text and _DOTTED_IDENTIFIER.fullmatch(text):
            text = text.rsplit('.', 1)[-1].strip()

        # 3. A class-style name becomes words; an already-spaced name is left alone.
        if text and ' ' not in text:
            tokens = _NAME_TOKENS.findall(text)
            words = [_ABBREVIATIONS.get(t, t) for t in tokens if t not in _DROP_TOKENS]
            text = ' '.join(words).strip()

        return text or None
    except Exception:                                  # noqa: BLE001
        return None


def help_key(value):
    """Slugify a display name into an Information Popover registry key.

        Stem Borer             → stem_borer
        Bacterial Leaf Blight  → bacterial_leaf_blight

    Lets a template mark a DYNAMIC value for contextual help
    (``data-help="{{ result.predicted_pest | help_key }}"``) without hardcoding a
    key per class. The slug rule lives in app.help_registry, so the filter and the
    registry can never disagree. Returns '' for anything empty — the popover
    component ignores empty keys.
    """
    try:
        from app.help_registry import help_key as _slug
        return _slug(value)
    except Exception:                                  # noqa: BLE001
        return ''


def register(app):
    """Attach every display filter to the application's Jinja environment."""
    app.jinja_env.filters['algorithm_name'] = algorithm_name
    app.jinja_env.filters['help_key'] = help_key
