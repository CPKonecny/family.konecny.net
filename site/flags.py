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

Nothing here changes the stamp or the database: a flag is cleared there, by a person. With no reading the page
says only what the checker's verdict allows.

    python3 site/flags.py data/bundle.json content        # the count by kind, and what is not sorted
"""
from __future__ import annotations

import collections
import json
import os
import re
import sys

NOTE_HEAD = re.compile(r"^Validator \((?P<model>[^,)]*),\s*(?P<when>\d{4}-\d{2}-\d{2})\):\s*(?P<verdict>[a-z-]+)\b")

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
                   "until someone passes them."},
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
PASS = "It stays marked until someone passes it."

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


def checker_note(notes) -> dict | None:
    """The checker's latest note among a citation's notes: {id, when, verdict, model}."""
    best = None
    for n in notes or []:
        m = NOTE_HEAD.match((n.get("text") or "").lstrip())
        if m and (best is None or m["when"] >= best["when"]):
            best = {"id": n.get("id"), "when": m["when"], "verdict": m["verdict"], "model": m["model"].strip()}
    return best


def _sentence(reasons: list) -> str:
    parts = [WHY[c] for c in reasons]
    if len(parts) == 1:
        text = parts[0]
    elif any("," in x or ":" in x for x in parts[:-1]):      # a part with a comma of its own: semicolons between
        text = "; it ".join(parts[:-1]) + "; and it " + parts[-1]
    elif len(parts) == 2:
        text = f"{parts[0]}, and {parts[1]}"
    else:
        text = ", ".join(parts[:-1]) + ", and " + parts[-1]
    return "The record " + text + ". " + PASS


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


def reading(cit: dict, notes, readings: dict | None) -> dict | None:
    """For a citation stamped "needs a look": {kind, label, text, sorted, verdict, when}. None when it is not."""
    if not flagged(cit):
        return None
    note = checker_note(notes)
    r = ((readings or {}).get("items") or {}).get(cit["id"])
    if r and note and r["note"] == note["when"]:
        kind = r["kind"]
        text = _sentence(r["why"]) if kind == "ok" else r["settle"]
        done = True
    else:
        kind, text = BY_VERDICT.get(note["verdict"], NO_NOTE) if note else NO_NOTE
        done = False
    return {"kind": kind, "label": KINDS[kind]["label"], "text": text, "sorted": done,
            "why": list(r["why"]) if done and kind == "ok" else [],
            "verdict": note["verdict"] if note else None, "when": note["when"] if note else None}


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


if __name__ == "__main__":
    bundle_path = sys.argv[1] if len(sys.argv) > 1 else "data/bundle.json"
    content = sys.argv[2] if len(sys.argv) > 2 else "content"
    with open(bundle_path, encoding="utf-8") as f:
        B = json.load(f)
    R = load(os.path.join(content, "research", "flags.json"), warn=lambda m: print("warning:", m))
    count, loose = collections.Counter(), []
    for cid in sorted(B["citations"]):
        c = B["citations"][cid]
        look = reading(c, [B["notes"][n] for n in c.get("notes") or [] if n in B["notes"]], R)
        if look:
            count[look["kind"]] += 1
            if not look["sorted"]:
                loose.append(f"{cid} ({look['verdict'] or 'no note'}, {look['when'] or '-'})")
    print(f"{sum(count.values())} sources need a look; readings from {R['read'] or '-'} by {R['by'] or '-'}")
    for kind in KINDS:
        if count[kind]:
            print(f"  {count[kind]:4d}  {KINDS[kind]['label']}")
    stale = sorted(set(R["items"]) - {cid for cid, c in B["citations"].items() if flagged(c)})
    if loose:
        print(f"with no reading ({len(loose)}): " + ", ".join(loose))
    if stale:
        print(f"readings no longer needed, the flag is gone ({len(stale)}): " + ", ".join(stale))
