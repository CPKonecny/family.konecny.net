#!/usr/bin/env python3
"""rating_worklist.py — what still has no rating, for the rating pass (applier 0.4.0, 13 Dec 2026).

    python3 tools/rating_worklist.py                       # summary, from data/bundle.json and site/config.json
    python3 tools/rating_worklist.py --csv worklist.csv    # and the list itself, Chris's own line first

Reads only the published bundle, so it covers what the public site shows: people shown in full and their
families. Living people's facts are not in the bundle and are not listed. Three kinds of item:

  rate        a citation with no tier: imported from the Ancestry tree with Gramps' default confidence.
              Karel opens the record on Ancestry and files a "rate" proposal (tier, confidence, caveats; the
              transcription and the image when he has them, which also lets the validator check it).
  cite-fact   a fact shown on the site with no citation at all. Karel files add_citation for the event with the
              record that shows it, or, with no record, the Ancestry tree (tier "tree", confidence 1 at most).
  cite-family a family shown in full with no source for who belongs to it. add_citation with "family".

Citations that already have a tier and an image or a transcription, and are not yet reviewed, are the
validator's: they are counted here, not listed (python3 export/validator.py --all --apply on the server).

Standard library only.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
HIDDEN = {"_AMTID", "_MTTAG", "_ORIG"}                      # as site/build.py: never shown
NOT_FACTS = {"research note", "spouse order research note", "aka"}


def bare(e: dict) -> bool:
    """An Ancestry 'deceased' marker: shown nowhere, so there is nothing to rate."""
    return not (e.get("date") or e.get("place") or e.get("description") or e.get("citations") or e.get("notes"))


def is_fact(e: dict) -> bool:
    return e["type"] not in HIDDEN and e["type"].lower() not in NOT_FACTS and not bare(e)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bundle", default=os.path.join(ROOT, "data", "bundle.json"))
    ap.add_argument("--config", default=os.path.join(ROOT, "site", "config.json"))
    ap.add_argument("--csv", help="write the list here")
    args = ap.parse_args(argv)
    b = json.load(open(args.bundle, encoding="utf-8"))
    cfg = json.load(open(args.config, encoding="utf-8"))
    P, F, E, C, S = b["people"], b["families"], b["events"], b["citations"], b["sources"]

    # Chris's own line: him and every ancestor the bundle shows, by generation
    gen, todo = {}, [(cfg.get("root_person"), 0)]
    while todo:
        pid, g = todo.pop(0)
        if not pid or pid in gen or pid not in P:
            continue
        gen[pid] = g
        for fid in P[pid].get("parents", []):
            f = F.get(fid) or {}
            todo += [(x, g + 1) for x in (f.get("father"), f.get("mother")) if x]

    full = {pid for pid, p in P.items() if p.get("status") == "full"}
    owners = {}                                              # event -> the people it is about
    for pid in full:
        for r in P[pid].get("events", []):
            owners.setdefault(r["ref"], set()).add(pid)
    for f in F.values():
        if f.get("status") != "full":
            continue
        for r in f.get("events", []):
            owners.setdefault(r["ref"], set()).update(x for x in (f.get("father"), f.get("mother")) if x)

    def name(pid):
        p = P.get(pid) or {}
        return (p.get("name") or {}).get("display", pid)

    def line_rank(people):
        g = [gen[x] for x in people if x in gen]
        return (0, min(g)) if g else (1, 0)

    def who(people):
        return "; ".join(f"{x} {name(x)}" for x in sorted(people))

    rows = []
    for c in C.values():
        if c.get("tier"):
            continue
        people = set()
        for o in c.get("cited_by", []):
            if o["type"] == "person":
                people.add(o["id"])
            elif o["type"] == "event":
                people |= owners.get(o["id"], set())
            elif o["type"] == "family":
                f = F.get(o["id"]) or {}
                people |= {x for x in (f.get("father"), f.get("mother")) if x}
        facts = ", ".join(f"{o['id']} {E[o['id']]['type']}" if o["type"] == "event" and o["id"] in E else f"{o['id']} ({o['type']})"
                          for o in c.get("cited_by", []))
        rows.append({"kind": "rate", "id": c["id"], "rank": line_rank(people), "people": who(people), "what": facts,
                     "source": (S.get(c.get("source")) or {}).get("title", ""), "page": c.get("page", ""),
                     "now": f"no tier, confidence {c.get('confidence')} (Gramps default)",
                     "evidence": "image" if c.get("media") else ("notes" if c.get("notes") else "none")})
    for e in E.values():
        people = owners.get(e["id"], set())
        if not people or e.get("citations") or not is_fact(e):
            continue
        d = (e.get("date") or {}).get("text") or ""
        rows.append({"kind": "cite-fact", "id": e["id"], "rank": line_rank(people), "people": who(people),
                     "what": " ".join(x for x in (e["type"], d) if x), "source": "", "page": "", "now": "no source",
                     "evidence": ""})
    for f in F.values():
        if f.get("status") != "full" or f.get("citations"):
            continue
        people = {x for x in (f.get("father"), f.get("mother")) if x}
        kids = [c["ref"] for c in f.get("children", [])]
        rows.append({"kind": "cite-family", "id": f["id"], "rank": line_rank(people), "people": who(people),
                     "what": (f"{len(kids)} child(ren): " + ", ".join(name(k) for k in kids[:6]) + (" …" if len(kids) > 6 else ""))
                     if kids else "the couple, no children recorded",
                     "source": "", "page": "", "now": "no source for who belongs to it", "evidence": ""})
    rows.sort(key=lambda r: (r["rank"], {"cite-family": 0, "rate": 1, "cite-fact": 2}[r["kind"]], r["id"]))

    validator = sum(1 for c in C.values() if c.get("tier") and c.get("review") == "unreviewed" and (c.get("media") or c.get("notes")))
    kinds = {k: [r for r in rows if r["kind"] == k] for k in ("rate", "cite-fact", "cite-family")}
    on_line = {k: sum(1 for r in v if r["rank"][0] == 0) for k, v in kinds.items()}
    print(f"rating worklist from {os.path.relpath(args.bundle)} (exported {b.get('meta', {}).get('generated', '?')})")
    print(f"  rate         {len(kinds['rate']):4d} citations with no tier ({on_line['rate']} on Chris's line)")
    print(f"  cite-fact    {len(kinds['cite-fact']):4d} facts on the site with no source ({on_line['cite-fact']} on Chris's line)")
    print(f"  cite-family  {len(kinds['cite-family']):4d} families with no source for who belongs to them ({on_line['cite-family']} on Chris's line)")
    print(f"  validator    {validator:4d} citations with a tier and an image or transcription, not yet checked")
    print(f"  total for Karel: {len(rows)}")
    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["order", "line", "kind", "id", "people", "what", "source", "page", "now", "evidence on the citation"])
            for i, r in enumerate(rows, 1):
                line = f"Chris's line, generation {r['rank'][1]}" if r["rank"][0] == 0 else "other"
                w.writerow([i, line, r["kind"], r["id"], r["people"], r["what"], r["source"], r["page"], r["now"], r["evidence"]])
        print(f"wrote {len(rows)} rows to {args.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
