"""render_clips with ElevenLabs, whisper and the backend all faked. Run from the repository root:
    scripts/.venv/bin/python -m pytest lexicon/tests -q
"""

import base64
import hashlib
import hmac
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import render_clips  # noqa: E402
import tts_recipe  # noqa: E402

FR_VOICE = "aQROLel5sQbj1vuIVi6B"
UK_VOICE = "9Sj8ugvpK1DmcAXyvi3a"


# ---------------------------------------------------------------- the shared recipe


def test_object_key_is_deterministic_with_two_decimal_pace():
    key = tts_recipe.object_key("fr-FR", FR_VOICE, "maison")
    assert key == f"audio/fr-FR/{FR_VOICE}/63415050ba97b9ccdff8fe4a049571322e98d8faf42e02ef6a06958d8e484c6f.mp3"
    assert tts_recipe.object_key("fr-FR", FR_VOICE, "maison", 2) == key.replace(".mp3", "-r2.mp3")
    # the basis carries the pace as "1.00"; the research loop's "1.0" would give a different digest
    assert hashlib.sha256(f"elevenlabs|{FR_VOICE}|eleven_v4|1.00|mp3_44100_128|maison".encode()).hexdigest() in key
    assert hashlib.sha256(f"elevenlabs|{FR_VOICE}|eleven_v4|1.0|mp3_44100_128|maison".encode()).hexdigest() not in key


def test_ukrainian_recipe_on_three_known_words():
    assert tts_recipe.uk_input("банк", "/ˈbank/") == ("банк", "bare")
    assert tts_recipe.uk_input("бачити", "/ˈba.tʃɪ.tɪ/") == ("/ˈba.tʃɨ.tɨ/", "ipa-ɨ")
    assert tts_recipe.uk_input("автор", "/ˈaʋ.tɔr/") == ("а́втор", "stress-mark")
    assert tts_recipe.uk_input("бачити", None) is None
    assert tts_recipe.engine_input("uk", "бачити", None) is None
    assert tts_recipe.engine_input("fr", "maison") == ("maison", "bare")


def test_unsupported_languages_are_refused():
    with pytest.raises(tts_recipe.UnsupportedLanguage, match="no ElevenLabs voice"):
        tts_recipe.voice_for("it-IT")
    with pytest.raises(tts_recipe.UnsupportedLanguage):
        tts_recipe.require_language("it")
    with pytest.raises(tts_recipe.UnsupportedLanguage):
        tts_recipe.engine_input("pt", "ancora")


def test_english_and_german_are_sent_their_ipa():
    assert tts_recipe.engine_input("en", "abbey", "/ˈæb.i/") == ("/ˈæb.i/", "ipa")
    assert tts_recipe.engine_input("de", "Wasser", "/ˈva.sɐ/") == ("/ˈva.sɐ/", "ipa")
    assert tts_recipe.engine_input("en", "abbey", None) is None
    assert tts_recipe.engine_input("en", "abbey", "æb.i") is None
    assert tts_recipe.varieties_of("en") == ["en-US", "en-GB"]
    assert tts_recipe.voice_for("en-GB")[0] == "George"


def test_verdict_match_near_miss_and_miss():
    assert tts_recipe.verdict("maison", "Maison.") == "match"
    assert tts_recipe.verdict("fenêtre", "fenetre") == "match-ignoring-diacritics"
    assert tts_recipe.verdict("murciélago", "murcielagos") == "match-within-1"
    assert tts_recipe.verdict("chat", "chats") == "mismatch"
    assert tts_recipe.verdict("maison", "la maison") == "mismatch"
    assert tts_recipe.verdict("maison", "") == "mismatch"
    assert tts_recipe.verdict("а́втор", "Автор") == "match"


# ---------------------------------------------------------------- fakes


class Response:
    def __init__(self, status=200, body=None, content=b"", headers=None):
        self.status_code = status
        self.ok = status < 400
        self._body = body
        self.content = content
        self.headers = headers or {}
        self.text = json.dumps(body) if body is not None else ""

    def json(self):
        return self._body

    def raise_for_status(self):
        assert self.ok


