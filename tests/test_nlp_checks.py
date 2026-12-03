from __future__ import annotations

import json
from types import SimpleNamespace

from almonium_book_processor.processing import checks
from almonium_book_processor.processing.checks import check_spacy_models


def _installed(monkeypatch, tmp_path, pipelines: dict[str, list[str]], spacy: bool = True) -> None:
    """Model packages as the check finds them: a folder with a meta.json, nothing imported."""

    specs = {}
    for name, pipes in pipelines.items():
        folder = tmp_path / name
        folder.mkdir()
        (folder / "meta.json").write_text(json.dumps({"pipeline": pipes}))
        specs[name] = SimpleNamespace(origin=str(folder / "__init__.py"))
    if spacy:
        specs["spacy"] = SimpleNamespace(origin="/site-packages/spacy/__init__.py")
    monkeypatch.setattr(checks, "_find_spec", specs.get)


def test_check_reports_a_missing_model(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        "django.conf.settings.NLP_SPACY_MODELS", {"en": "en_core_web_sm"}, raising=False
    )
    _installed(monkeypatch, tmp_path, {})

    messages = check_spacy_models(None)

    assert [message.id for message in messages] == ["processing.E001"]


def test_check_reports_a_model_that_cannot_lemmatize(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        "django.conf.settings.NLP_SPACY_MODELS", {"en": "en_core_web_sm"}, raising=False
    )
    _installed(monkeypatch, tmp_path, {"en_core_web_sm": ["tok2vec", "tagger"]})

    messages = check_spacy_models(None)

    assert [message.id for message in messages] == ["processing.E002"]


def test_check_passes_for_a_model_with_a_lemmatizer(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        "django.conf.settings.NLP_SPACY_MODELS", {"en": "en_core_web_sm"}, raising=False
    )
    _installed(monkeypatch, tmp_path, {"en_core_web_sm": ["tok2vec", "tagger", "lemmatizer"]})

    assert check_spacy_models(None) == []


def test_check_accepts_pipelines_whose_lemmas_come_from_elsewhere(monkeypatch, tmp_path) -> None:
    """Japanese lemmas come from the tokenizer; Chinese words do not inflect."""

    monkeypatch.setattr(
        "django.conf.settings.NLP_SPACY_MODELS",
        {"ja": "ja_core_news_sm", "zh": "zh_core_web_sm", "sv": "sv_core_news_sm"},
        raising=False,
    )
    _installed(
        monkeypatch,
        tmp_path,
        {
            "ja_core_news_sm": ["tok2vec", "morphologizer", "parser"],
            "zh_core_web_sm": ["tok2vec", "tagger", "parser"],
            "sv_core_news_sm": ["tok2vec", "tagger", "parser"],
        },
    )

    messages = check_spacy_models(None)

    assert [(message.id, message.msg.split(" ")[3]) for message in messages] == [
        ("processing.E002", "'sv_core_news_sm'")
    ]


def test_check_says_so_when_the_worker_stack_is_absent(monkeypatch, tmp_path) -> None:
    _installed(monkeypatch, tmp_path, {}, spacy=False)

    messages = check_spacy_models(None)

    assert [message.id for message in messages] == ["processing.I001"]
