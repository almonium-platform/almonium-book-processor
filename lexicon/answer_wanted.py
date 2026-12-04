#!/usr/bin/env python3
"""Write the entry a reader is waiting for, now, and put it into the dictionary at once.

A reader looks up a word the dictionary would write and has not. The dictionary service puts it on its list
of wanted words (one row a word, however many readers ask) and the reader's screen waits. This program asks
the service for the oldest of them, a word at a time, and for each:

- has the dictionary's own writer write it (claude_code_writer.py on a list of that one word, through the
  gateway like every writer, so the entry is the one the word would have got in its turn);
- derives the clean entry from it the way ingest does for one word (ingest_v4.clean_entry) and checks it
  against the schema;
- publishes that one entry to the service, which closes the request and shows the reader the entry.

The ordinary passes still come by: the written entry is shared by the data sync, and the next ingest reads it
beside every other word (which lexemes are one word under two spellings is a question about all of them) and
publishes it again if that changed anything. This is the short way for one word, not another pipeline.

When the word cannot be written (the writer's gate stops it, the answer is no entry) the service is told, and
the reader is shown the word as not written. When something only got in the way (the gateway is held, the
entry is broken and waits for the mender) nothing is told: the service hands the word out again after a
while, and gives it up after three tries.

    .venv/bin/python lexicon/answer_wanted.py --backend http://localhost:9996/v1          # until stopped
    .venv/bin/python lexicon/answer_wanted.py --backend http://localhost:9996/v1 --once   # one look
"""
import argparse
import hashlib
import hmac
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
HEADWORDS = HERE / "headwords"
LIST = "wanted"  # headwords/wanted-<lang>.json: the one word the writer is started on, there while it runs
WANTED = "/internal/lexicon/wanted"
TIMEOUT = 60
# The writer waits out a held gateway for hours, which suits a list and not a reader: past this the word is
# left, and the service hands it out again.
WRITING_TIME = 12 * 60


class Refused(Exception):
    """The word cannot be written: the service is told why."""


class Later(Exception):
    """Something got in the way: the word is left for the service to hand out again."""


def post(backend, secret, path, payload):
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    timestamp = str(int(time.time()))
    signature = hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
    response = requests.post(
        backend.rstrip("/") + path,
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-Almonium-Studio-Timestamp": timestamp,
            "X-Almonium-Studio-Signature": signature,
        },
        timeout=TIMEOUT,
    )
    if response.status_code != 200:
        raise RuntimeError(f"HTTP {response.status_code}: {response.text[:300]}")
    return response.json()


def take(backend, secret, limit=1):
    """The oldest wanted words, now this writer's: [{"id", "language", "word"}]."""
    return post(backend, secret, f"{WANTED}/take", {"limit": limit})["words"]


def refuse(backend, secret, wanted_id, reason):
    return post(backend, secret, f"{WANTED}/failed", {"id": wanted_id, "reason": reason[:500]})["recorded"]


def fit_for_a_file(word):
    """An entry is a file named after its word."""
    return bool(word) and "/" not in word and "\\" not in word and "\0" not in word and not word.startswith(".") and len(word.encode()) <= 200


def row(lang, word):
    from wordfreq import zipf_frequency

    return {"headword": word, "zipf": round(zipf_frequency(word, lang), 2), "set": LIST}


def written(lang, word):
    """The word's written entry as ingest would choose it: (entry, meta), or None."""
    from prompting import dictionary_folders

    found = None
    for folder in dictionary_folders(lang, OUT):
        path = folder / f"{word}.json"
        if not path.is_file():
            continue
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if not isinstance(entry, dict) or "error" in entry or "headword" not in entry:
            continue
        if found and (found[0].get("lexemes") or not entry.get("lexemes")):
            continue
        meta_path = path.with_name(f"{word}.meta.json")
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
        found = (entry, {**meta, "writer": folder.parent.name}, path)
    return found


def write(lang, word, model, effort):
    """Have the dictionary's writer write the one word. Returns what it printed last about it."""
    HEADWORDS.mkdir(exist_ok=True)
    one = HEADWORDS / f"{LIST}-{lang}.json"
    one.write_text(json.dumps([row(lang, word)], ensure_ascii=False) + "\n", encoding="utf-8")
    command = [sys.executable, str(HERE / "claude_code_writer.py"), "--model", model, "--effort", effort, "--langs", lang,
               "--headwords", LIST, "--workers", "1", "--rewrite-older"]
    try:
        done = subprocess.run(command, cwd=HERE.parent, capture_output=True, text=True, timeout=WRITING_TIME, check=False)
    except subprocess.TimeoutExpired as slow:
        said = slow.stdout.decode(errors="replace") if isinstance(slow.stdout, bytes) else (slow.stdout or "")
        raise Later(f"the writer was not done in {WRITING_TIME // 60} minutes: {last_line(said)}") from slow
    finally:
        one.unlink(missing_ok=True)
    said = last_line(done.stdout)
    if done.returncode != 0:
        raise Later(f"the writer stopped: {(done.stderr or done.stdout).strip()[-300:]}")
    return said


