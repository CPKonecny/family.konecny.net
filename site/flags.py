"""Why a source "needs a look", and what would settle it.

The checker (export/validator.py) marks a citation needs-human when its verdict is anything but a clean
"supports" or "consistent", and also when it has any remark at all. Its note says what it saw. It does not say
what would settle the matter, and for many remarks the answer is "nothing": a woman listed under her married
name, a census age a year out. A reader who meets the stamp cannot tell those from a record that names the
wrong person.

A reading sorts one such note. The readings are kept by hand in content/research/flags.json:

    {"read": "2026-12-26", "by": "claude",
     "items": [{"id": "C0133", "note": "2026-10-28", "kind": "ok", "why": ["m"]},
               {"id": "C0147", "note": "2026-10-28", "kind": "open", "settle": "The 1881 census has him ..."}]}

    id      the citation
    note    the date of the checker's note the reading was made from. Once the checker has looked again and
            left a newer note, the reading no longer counts and the page falls back on the verdict.
    kind    one of KINDS, except "unsorted"
    why     for "ok": one or more of WHY, the ordinary reasons a record differs from the tree
    settle  for every other kind: one or two plain sentences, what is wrong and what would put it right

Since validator 0.6.0 the checker says of each flag what kind it is and what would settle it, in the lines
"Kind:" and "To settle:" of its note. With no reading made from that note, the page prints the checker's own
account. When the checker has read a flagged source again and has no remark left, its new note has no "Flags:"
line: the page then says so, and that the stamp waits for Chris.

Nothing here changes the stamp or the database. A flag comes off in one way only: Chris approves a review
proposal that says why it can (tools/PROPOSALS.md, "review"), and the applier then leaves the reason on the
citation as a note beginning "Flag closed". With no reading and no account of the checker's own, the page says
only what the verdict allows.

    python3 site/flags.py data/bundle.json content        # the count by kind, and what is not sorted
    python3 site/flags.py --review                        # review proposals for the flags with nothing left to settle

--review writes, into the applier's inbox, review proposals for every source that is still flagged and whose
reading is of kind "ok": the reading's reason becomes the reason for closing the flag. Nothing is closed by
writing them. Chris reads each one beside the checker's own words (apply_proposals.py --held) and approves or
refuses. The proposals are signed by whoever made the readings ("by" in flags.json).
"""
from __future__ import annotations

import collections
import json
import os
import re
import sys

NOTE_HEAD = re.compile(r"^Validator \((?P<model>[^,)]*),\s*(?P<when>\d{4}-\d{2}-\d{2})\):\s*(?P<verdict>[a-z-]+)\b")
NOTE_CONF = re.compile(r"\bconfidence ([0-4])/4")
NOTE_KIND = re.compile(r"^Kind:[ \t]*([a-z]+)[ \t]*$", re.M)
NOTE_SETTLE = re.compile(r"^To settle:[ \t]*(\S.*)$", re.M)
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
          "December")

# in the order a reader should meet them: what most needs someone comes first
KINDS = {
    "open": {"label": "An open question",
             "what": "Two records disagree, or nothing ties the record to this person, or a word needs a second "
                     "reading. Each line says what would settle it."},
    "fix": {"label": "The tree needs correcting",
            "what": "The record in hand shows the tree is wrong on a point. Each line says what to change."},
    "wrong": {"label": "The wrong record is attached",
              "what": "The image or the entry is not the one cited, or it is about someone else. The right one "
                      "needs attaching, or the source taking off."},
    "part": {"label": "The source covers only part",
             "what": "Nothing is wrong with the record. It supports part of the fact, or it is attached to a fact "
                     "it says nothing about."},
    "detail": {"label": "A detail to correct",
               "what": "The fact stands. A date, a number or a word in the citation, its transcription or a note "
                       "differs from the image."},
    "unsorted": {"label": "Not sorted yet",
                 "what": "The checker left a remark that nobody has read yet."},
    "ok": {"label": "Nothing more to find",
           "what": "The record and the tree agree. The checker remarked on something that is normal for the kind "
                   "of record: a married name, a census age a year or two out, a spelling. These stay marked "
                   "until Chris has passed them."},
}
ORDER = {k: i for i, k in enumerate(KINDS)}