class FakeHttp:
    """Stands in for the requests module: ElevenLabs and the backend behind one object."""

    RequestException = Exception

    def __init__(self, pending, transcripts):
        self.pending = pending  # lang -> rows without a clip
        self.transcripts = transcripts  # (text, attempt) -> what whisper will hear
        self.calls = {}  # text -> synthesis count
        self.puts = []  # (pronunciation id, body, headers)
        self.gets = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.gets.append((url, params, headers))
        if url.endswith("/v1/user/subscription"):
            return Response(body={"character_limit": 100000, "character_count": 1000})
        assert url.endswith("/internal/lexicon/pronunciations")
        assert params["without"] == "clip"
        rows = self.pending[params["language"]]
        return Response(body=rows[params["offset"] : params["offset"] + params["limit"]])

    def post(self, url, headers=None, json=None, timeout=None):
        assert headers == {"xi-api-key": "k"}
        assert json["model_id"] == "eleven_v4" and url.endswith("?output_format=mp3_44100_128")
        text = json["text"]
        self.calls[text] = self.calls.get(text, 0) + 1
        clip = f"mp3:{text}:{self.calls[text]}".encode()
        return Response(content=clip, headers={"character-cost": str(len(text) * 0.4)})

    def put(self, url, data=None, headers=None, timeout=None):
        pronunciation_id = url.rsplit("/", 2)[-2]
        assert url.endswith(f"/internal/lexicon/pronunciations/{pronunciation_id}/clips")
        self.puts.append((pronunciation_id, json.loads(data), headers, data))
        return Response(body={"clip_id": "c", "object_key": "k", "stored": pronunciation_id != "p-unstored"})


class FakeWhisper:
    def __init__(self, transcripts):
        self.transcripts = transcripts

    def transcribe(self, path, lang):
        _, text, attempt = Path(path).read_bytes().decode().split(":")
        return self.transcripts[(text, int(attempt))], 640


def row(id_, headword, lang, phonemic=None, form=None):
    return {
        "id": id_,
        "lexemeId": "lx",
        "headword": headword,
        "lemma": headword,
        "pos": "noun",
        "formId": "f1" if form else None,
        "form": form,
        "variety": tts_recipe.varieties_of(lang)[0],
        "rank": 1,
        "phonemic": phonemic,
        "reading": None,
        "engineInput": None,
    }


@pytest.fixture
def out(tmp_path, monkeypatch):
    monkeypatch.setattr(render_clips, "OUT", tmp_path / "out")
    return tmp_path / "out"


# ---------------------------------------------------------------- the loop