def last_line(output):
    lines = [line.strip() for line in (output or "").splitlines() if line.strip() and line.strip() != "done"]
    return lines[-1][:300] if lines else ""


def derive(lang, word):
    """The publication of the word's written entry, made as ingest makes it for one word."""
    import ingest_v4
    import repair_v4
    from wordfreq import zipf_frequency

    found = written(lang, word)
    raw = {word: found[:2]} if found else {}
    raw, withheld = repair_v4.apply_records(lang, raw, OUT)
    if word in withheld:
        raise Later(f"the written entry is broken and waits for the mender: {'; '.join(map(str, withheld[word]))[:200]}")
    if word not in raw:
        return None
    entry, meta = raw[word]
    if not entry.get("lexemes"):
        raise Refused("the writer answered that this is not a word to write an entry for")
    previous_path = ingest_v4.CLEAN / lang / f"{word}.json"
    previous = json.loads(previous_path.read_text(encoding="utf-8")) if previous_path.is_file() else None
    clean = ingest_v4.clean_entry(lang, entry, meta, previous)
    if not clean.get("lexemes"):
        raise Refused("nothing of the written entry is the word's own")
    broken = repair_v4.clean_faults(lang, clean)
    if broken:
        raise Later(f"the clean entry is not one the dictionary takes: {repair_v4.pointer(broken[0][0])}: {broken[0][1]}"[:300])
    source = found[2] if found else previous_path
    built_at = datetime.fromtimestamp(source.stat().st_mtime, tz=timezone.utc).isoformat() if source.exists() else datetime.now(timezone.utc).isoformat()
    return {"writer": meta["writer"], "entry": clean, "meta": {key: value for key, value in meta.items() if key != "writer"},
            "built_at": built_at, "zipf": round(zipf_frequency(clean["headword"], lang), 2)}


def publish(backend, secret, publication):
    import publish_entries

    result = publish_entries.send(backend, secret, [(None, publication)])[0]
    if not result.get("accepted"):
        raise Later(f"the dictionary refused the entry: {str(result.get('message'))[:200]}")


def answer(backend, secret, wanted, model, effort):
    """One wanted word, start to finish. Returns a line for the log."""
    lang, word = wanted["language"], wanted["word"]
    began = time.time()
    try:
        if not fit_for_a_file(word):
            raise Refused("not a word an entry file can be named after")
        publication = derive(lang, word)  # written already and not published yet: no second call is paid
        said = ""
        if publication is None:
            said = write(lang, word, model, effort)
            publication = derive(lang, word)
        if publication is None:
            if said.startswith("gate "):
                raise Refused(f"the writers' gate stops it: {said}")
            raise Later(f"the writer wrote no entry: {said or 'it said nothing'}")
        publish(backend, secret, publication)
        return f"{lang} {word}: published, {len(publication['entry']['lexemes'])} lexemes, {round(time.time() - began)}s"
    except Refused as why:
        refuse(backend, secret, wanted["id"], str(why))
        return f"{lang} {word}: not written: {why}"
    except Later as why:
        return f"{lang} {word}: left for another try: {why}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", default="http://localhost:9996/v1", help="the dictionary service")
    ap.add_argument("--model", default="claude-opus-5-5")
    ap.add_argument("--effort", default="high")
    ap.add_argument("--pause", type=float, default=5, help="seconds between two looks when nothing is wanted")
    ap.add_argument("--once", action="store_true", help="answer what is wanted now, at most one word, and end")
    a = ap.parse_args()
    sys.path.insert(0, str(HERE))
    from studio_env import publisher_secret

    secret = publisher_secret()
    while True:
        try:
            words = take(a.backend, secret)
        except (requests.RequestException, RuntimeError) as unreachable:
            if a.once:
                sys.exit(f"the dictionary service did not answer: {unreachable}")
            print(f"the dictionary service did not answer ({str(unreachable)[:200]}); looking again in a minute", flush=True)
            time.sleep(60)
            continue
        for wanted in words:
            try:
                print(answer(a.backend, secret, wanted, a.model, a.effort), flush=True)
            except Exception as broken:  # one word's trouble is not the next word's: the service hands it out again
                print(f"{wanted.get('language')} {wanted.get('word')}: left for another try: {type(broken).__name__}: {str(broken)[:300]}", flush=True)
        if a.once:
            return
        if not words:
            time.sleep(a.pause)


if __name__ == "__main__":
    main()