# the ordinary reasons a record differs from the tree; each finishes the sentence "The record ..."
WHY = {
    "m": "uses a married name that the tree already has",
    "a": "gives an age or a year of birth within three years of the tree’s, as census ages often are",
    "s": "gives another spelling, initial or familiar form of the name",
    "p": "is on a page whose number differs from the citation’s, as stamped and written numbers do",
    "t": "contradicts itself on one point, and the rest of it agrees with the tree",
    "l": "says Bohemia where the tree says Moravia: it names the last home, or uses Bohemia for all the Czech lands",
}
PASS = "It stays marked until Chris has passed it."
AGAIN = "The checker read this record again on {day} and has no remark left. " + PASS

# with no reading: what the verdict alone allows
BY_VERDICT = {
    "contradicts": ("open", "The record says something different from the tree. Nobody has yet sorted the "
                            "checker’s remark: a second record, or a decision between the two, would settle it."),
    "irrelevant": ("wrong", "The record attached does not seem to show this person or this fact. The right record "
                            "needs attaching, or this one taking off."),
    "unreadable": ("wrong", "The image could not be read, or it is not the page cited. A readable image of the "
                            "cited page is needed."),
    "partial": ("part", "The record supports part of this fact. The rest needs a source of its own, or the source "
                        "should come off the facts it does not cover."),
    "supports": ("unsorted", "The record agrees with the fact, and the checker remarked on something beside it. "
                             "Nobody has yet sorted the remark: it may be nothing, such as a married name, or a "
                             "detail may need correcting."),
}
BY_VERDICT["consistent"] = BY_VERDICT["supports"]
NO_NOTE = ("unsorted", "The checker marked this source, and its note is not on the page. Someone needs to look "
                       "at the source.")
NO_SOURCE = ("unsorted", "The checker marked this fact, and none of the sources now attached carries its remark. "
                         "Someone needs to look at the fact.")


def flagged(obj: dict) -> bool:
    """needs-human, and not yet reviewed by a person: what the pages stamp "needs a look"."""
    return "needs-human" in (obj.get("flags") or []) and (obj.get("review") or "unreviewed") != "human"


def _day(iso: str) -> str:
    """2026-12-27 -> 27 December 2026 (the text as it is, if it is not a date)."""
    try:
        y, m, d = (int(x) for x in iso.split("-"))
        return f"{d} {MONTHS[m - 1]} {y}"
    except (ValueError, IndexError, AttributeError):
        return str(iso)


def checker_note(notes) -> dict | None:
    """The checker's latest note among a citation's notes: {id, when, verdict, model, confidence, clean, kind, settle}.
    confidence: how sure the checker was that the record fits, 0 to 4, or None if the note does not say.
    clean: it found that the record supports the fact or is consistent with it, and flagged nothing.
    kind, settle: what the checker itself says the flag is about and what would settle it, or None."""
    best = None
    for n in notes or []:
        text = (n.get("text") or "").lstrip()
        m = NOTE_HEAD.match(text)
        if m and (best is None or m["when"] >= best["when"]):
            kind, settle = NOTE_KIND.search(text), NOTE_SETTLE.search(text)
            kind = kind.group(1) if kind and kind.group(1) in KINDS and kind.group(1) not in ("ok", "unsorted") else None
            conf = NOTE_CONF.search(text.splitlines()[0])
            best = {"id": n.get("id"), "when": m["when"], "verdict": m["verdict"], "model": m["model"].strip(),
                    "confidence": int(conf.group(1)) if conf else None,
                    "clean": m["verdict"] in ("supports", "consistent") and not any(ln.startswith("Flags:") for ln in text.splitlines()),
                    "kind": kind, "settle": " ".join(settle.group(1).split()) if settle and kind else None}
    return best


