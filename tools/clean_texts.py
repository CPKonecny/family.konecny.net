#!/usr/bin/env python3
"""Take out of the texts in Gramps what should not stand in them: Social Security numbers, wherever they are, and the
names and towns of living relatives in four texts copied from obituaries.

    python3 tools/clean_texts.py              # which records would change; changes nothing
    python3 tools/clean_texts.py --apply      # change them, read everything back, leave an undo record
    python3 ~/gramps-tools/apply_proposals.py --undo clean-texts      # put the old texts back

The public site does not wait for this: the export (0.6.0) masks the numbers and holds the four texts back. It is for
the research database itself, which family members can log in to. The applier cannot do it: it has no action for a
citation's page, a media description or the text of a note that is there, and for an event it keeps the old words in
a note.

Numbers: the export's own rule (gramps_export.without_numbers), so a page reads the same before and after: "Social
Security: [number withheld]". Changed: the page of a citation, the description of an event or a media object, the text
of a note, a source's title, author and publication lines, and attribute values, on private records too. A number seen
anywhere else, or in a note with formatting, is listed and left for a person.

The four texts: CLEAN, below. Each is put in only while the record still has the text it was written for, which is
known by its key (text_key): the old words are not repeated here, because this file is public. A text that somebody
has changed since is listed and left alone. The next export then shows the clean ones by itself.

Login: the applier's own (.applier.env), whatever the shell has in GRAMPS_USER. It takes the applier's lock, so the
two never write at once. It prints record IDs only, never a number or a name.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
import html
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "export")]
import apply_proposals as applier  # noqa: E402
from gramps_export import plain_text, without_numbers  # noqa: E402

TABLES = ("citations", "events", "media", "notes", "sources", "people", "families", "places", "repositories")
WORDS = {"citations": ("page",), "events": ("description",), "media": ("desc",), "sources": ("title", "author", "pubinfo", "abbrev")}

# Karel's clean texts of 28 Dec 2026, with three changes: no towns of living relatives either (N0802: his wife and
# children are on the site by name since that day); E1241 no longer says that a son is missing from the tree, because he
# was added that day; and a transcript that leaves something out says so where it does. N2663, the fifth on his list,
# needs no change: the brother and sister-in-law it names have both died (2004 and 1997, note N2662).
LEAD = "Transcription (as written): "
CLEAN = {
    "N2090": {"table": "notes", "was": "e1ff6e5a2d93569e", "text": LEAD +
              "Mark Dressel, age 71, passed away unexpectedly on Monday, March 18, 2024, at his home. Services will be "
              "announced at a later date. Mark was born to Vernon and Mary (Gebo) Dressel on April 22, 1952, in "
              "Minneapolis. Mark is survived by his wife of 46 years and soul mate; two children; four grandchildren [names "
              "left out]. He is preceded in death by his parents and sister, Pam Dressel."},
    "N0802": {"table": "notes", "was": "d803c3e837cee80d", "text": LEAD +
              "MOULTRIE, Ga.- A. Ronald Tauber, 78, of Moultrie, died Wednesday, August 17, 2016 at Archbold Medical "
              "Center in Thomasville. Born April 15, 1938 in Chicago, Ill., he was the son of the late Alois Tauber and "
              "Irene Benz Tauber. Survivors include his wife; a daughter; a son; two stepsons [names and towns left out]. "
              "Cobb Funeral Chapel."},
    "E1264": {"table": "events", "was": "27eefc3dfeed3d4d", "text":
              "TO CONFIRM: grade B (obituary). Per Herald Times Reporter obituary, 2011: two grandchildren (parent not "
              "stated, not added); former wife Sandra Konecny (died before him), not added. (Review pack K9, 9 Oct 2026)"},
    "E1241": {"table": "events", "was": "a8682c9f703389ee", "text":
              "TO CONFIRM: grade B (obituary). Per Manitowoc Herald Times Reporter obituary of Gladys Raduenz, 2007: "
              "three grandchildren and one great-grandson."},
}


def object_text(ep, obj):
    return plain_text(obj.get("text" if ep == "notes" else WORDS[ep][0]))


def text_key(words):
    """A short key for a text, the same however its lines are broken."""
    return hashlib.sha256(" ".join(html.unescape(words).split()).encode("utf-8")).hexdigest()[:16]


def put_text(ep, obj, words):
    if ep == "notes":
        old = obj.get("text")
        obj["text"] = {**old, "string": words, "tags": []} if isinstance(old, dict) else words
    else:
        obj[WORDS[ep][0]] = words


def clean(ep, obj):
    """Change obj where it needs it. Returns what was done: "text" for one of the four, "number", both or neither."""
    done = set()
    new = CLEAN.get(obj.get("gramps_id"))
    if new and new["table"] == ep and text_key(object_text(ep, obj)) == new["was"]:
        put_text(ep, obj, new["text"])
        done.add("text")
    if ep == "notes":
        words = plain_text(obj.get("text"))
        styled = isinstance(obj.get("text"), dict) and obj["text"].get("tags")      # its marks count characters
        if without_numbers(words) != words and not styled:
            put_text(ep, obj, without_numbers(words))
            done.add("number")
    for holder, key in [(obj, k) for k in WORDS.get(ep, ())] + [(a, "value") for a in obj.get("attribute_list") or []]:
        words = holder.get(key)
        if isinstance(words, str) and without_numbers(words) != words:
            holder[key] = without_numbers(words)
            done.add("number")
    return done


def look(api):
    """Read every record. Returns what clean() would change, and what it cannot."""
    found = {"records": 0, "todo": [], "elsewhere": [], "other text": [], "in": [], "missing": set(CLEAN)}
    for ep in TABLES:
        for obj in api.all(ep):
            gid = obj.get("gramps_id") or obj.get("handle")
            found["records"] += 1
            if gid in CLEAN and CLEAN[gid]["table"] == ep:
                found["missing"].discard(gid)
                key = text_key(object_text(ep, obj))
                if key == text_key(CLEAN[gid]["text"]):
                    found["in"].append(gid)
                elif key != CLEAN[gid]["was"]:
                    found["other text"].append(gid)
            after = copy.deepcopy(obj)
            done = clean(ep, after)
            if done:
                found["todo"].append((ep, obj["handle"], gid, done))
            left = []
            without_numbers(after, hits=left)
            if left:
                found["elsewhere"].append(f"{gid} ({', '.join(sorted(set(left)))})")
    return found


def say(found):
    """The plan in plain words: counts and IDs."""
    numbers = [(ep, gid) for ep, _h, gid, done in found["todo"] if "number" in done]
    texts = sorted(gid for _ep, _h, gid, done in found["todo"] if "text" in done)
    print(f"{found['records']:,} records read")
    print(f"\nSocial Security numbers to take out: {len(numbers)} records")
    for ep in TABLES:
        ids = sorted(gid for e, gid in numbers if e == ep)
        if ids:
            print(f"  {ep} ({len(ids)}): {' '.join(ids)}")
    print(f"\nTexts that name living relatives, to be replaced: {len(texts)} of {len(CLEAN)}" + (f": {' '.join(texts)}" if texts else ""))
    if found["in"]:
        print(f"  already clean: {' '.join(sorted(found['in']))}")
    if found["other text"]:
        print(f"  LEFT ALONE, somebody has changed the text since: {' '.join(sorted(found['other text']))}. Tell Claude.")
    if found["missing"]:
        print(f"  not in Gramps: {' '.join(sorted(found['missing']))}. Tell Claude.")
    if found["elsewhere"]:
        print(f"\nA number this tool does not change, for a person to look at: {'; '.join(found['elsewhere'])}")


def login():
    """The applier's login, name and password from the same place."""
    if any(p.exists() for p in (applier.HERE / ".applier.env", Path.home() / "gramps-tools" / ".applier.env")):
        for k in ("GRAMPS_USER", "GRAMPS_PASS"):
            os.environ.pop(k, None)
    return applier.Api()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="write the changes (without it, only the list is printed)")
    args = ap.parse_args(argv)
    lock = applier.take_lock() if args.apply else None
    if args.apply and lock is None:
        print("The applier is running. Nothing changed; try again in a few minutes.")
        return 1
    api = login()
    try:
        found = look(api)
        say(found)
        if not args.apply:
            print("\nNothing changed." + (" To do it: python3 tools/clean_texts.py --apply" if found["todo"] else ""))
            return 0
        if not found["todo"]:
            print("\nNothing to change.")
            return 0
    except applier.ApiError as e:
        print(f"ERROR, nothing changed: {e}", file=sys.stderr)
        return 1

    record, failed = Path(f"clean-texts-{dt.datetime.now():%Y-%m-%d-%H%M%S}.json"), []
    try:
        for ep, handle, gid, _done in found["todo"]:
            try:
                api.modify(ep, handle, lambda obj, ep=ep: clean(ep, obj))
            except applier.ApiError as e:
                failed.append(gid)
                print(f"  {gid} not changed: {e}", file=sys.stderr)
    finally:                                                    # also after Ctrl-C: what was changed can be put back
        if api.journal:
            applier.write_undo(record, {"action": "clean_texts"}, api)
            try:
                os.chmod(applier.UNDO / f"{record.stem}.undo.json", 0o600)      # it holds the old texts
            except OSError:
                pass
    after = look(api)
    left = len(after["todo"])
    print(f"\n{len(found['todo']) - len(failed)} records changed. Read back: {left} left to change, "
          f"{len(after['in'])} of {len(CLEAN)} texts are the clean ones.")
    print(f"To put the old texts back: python3 ~/gramps-tools/apply_proposals.py --undo {record.stem}")
    print("The public site shows the clean texts after the next export: bash export/publish.sh")
    if failed or left:
        print("Not finished. Run it again; if the same records are listed, send Claude what it printed.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
