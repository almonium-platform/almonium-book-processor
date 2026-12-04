"""The status page's list meters: how deep each list goes and how much of it has an entry."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lexicon_status  # noqa: E402


def test_a_list_counts_its_words_with_an_entry_and_how_deep_it_goes(tmp_path, monkeypatch):
    monkeypatch.setattr(lexicon_status, "HERE", tmp_path)
    lists = tmp_path / "headwords"
    lists.mkdir()
    rows = [{"headword": "Haus", "zipf": 5.1}, {"headword": "Zirbeldrüse", "zipf": 2.25}, {"headword": "Wühlmaus", "zipf": 2.3}]
    (lists / "healthy-de.json").write_text(json.dumps(rows))
    (lists / "rewrite-de.json").write_text(json.dumps([{"headword": "gehen", "zipf": 6.0}]))
    (lists / "doubtful-de.json").write_text(json.dumps(rows))  # nobody runs it: no meter

    progress = lexicon_status.list_progress("de", {"haus", "gehen"})

    assert progress == [
        {"name": "healthy", "words": 3, "done": 1, "top_zipf": 5.1, "deepest_zipf": 2.25},
        {"name": "rewrite", "words": 1, "done": 1, "top_zipf": 6.0, "deepest_zipf": 6.0},
    ]