def test_main_loop_publishes_verified_retried_and_unverified_clips(out, monkeypatch):
    pending = {
        "fr": [
            row("p-first", "maison", "fr"),
            row("p-retry", "fenêtre", "fr"),
            row("p-unstored", "chat", "fr", form="chats"),
        ],
        "uk": [
            row("p-skip", "бачити", "uk", phonemic=None),
            row("p-uk", "банк", "uk", phonemic="/ˈbank/"),
        ],
    }
    transcripts = {
        ("maison", 1): "Maison.",
        ("fenêtre", 1): "la fenêtre",
        ("fenêtre", 2): "fenetre",
        ("chats", 1): "chatte",
        ("chats", 2): "chante",
        ("банк", 1): "Банк",
    }
    http = FakeHttp(pending, transcripts)
    monkeypatch.setattr(render_clips, "requests", http)
    monkeypatch.setattr(render_clips.time, "sleep", lambda s: None)

    backend = render_clips.Backend("http://backend/v1/", "secret")
    eleven = render_clips.ElevenLabs("k")
    totals = render_clips.run(
        ["fr", "uk"], backend, eleven, lambda: FakeWhisper(transcripts), workers=2, include_forms=True
    )

    assert totals["fr"] == dict(pending=3, rendered=3, verified=2, unverified=1, skipped=0, errors=0, credits=pytest.approx(0.4 * (6 + 7 + 7 + 5 + 5)), reused=0, not_stored=1)
    assert totals["uk"] == dict(pending=2, rendered=1, verified=1, unverified=0, skipped=1, errors=0, credits=pytest.approx(0.4 * 4), reused=0, not_stored=0)
    assert http.calls == {"maison": 1, "fenêtre": 2, "chats": 2, "банк": 1}

    bodies = {pid: body for pid, body, _, _ in http.puts}
    assert set(bodies) == {"p-first", "p-retry", "p-unstored", "p-uk"}
    common = {"engine": "elevenlabs", "model": "eleven_v4", "pace": 1.0, "format": "mp3_44100_128", "duration_ms": 640}
    assert bodies["p-first"] == dict(common, voice=FR_VOICE, engine_input="maison", status="verified", transcript=None, character_cost=pytest.approx(2.4), audio_base64=base64.b64encode(b"mp3:maison:1").decode())
    assert bodies["p-retry"] == dict(common, voice=FR_VOICE, engine_input="fenêtre", status="verified", transcript=None, character_cost=pytest.approx(2.8), audio_base64=base64.b64encode("mp3:fenêtre:2".encode()).decode())
    assert bodies["p-unstored"] == dict(common, voice=FR_VOICE, engine_input="chats", status="unverified", transcript="chatte", character_cost=pytest.approx(2.0), audio_base64=base64.b64encode(b"mp3:chats:1").decode())
    assert bodies["p-uk"] == dict(common, voice=UK_VOICE, engine_input="банк", status="verified", transcript=None, character_cost=pytest.approx(1.6), audio_base64=base64.b64encode("mp3:банк:1".encode()).decode())

    # every call is signed over "{timestamp}." + raw body under the token; the GET signs the empty body
    for _, _, headers, raw in http.puts:
        expected = hmac.new(b"secret", f"{headers['X-Almonium-Studio-Timestamp']}.".encode() + raw, hashlib.sha256).hexdigest()
        assert headers["X-Almonium-Studio-Signature"] == expected
    _, params, headers = http.gets[0]
    assert params == {"language": "fr", "without": "clip", "limit": 500, "offset": 0}
    assert headers["X-Almonium-Studio-Signature"] == hmac.new(b"secret", f"{headers['X-Almonium-Studio-Timestamp']}.".encode(), hashlib.sha256).hexdigest()

    # clips and meta are cached under the deterministic key, retry under -r2
    first = out / tts_recipe.object_key("fr-FR", FR_VOICE, "fenêtre")
    second = out / tts_recipe.object_key("fr-FR", FR_VOICE, "fenêtre", 2)
    assert first.read_bytes() == "mp3:fenêtre:1".encode() and second.read_bytes() == "mp3:fenêtre:2".encode()
    assert json.loads(first.with_suffix(".json").read_text())["character_cost"] == pytest.approx(2.8)

    # a second run spends nothing: every clip is reused from disk
    http.puts.clear()
    again = render_clips.run(
        ["fr"], backend, render_clips.ElevenLabs("k"), FakeWhisper(transcripts), workers=2, include_forms=True
    )
    assert http.calls == {"maison": 1, "fenêtre": 2, "chats": 2, "банк": 1}
    assert again["fr"]["credits"] == 0 and again["fr"]["reused"] == 5 and again["fr"]["rendered"] == 3


def test_dry_run_lists_and_estimates_without_synthesis(out, monkeypatch, capsys):
    http = FakeHttp({"es": [row("p1", "murciélago", "es"), row("p2", "sol", "es")]}, {})
    monkeypatch.setattr(render_clips, "requests", http)
    totals = render_clips.run(["es"], render_clips.Backend("http://backend/v1", "secret"), None, None, dry_run=True)
    assert http.calls == {} and http.puts == []
    assert totals["es"]["pending"] == 2 and totals["es"]["rendered"] == 0
    assert totals["es"]["credits"] == pytest.approx(0.4 * (10 + 3))
    assert "murciélago" in capsys.readouterr().out


def test_limit_pages_until_the_cap(out, monkeypatch):
    rows = [row(f"p{i}", f"w{i}", "pl") for i in range(7)]
    http = FakeHttp({"pl": rows}, {})
    monkeypatch.setattr(render_clips, "requests", http)
    monkeypatch.setattr(render_clips, "PAGE", 3)
    backend = render_clips.Backend("http://backend/v1", "secret")
    assert [r["id"] for r in backend.pending("pl", 5)] == ["p0", "p1", "p2", "p3", "p4"]
    assert [p["limit"] for _, p, _ in http.gets] == [3, 2]
    http.gets.clear()
    assert len(backend.pending("pl")) == 7
    assert [(p["limit"], p["offset"]) for _, p, _ in http.gets] == [(3, 0), (3, 3), (3, 6)]


def test_run_refuses_a_language_without_a_voice(out, monkeypatch):
    http = FakeHttp({}, {})
    monkeypatch.setattr(render_clips, "requests", http)
    with pytest.raises(tts_recipe.UnsupportedLanguage):
        render_clips.run(["it"], render_clips.Backend("http://backend/v1", "secret"), None, None, dry_run=True)
    assert http.gets == []