def _sentence(reasons: list, tail: str = PASS) -> str:
    parts = [WHY[c] for c in reasons]
    if len(parts) == 1:
        text = parts[0]
    elif any("," in x or ":" in x for x in parts[:-1]):      # a part with a comma of its own: semicolons between
        text = "; it ".join(parts[:-1]) + "; and it " + parts[-1]
    elif len(parts) == 2:
        text = f"{parts[0]}, and {parts[1]}"
    else:
        text = ", ".join(parts[:-1]) + ", and " + parts[-1]
    return ("The record " + text + ". " + tail).strip()


def problem(item) -> str | None:
    """Why a reading cannot be used, or None."""
    if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"].strip():
        return "no citation id"
    kind = item.get("kind")
    if kind not in KINDS or kind == "unsorted":
        return f"kind {kind!r} is not one of {', '.join(k for k in KINDS if k != 'unsorted')}"
    if not isinstance(item.get("note"), str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", item["note"]):
        return "note must be the date of the checker's note, as 2026-12-26"
    if kind == "ok":
        why = item.get("why")
        if not isinstance(why, list) or not why or any(c not in WHY for c in why) or len(set(why)) != len(why):
            return f"an 'ok' reading gives why: one or more of {', '.join(WHY)}, each once"
        if item.get("settle"):
            return "an 'ok' reading has no settle text: nothing is left to settle"
    else:
        s = item.get("settle")
        if not isinstance(s, str) or len(s.strip()) < 20:
            return "settle must say in a sentence or two what would put it right"
        if item.get("why"):
            return "why belongs to an 'ok' reading only"
    return None


def load(path: str, warn=None, names_living=None, names_child=None) -> dict:
    """{"read", "by", "items": {citation id: reading}} from flags.json. A reading that cannot be used is dropped
    with a warning, and so is one that names a living person or a child: the page then says what the verdict
    allows."""
    warn = warn or (lambda m: None)
    out = {"read": None, "by": None, "items": {}}
    if not os.path.exists(path):
        return out
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError) as e:
        warn(f"flags: dropped — flags.json cannot be read ({e})")
        return out
    if not isinstance(raw, dict) or not isinstance(raw.get("items"), list):
        warn("flags: dropped — flags.json has no list of items")
        return out
    out["read"], out["by"] = raw.get("read"), raw.get("by")
    for item in raw["items"]:
        why_not = problem(item)
        cid = item.get("id") if isinstance(item, dict) else None
        if why_not:
            warn(f"flags {cid or '?'}: dropped — {why_not}")
            continue
        cid = cid.strip()
        if cid in out["items"]:
            warn(f"flags {cid}: dropped — a second reading of the same citation")
            continue
        text = item.get("settle") or ""
        if names_living and names_living(text):
            warn(f"flags {cid}: dropped — names a living person")
            continue
        if names_child and names_child(cid):
            warn(f"flags {cid}: dropped — names a child under 18 (the export report says where)")
            continue
        out["items"][cid] = {"note": item["note"], "kind": item["kind"], "why": list(item.get("why") or []),
                             "settle": " ".join(text.split())}
    return out


