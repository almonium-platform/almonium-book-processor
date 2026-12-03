"""Startup checks for the offline NLP stack.

The lexical stage decides how rare a word is from its lemma. A spaCy pipeline
without a lemmatizer produces no lemma, the fallback lemmatizer invents one,
and the whole filter then judges a word that is not in the book. That shipped
once, so the models are a checked deployment requirement, not a nice-to-have.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.checks import CheckMessage, Error, Info, register

from almonium_book_processor.processing.lexical import (
    TOKENIZER_LEMMA_LANGUAGES,
    UNINFLECTED_LANGUAGES,
)

LEMMATIZER_PIPES = {"lemmatizer", "trainable_lemmatizer"}

# Languages whose lemmas legitimately come from outside a lemmatizer pipe: the
# lexical stage takes them from the tokenizer or from the surface form itself.
LEMMATIZER_OPTIONAL_LANGUAGES = TOKENIZER_LEMMA_LANGUAGES | UNINFLECTED_LANGUAGES


def _find_spec(name: str):
    try:
        return importlib.util.find_spec(name)
    except (ImportError, ValueError):
        return None


def _pipe_names(model_name: str) -> list[str]:
    """A model's pipes as its meta.json lists them, or OSError when it is not installed.

    Neither the model nor spaCy is loaded: loading every model to read its pipes cost 1.2 GB
    and 16 seconds in each process that ran a management command, which every entry
    writer's call is. On 3 December 2026 twelve of them at once filled the laptop's memory,
    and OCI's scheduler paid it every quarter of an hour.
    """

    path = Path(model_name)
    if not path.is_dir():
        spec = _find_spec(model_name)
        if spec is None or spec.origin is None:
            raise OSError(f"Can't find model {model_name!r}")
        path = Path(spec.origin).parent
    meta = path / "meta.json"
    if not meta.is_file():
        raise OSError(f"Model {model_name!r} has no meta.json")
    return list(json.loads(meta.read_text(encoding="utf-8")).get("pipeline", []))


@register("nlp")
def check_spacy_models(app_configs: Any, **kwargs: Any) -> list[CheckMessage]:
    if _find_spec("spacy") is None:
        return [
            Info(
                "spaCy is not installed, so the configured models were not verified.",
                hint="Only the worker image needs them: pip install '.[worker]'.",
                id="processing.I001",
            )
        ]

    messages: list[CheckMessage] = []
    for language, model_name in sorted(settings.NLP_SPACY_MODELS.items()):
        try:
            pipe_names = _pipe_names(model_name)
        except OSError:
            messages.append(
                Error(
                    f"The spaCy model {model_name!r} for {language!r} is not installed.",
                    hint=f"python -m spacy download {model_name}",
                    id="processing.E001",
                )
            )
            continue
        if language in LEMMATIZER_OPTIONAL_LANGUAGES:
            continue
        if not LEMMATIZER_PIPES & set(pipe_names):
            messages.append(
                Error(
                    f"The spaCy model {model_name!r} for {language!r} has no lemmatizer; "
                    f"its pipeline is {pipe_names}.",
                    hint="Vocabulary analysis needs lemmas, not just tokens.",
                    id="processing.E002",
                )
            )
    return messages