def test_other_varieties_and_forms_are_set_aside_unless_asked(out, monkeypatch, capsys):
    mexican = dict(row("p-mx", "zona", "es"), variety="es-MX")
    rows = [row("p-es", "zona", "es"), mexican, row("p-form", "zona", "es", form="zonas")]
    http = FakeHttp({"es": rows}, {})
    monkeypatch.setattr(render_clips, "requests", http)
    backend = render_clips.Backend("http://backend/v1", "secret")
    totals = render_clips.run(["es"], backend, None, None, dry_run=True)
    printed = capsys.readouterr().out
    assert totals["es"]["pending"] == 3 and totals["es"]["skipped"] == 2
    assert "1 set aside, no voice for es-MX" in printed
    assert "1 set aside, inflected form, not asked for" in printed
    assert "  es zona" in printed and "zonas" not in printed.split("set aside")[-1]
    # asked for, the form is rendered; the Mexican row still waits for its own voice
    totals = render_clips.run(["es"], backend, None, None, dry_run=True, include_forms=True)
    assert totals["es"]["skipped"] == 1
    # the limit counts clips to render, not rows fetched
    totals = render_clips.run(["es"], backend, None, None, dry_run=True, include_forms=True, limit=1)
    assert "1 to render" in capsys.readouterr().out


def test_a_homophone_spelt_with_a_space_still_matches():
    assert tts_recipe.verdict("abord", "à bord.") == "match-ignoring-spacing"
    assert tts_recipe.verdict("abbé", "A B.") == "mismatch"


def test_varieties_narrow_the_run(out, monkeypatch, capsys):
    rows = [row("p-us", "abbey", "en", phonemic="/ˈæb.i/"), dict(row("p-gb", "abbey", "en", phonemic="/ˈæb.i/"), variety="en-GB")]
    http = FakeHttp({"en": rows}, {})
    monkeypatch.setattr(render_clips, "requests", http)
    backend = render_clips.Backend("http://backend/v1", "secret")
    totals = render_clips.run(["en"], backend, None, None, dry_run=True, varieties={"en-US"})
    assert totals["en"]["skipped"] == 1 and "en-GB not asked for" in capsys.readouterr().out
    totals = render_clips.run(["en"], backend, None, None, dry_run=True)
    assert totals["en"]["skipped"] == 0



# ---------------------------------------------------------------- gates, ordering, dedupe, cached-only


def test_homographs_deduplicate_synthesis_and_transcription_across_workers(out, monkeypatch):
    rows = [
        dict(row("p-n", "run", "en", phonemic="/ɹʌn/"), pos="noun"),
        dict(row("p-v", "run", "en", phonemic="/ɹʌn/"), pos="verb"),
    ]
    transcripts = {("/ɹʌn/", 1): "run"}
    http = FakeHttp({"en": rows}, transcripts)
    monkeypatch.setattr(render_clips, "requests", http)

    transcribe_calls = []

    class CountingWhisper(FakeWhisper):
        def transcribe(self, path, lang):
            transcribe_calls.append(path.name)
            return super().transcribe(path, lang)

    backend = render_clips.Backend("http://backend/v1", "secret")
    eleven = render_clips.ElevenLabs("k")
    totals = render_clips.run(
        ["en"], backend, eleven, lambda: CountingWhisper(transcripts), workers=3, varieties={"en-US"}
    )

    assert http.calls == {"/ɹʌn/": 1}
    assert len(transcribe_calls) == 1
    assert totals["en"]["rendered"] == 2 and totals["en"]["verified"] == 2
    assert totals["en"]["reused"] == 1
    assert totals["en"]["credits"] == pytest.approx(0.4 * len("/ɹʌn/"))
    assert {pid for pid, *_ in http.puts} == {"p-n", "p-v"}