def reading(cit: dict, notes, readings: dict | None, names_living=None) -> dict | None:
    """For a citation stamped "needs a look": {kind, label, text, sorted, by, why, verdict, when}. None when it
    is not. by: "reading" (sorted by hand from the checker's latest note), "checker" (the checker's own account:
    it has no remark left, or its note says what would settle the flag), or None (the verdict alone). An account
    of the checker's that names a living person is not printed."""
    if not flagged(cit):
        return None
    note = checker_note(notes)
    r = ((readings or {}).get("items") or {}).get(cit["id"])
    why = []
    if r and note and r["note"] == note["when"]:
        kind, by = r["kind"], "reading"
        text = _sentence(r["why"]) if kind == "ok" else r["settle"]
        why = list(r["why"]) if kind == "ok" else []
    elif note and note["clean"]:
        kind, text, by = "ok", AGAIN.format(day=_day(note["when"])), "checker"
    elif note and note["kind"] and note["settle"] and not (names_living and names_living(note["settle"])):
        kind, text, by = note["kind"], note["settle"], "checker"
    else:
        (kind, text), by = (BY_VERDICT.get(note["verdict"], NO_NOTE) if note else NO_NOTE), None
    return {"kind": kind, "label": KINDS[kind]["label"], "text": text, "sorted": by is not None, "by": by, "why": why,
            "verdict": note["verdict"] if note else None, "when": note["when"] if note else None,
            "confidence": note["confidence"] if note else None}


def of_fact(event: dict, rows: list) -> list:
    """What to print under a fact stamped "needs a look": its flagged sources, those with the same thing to say
    put together, the ones that most need someone first. [{kind, label, text, rows}]"""
    groups = {}
    for r in rows:
        look = r.get("look")
        if not look:
            continue
        g = groups.setdefault((look["kind"], look["text"]), {"kind": look["kind"], "label": look["label"],
                                                              "text": look["text"], "rows": []})
        g["rows"].append(r)
    if not groups and flagged(event):
        kind, text = NO_SOURCE
        groups[(kind, text)] = {"kind": kind, "label": KINDS[kind]["label"], "text": text, "rows": []}
    return sorted(groups.values(), key=lambda g: ORDER[g["kind"]])


def _generations(site, root) -> dict:
    """{person id: generations above root} for root's ancestors, parents first."""
    gen, todo = {}, [(root, 0)] if root else []
    while todo:
        pid, g = todo.pop(0)
        for fid in (site.people.get(pid) or {}).get("parents") or []:
            fam = site.families.get(fid) or {}
            for q in (fam.get("father"), fam.get("mother")):
                if q and q not in gen:
                    gen[q] = g + 1
                    todo.append((q, g + 1))
    return gen


def worklist(site, labels: dict, root=None) -> dict:
    """Every flagged source on the site, by what would settle it. Within a kind, what is about a direct ancestor
    of root comes first, the nearest generation first.

    {"total": sources, "sorted": n, "people": how many people they are about,
     "kinds": [{kind, label, what, n, lines: [{text, rows, direct}], people: [...]}]}
    direct: how many generations above root the nearest person on the line is, or None.
    a row: {"citation", "source", "people": [...], "what": "Born 6 November 1889"}. For "ok" the lines are left
    out and people says who they are about, with how many each: nothing there needs working, only passing."""
    by_kind = collections.defaultdict(lambda: collections.OrderedDict())
    gen = _generations(site, root)
    total = done = 0
    for cid in sorted(site.citations):
        c = site.citations[cid]
        if not flagged(c):
            continue
        row = site.ladder([cid])[0]
        look = row["look"]
        total += 1
        done += look["sorted"]
        people, what = [], []
        for o in c.get("cited_by") or []:
            if o["type"] == "event" and o["id"] in site.events:
                e = site.events[o["id"]]
                people += [x["person"] for x in e.get("participants") or []]
                for x in e.get("families") or []:
                    fam = site.families.get(x["family"]) or {}
                    people += [fam.get("father"), fam.get("mother")]
                date = (e.get("date") or {}).get("text")
                what.append(labels.get(e["type"], e["type"]) + (f" {date}" if date else ""))
            elif o["type"] == "person":
                people.append(o["id"])
                what.append("Name or identity")
            elif o["type"] == "family" and o["id"] in site.families:
                fam = site.families[o["id"]]
                people += [fam.get("father"), fam.get("mother")]
                what.append("Family")
        people = [site.people[p] for p in dict.fromkeys(people)
                  if p in site.people and site.people[p]["status"] == "full" and not site.people[p].get("minor")]
        by_kind[look["kind"]].setdefault(look["text"], []).append(
            {"citation": c, "source": row["source"], "people": people, "what": list(dict.fromkeys(what)), "look": look})
    kinds, everyone = [], set()
    for kind in KINDS:
        lines = [{"text": text, "rows": rows} for text, rows in by_kind.get(kind, {}).items()]
        if not lines:
            continue
        n = sum(len(l["rows"]) for l in lines)
        who = collections.Counter()
        first = {}
        for l in lines:
            for r in l["rows"]:
                for p in r["people"]:
                    who[p["id"]] += 1
                    first[p["id"]] = p
        everyone |= set(who)
        for l in lines:
            l["direct"] = min((gen[p["id"]] for r in l["rows"] for p in r["people"] if p["id"] in gen), default=None)
        lines.sort(key=lambda l: (l["direct"] is None, l["direct"] or 0,
                                  min((p["name"]["sort"] for r in l["rows"] for p in r["people"]), default="~"), l["text"]))
        kinds.append({"kind": kind, "label": KINDS[kind]["label"], "what": KINDS[kind]["what"], "n": n,
                      "lines": [] if kind == "ok" else lines,
                      "people": [{"person": first[i], "n": who[i]}
                                 for i in sorted(who, key=lambda i: (-who[i], first[i]["name"]["sort"]))]})
    return {"total": total, "sorted": done, "people": len(everyone), "kinds": kinds}


