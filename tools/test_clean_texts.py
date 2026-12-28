#!/usr/bin/env python3
"""Tests for tools/clean_texts.py, against the imitation of the Gramps Web API that the applier's tests use.

    python3 tools/test_clean_texts.py

Everything in here is invented: the people, the obituary and the numbers (no Social Security number begins with 9).
"""
import contextlib
import datetime as dt
import fcntl
import io
import json
import os
import re
import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "export")]
import test_apply_proposals as t  # noqa: E402
sys.modules["apply_proposals"] = t.ap              # the tool and the imitation share one applier
import clean_texts as ct  # noqa: E402
import gramps_export as gx  # noqa: E402

eq, has, lacks = t.eq, t.has, t.lacks
REAL = dict(ct.CLEAN)
DASHED, RUN, MARK = "987-65-4321", "987654322", gx.NUMBER_WITHHELD
OLD = "Transcription (as written): Anton Lindqvist, 80, died in 2016. Survivors: a daughter, Pia Holm of Lakeside; a son, Emil."
NEW = "Transcription (as written): Anton Lindqvist, 80, died in 2016. Survivors: a daughter; a son [names and towns left out]."


def run(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = ct.main(list(argv))
    return code, out.getvalue()


def tree(w):
    """One record of every kind with a number in it, some that only look like it, and one obituary."""
    h = {
        "page": w.make("citations", {"page": f"Place: Lakeside; Date: 9 Jan 1970; Social Security: {RUN}", "confidence": 2, "attribute_list": [],
                                     "private": False, "tag_list": [], "note_list": []}),
        "series": w.make("citations", {"page": "NARA, RG 147, Series 987-65-4324, Box 91; image 987654325", "confidence": 2, "attribute_list": [],
                                       "private": False, "tag_list": [], "note_list": []}),
        "event": w.event("Death", (1970, 1, 9), description=f"SSDI: b. 2 Apr 1900; SSN {DASHED} IL"),
        "media": w.make("media", {"desc": f"Death index, SSN {DASHED}", "path": "records/a.jpg", "mime": "image/jpeg", "attribute_list": [
            {"_class": "Attribute", "type": "Number", "value": DASHED}], "tag_list": [], "private": False}),
        "note": w.note(f"Both carry the same Social Security number, {DASHED}.\nThat ties them to one person."),
        "private": w.note(f"SSN {DASHED}", private=True),
        "obituary": w.note(OLD),
        "plain": w.note("Anton farmed by the lake for forty years."),
    }
    ct.CLEAN = {w.gid("notes", h["obituary"]): {"table": "notes", "was": ct.text_key(OLD), "text": NEW}}
    return h


def snapshot():
    return json.dumps(t.MOCK.db, sort_keys=True, ensure_ascii=False)


def words(w, handle):
    return w.get("notes", handle)["text"]["string"]


def test_the_list_changes_nothing_and_gives_nothing_away(w, b):
    h, before = tree(w), snapshot()
    code, out = run()
    eq(code, 0); eq(snapshot(), before, "the tree is as it was")
    has(out, "to take out: 5 records"); has(out, "to be replaced: 1 of 1"); has(out, "Nothing changed. To do it:")
    for part in (DASHED, RUN, "Pia", "Emil", "Lakeside", "Lindqvist"):
        lacks(out, part)
    has(out, f"notes (2): {' '.join(sorted(w.gid('notes', h[k]) for k in ('note', 'private')))}")
    eq(list(b.dir.glob("proposals/undo/*")), [])


def test_apply_takes_them_out_and_undo_puts_them_back(w, b):
    h, before = tree(w), snapshot()
    code, out = run("--apply")
    eq(code, 0, out); has(out, "6 records changed. Read back: 0 left to change, 1 of 1 texts are the clean ones.")
    eq(w.get("citations", h["page"])["page"], f"Place: Lakeside; Date: 9 Jan 1970; Social Security: {MARK}")
    eq(w.get("citations", h["series"])["page"], "NARA, RG 147, Series 987-65-4324, Box 91; image 987654325", "an archive's number stays")
    eq(w.get("events", h["event"])["description"], f"SSDI: b. 2 Apr 1900; SSN {MARK} IL")
    m = w.get("media", h["media"])
    eq((m["desc"], m["path"], m["attribute_list"][0]["value"]), (f"Death index, SSN {MARK}", "records/a.jpg", MARK))
    eq(words(w, h["note"]), f"Both carry the same Social Security number, {MARK}.\nThat ties them to one person.")
    eq(words(w, h["private"]), f"SSN {MARK}"); eq(w.get("notes", h["private"])["private"], True)
    eq(words(w, h["obituary"]), NEW); eq(words(w, h["plain"]), "Anton farmed by the lake for forty years.")
    now = snapshot()
    assert not any(x in now for x in (DASHED, RUN, "Pia", "Emil")), "something of it is still in the tree"
    code, again = run("--apply")
    eq(code, 0); has(again, "Nothing to change."); has(again, "already clean"); eq(snapshot(), now)
    record = next(iter(b.dir.glob("proposals/undo/clean-texts-*.undo.json")))
    eq(record.stat().st_mode & 0o777, 0o600, "the undo record holds the old texts")
    has(out, f"--undo {record.name[:-len('.undo.json')]}")
    has(b.run("--undo", record.name[:-len(".undo.json")]), "undone"); eq(snapshot(), before, "everything is back")


def test_a_text_somebody_has_changed_is_left_alone(w, b):
    h = tree(w)
    n = w.get("notes", h["obituary"])
    n["text"]["string"] = OLD.replace("Emil", "Emil (of Farmville)")
    w.send("PUT", f"notes/{h['obituary']}", json=n)
    code, out = run("--apply")
    has(out, f"LEFT ALONE, somebody has changed the text since: {n['gramps_id']}")
    eq(words(w, h["obituary"]), n["text"]["string"]); lacks(out, "Farmville"); eq(code, 0)


def test_a_note_with_formatting_is_listed_for_a_person(w, b):
    tree(w)
    styled = w.make("notes", {"text": {"_class": "StyledText", "string": f"SSN {DASHED} in bold", "tags": [
        {"_class": "StyledTextTag", "name": "Bold", "value": None, "ranges": [[4, 15]]}]}, "type": "Research", "private": False, "tag_list": []})
    _code, out = run("--apply")
    has(out, f"for a person to look at: {w.gid('notes', styled)} (text.string)"); has(words(w, styled), DASHED); lacks(out, DASHED)


def test_one_refusal_does_not_stop_the_rest(w, b):
    h = tree(w)
    t.FAULTS.append(("PUT", f"events/{h['event']}", 400, {"error": {"code": 400, "message": "no"}}, 0))
    code, out = run("--apply")
    eq(code, 1, out); has(out, f"{w.gid('events', h['event'])} not changed"); has(out, "5 records changed. Read back: 1 left"); has(out, "Run it again")
    eq(words(w, h["obituary"]), NEW)
    code, out = run("--apply")
    eq(code, 0, out); has(out, "1 records changed. Read back: 0 left")


def test_it_waits_for_the_applier(w, b):
    tree(w); before = snapshot()
    t.ap.LOCK.parent.mkdir(parents=True, exist_ok=True)
    keep, t.ap.take_lock = t.ap.take_lock, lambda wait=0, _f=t.ap.take_lock: _f(0)
    try:
        with open(t.ap.LOCK, "w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            code, out = run("--apply")
    finally:
        t.ap.take_lock = keep
    eq(code, 1); has(out, "The applier is running. Nothing changed"); eq(snapshot(), before)


def test_the_shells_account_is_not_mixed_with_the_appliers(w, b):
    keep, t.ap.HERE = t.ap.HERE, b.dir
    (b.dir / ".applier.env").write_text("GRAMPS_USER=applier\nGRAMPS_PASS=its-own\n")
    os.environ["GRAMPS_USER"] = "somebody-else"
    os.environ.pop("GRAMPS_PASS", None)
    try:
        api = ct.login()
    finally:
        t.ap.HERE = keep
    eq((api.user, api.password), ("applier", "its-own"))


def test_the_real_texts_name_no_one_and_nothing_holds_them(w, b):
    """The four in the tool: no grandchild named, no number, and no line in overrides.withhold that would keep a clean one off."""
    holds = json.loads((HERE.parent / "export" / "overrides.json").read_text(encoding="utf-8"))["withhold"]
    eq(sorted(REAL), ["E1241", "E1264", "N0802", "N2090"])
    for gid, c in REAL.items():
        assert not gx.names_grandchild(c["text"], dt.date.today()), gid
        assert ct.text_key(c["text"]) != c["was"] and re.fullmatch(r"[0-9a-f]{16}", c["was"]), gid
        assert gx.without_numbers(c["text"]) == c["text"] and gid not in holds, gid


def main():
    failed = 0
    tests = [(n, f) for n, f in globals().items() if n.startswith("test_") and callable(f)]
    for name, fn in tests:
        t.MOCK = t.MockGramps()
        t.FAULTS.clear()
        try:
            fn(t.World(), t.Box())
            print(f"ok    {name}")
        except Exception:
            failed += 1
            print(f"FAIL  {name}")
            traceback.print_exc()
    print(f"\n{len(tests) - failed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