def test_ingested_filter_and_headword_gate_drop_legacy_and_unfit_entries(out, monkeypatch):
    s4 = out / "lexicon-s4" / "en"
    s4.mkdir(parents=True)
    (s4 / "have.json").write_text(
        json.dumps(
            {
                "headword": "have",
                "lexemes": [
                    {
                        "lemma": "have",
                        "pos": "verb",
                        "pronunciations": [{"variety": "en-US", "ipa": "/hæv/"}],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (s4 / "London.json").write_text(
        json.dumps(
            {
                "headword": "London",
                "lexemes": [
                    {
                        "lemma": "London",
                        "pos": "noun",
                        "pronunciations": [{"variety": "en-US", "ipa": "/ˈlʌn.dən/"}],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (s4 / "rejected.json").write_text(json.dumps({"headword": "rejected", "reject": "not a lemma"}), encoding="utf-8")

    rows = [
        dict(row("p-s4", "have", "en", phonemic="/hæv/"), pos="verb"),
        dict(row("p-legacy", "have", "en", phonemic="/hæv/"), pos="noun"),  # not in lexicon-s4
        dict(row("p-name", "London", "en", phonemic="/ˈlʌn.dən/"), pos="noun"),
        dict(row("p-rej", "rejected", "en", phonemic="/rɪ.ˈdʒɛk.tɪd/"), pos="verb"),
    ]
    http = FakeHttp({"en": rows}, {})
    monkeypatch.setattr(render_clips, "requests", http)
    backend = render_clips.Backend("http://backend/v1", "secret")

    totals = render_clips.run(
        ["en"],
        backend,
        None,
        None,
        dry_run=True,
        ingested_only=True,
        gate=True,
        unfit_fn=lambda lang, hw: "proper name" if hw == "London" else None,
    )
    assert totals["en"]["pending"] == 4
    assert totals["en"]["skipped"] == 3
    assert totals["en"]["credits"] == pytest.approx(0.4 * len("/hæv/"))


def test_plan_orders_most_frequent_zipf_first(out, monkeypatch):
    rows = [
        row("p-rare", "aardvark", "en", phonemic="/ˈɑːrd.vɑːrk/"),
        row("p-common", "the", "en", phonemic="/ðə/"),
    ]
    jobs, _ = render_clips.plan("en", rows)
    assert [j["text"] for j in jobs] == ["the", "aardvark"]


def test_cached_only_uploads_cached_clips_without_elevenlabs_or_whisper(out, monkeypatch):
    rows = [
        row("p-cached", "maison", "fr"),
        row("p-missing", "soleil", "fr"),
    ]
    transcripts = {("maison", 1): "maison"}
    http = FakeHttp({"fr": rows}, transcripts)
    monkeypatch.setattr(render_clips, "requests", http)
    backend = render_clips.Backend("http://backend/v1", "secret")

    # seed only "maison" on disk via a normal run (persists transcript + duration_ms into meta)
    render_clips.run(
        ["fr"], backend, render_clips.ElevenLabs("k"), lambda: FakeWhisper(transcripts), limit=1
    )
    assert http.calls == {"maison": 1}
    http.puts.clear()

    def whisper_should_not_run():
        raise AssertionError("whisper should not load when transcript & duration_ms are already cached")

    totals = render_clips.run(
        ["fr"], backend, None, whisper_should_not_run, cached_only=True
    )
    assert http.calls == {"maison": 1}  # zero new ElevenLabs calls
    assert totals["fr"]["rendered"] == 1 and totals["fr"]["verified"] == 1
    assert totals["fr"]["skipped"] == 1 and totals["fr"]["credits"] == 0
    assert [pid for pid, *_ in http.puts] == ["p-cached"]


def test_chunked_budget_stops_cleanly_at_headword_boundary(out, monkeypatch):
    rows = [
        row("p-the-us", "the", "en", phonemic="/ðə/"),
        dict(row("p-the-gb", "the", "en", phonemic="/ðə/"), variety="en-GB"),
        row("p-water-us", "water", "en", phonemic="/ˈwɔː.tər/"),
        dict(row("p-water-gb", "water", "en", phonemic="/ˈwɔː.tə/"), variety="en-GB"),
    ]
    transcripts = {("/ðə/", 1): "the", ("/ðə/", 2): "the", ("/ˈwɔː.tər/", 1): "water", ("/ˈwɔː.tə/", 1): "water"}
    http = FakeHttp({"en": rows}, transcripts)
    monkeypatch.setattr(render_clips, "requests", http)
    backend = render_clips.Backend("http://backend/v1", "secret")

    # budget fits "the" (both accents: 2 * 4 * 0.4 * 1.12 = 3.58) but not "water" too
    eleven = render_clips.ElevenLabs("k", budget=5.0)
    totals = render_clips.run(
        ["en"], backend, eleven, lambda: FakeWhisper(transcripts), chunk_size=2
    )
    assert totals["en"]["rendered"] == 2 and totals["en"]["verified"] == 2
    assert {pid for pid, *_ in http.puts} == {"p-the-us", "p-the-gb"}