REVIEWERS = ("karel", "claude")     # who may sign a review made from readings (the applier's REVIEW_AGENTS, less the checker)
PER_FILE = 60                       # at most this many sources in one review: Chris reads every one before he approves


SURE = 2                            # the checker's confidence, 0 to 4, from which a reading alone may close a flag


def closable(look: dict | None) -> bool:
    """Whether a reading alone is reason enough to propose closing the flag: it was made by hand from the checker's
    latest note and says nothing is left to settle, AND the checker itself found that the record supports the fact
    or is consistent with it, with a confidence of SURE or more. Where the checker doubted that the record is this
    person's at all (a verdict of irrelevant or partial, or a confidence of 0 or 1), a reading that says "her
    married name" is very likely right, and still the record wants reading again with that name in hand: that is
    the checker's job (export/validator.py --flagged), not a reading's."""
    return bool(look) and look["by"] == "reading" and look["kind"] == "ok" \
        and look["verdict"] in ("supports", "consistent") and (look["confidence"] or 0) >= SURE


def review_proposals(B: dict, R: dict, per_file: int = PER_FILE) -> list:
    """Review proposals (tools/PROPOSALS.md, "review") for the sources that are flagged in bundle B and whose
    reading in R is reason enough to close the flag (see closable). Sources with the same reason are kept
    together, so that a file reads as a few reasons with their sources under them."""
    if R.get("by") not in REVIEWERS:
        raise ValueError(f"flags.json must say who made the readings: \"by\" is {R.get('by')!r}, and must be one of {', '.join(REVIEWERS)}")
    items = []
    for cid in sorted(B.get("citations") or {}):
        c = B["citations"][cid]
        look = reading(c, [B["notes"][n] for n in c.get("notes") or [] if n in B.get("notes", {})], R)
        if closable(look):
            items.append({"citation": cid, "why": _sentence(look["why"], "")})
    items.sort(key=lambda x: (x["why"], x["citation"]))
    reasoning = ("The checker flagged each of these sources for something that is ordinary for the kind of record. The reasons are the "
                 f"readings in content/research/flags.json, made on {_day(R.get('read') or '?')} by {R['by']} from the checker’s own notes; "
                 "the records themselves were not opened again.")
    return [{"proposal_version": 1, "agent": R["by"], "action": "review", "reasoning": reasoning, "reviews": items[k:k + per_file]}
            for k in range(0, len(items), per_file)]


def write_reviews(proposals: list, root: str, day: str) -> list:
    """Put review proposals into the inbox of the proposals folder `root`, under names not used there before in
    any of its folders. Returns the paths."""
    inbox = os.path.join(root, "inbox")
    if not os.path.isdir(inbox):
        raise OSError(f"{inbox} is not there")
    paths, n = [], 0
    for p in proposals:
        while True:
            n += 1
            name = f"{day}-readings-review-{n:02d}.json"
            if not any(os.path.exists(os.path.join(root, d, name)) for d in ("inbox", "held", "applied", "rejected")):
                break
        path = os.path.join(inbox, name)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(p, f, ensure_ascii=False, indent=1)
        os.replace(path + ".tmp", path)                    # whole, or not there: the applier may be reading the inbox
        paths.append(path)
    return paths


if __name__ == "__main__":
    import argparse
    import datetime
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ap = argparse.ArgumentParser(description="Why each flagged source needs a look: the count by kind, and what is not sorted.")
    ap.add_argument("bundle", nargs="?", default=os.path.join(here, "data", "bundle.json"))
    ap.add_argument("content", nargs="?", default=os.path.join(here, "content"))
    ap.add_argument("--review", action="store_true",
                    help="write review proposals for the flagged sources whose reading says nothing is left to settle")
    ap.add_argument("--proposals", default=os.environ.get("PROPOSALS_DIR", "/mnt/bulk8/Archive/Backup/family-history/proposals"),
                    help="the applier's proposals folder (the files go to its inbox/)")
    args = ap.parse_args()
    with open(args.bundle, encoding="utf-8") as f:
        B = json.load(f)
    R = load(os.path.join(args.content, "research", "flags.json"), warn=lambda m: print("warning:", m))
    if args.review:
        try:
            made = review_proposals(B, R)
            paths = write_reviews(made, args.proposals, datetime.date.today().isoformat())
        except (ValueError, OSError) as e:
            sys.exit(f"nothing written: {e}")
        if not paths:
            print("Nothing to propose: no flagged source has a reading that is reason enough to close its flag.")
            sys.exit(0)
        n_ok = sum(1 for cid in B["citations"] if (reading(B["citations"][cid], [B["notes"][n] for n in B["citations"][cid].get("notes") or []
                                                                      if n in B["notes"]], R) or {}).get("kind") == "ok")
        n = sum(len(p["reviews"]) for p in made)
        print(f"{n} flagged sources have nothing left to settle, and the checker itself found the record to fit. "
              f"Review proposals for them, signed {R['by']}:")
        for path, p in zip(paths, made):
            print(f"  {path}  ({len(p['reviews'])} sources)")
        print("They close nothing until Chris approves them:  python3 ~/gramps-tools/apply_proposals.py --held")
        if n_ok > n:
            print(f"{n_ok - n} more are read as nothing more to find, and are left out: the checker doubted that the record is the person's, "
                  "so it should read them again (export/validator.py --flagged).")
        sys.exit(0)
    count, loose, own = collections.Counter(), [], 0
    for cid in sorted(B["citations"]):
        c = B["citations"][cid]
        look = reading(c, [B["notes"][n] for n in c.get("notes") or [] if n in B["notes"]], R)
        if look:
            count[look["kind"]] += 1
            own += look["by"] == "checker"
            if not look["sorted"]:
                loose.append(f"{cid} ({look['verdict'] or 'no note'}, {look['when'] or '-'})")
    print(f"{sum(count.values())} sources need a look; readings from {R['read'] or '-'} by {R['by'] or '-'}"
          + (f"; {own} in the checker's own words" if own else ""))
    for kind in KINDS:
        if count[kind]:
            print(f"  {count[kind]:4d}  {KINDS[kind]['label']}")
    stale = sorted(set(R["items"]) - {cid for cid, c in B["citations"].items() if flagged(c)})
    if loose:
        print(f"with no reading ({len(loose)}): " + ", ".join(loose))
    if stale:
        print(f"readings no longer needed, the flag is gone ({len(stale)}): " + ", ".join(stale))
