#!/usr/bin/env python3
"""
checks.py — consistency checks on the published bundle (data/bundle.json).

The site build runs these on every night's export and shows the result at /research/health/, so a date that
cannot be right, a person shown as living who died long ago, or a town recorded eight different ways is on a
list the next morning instead of waiting to be noticed. They read only what the site already publishes:
living people are a name and family links, children under 18 are not named, and neither is ever the subject
of a finding (one check, "shown as living", lists people who are certainly dead).

    python3 site/checks.py                 # the report as text
    python3 site/checks.py --csv out.csv   # the same as a worklist
    python3 site/checks.py --bundle path/to/bundle.json

Nothing here changes anything. Each finding says what a proposal file would have to do (tools/PROPOSALS.md).
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import os
import re
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))

# key -> (title, what it means, level). Levels: "fix" cannot be right as it stands; "look" is probably a
# conflict between two records and wants a decision; "tidy" is housekeeping that makes the site read better.
CHECKS = collections.OrderedDict([
    ("order", ("Dates in the wrong order",
               "A death before a birth, a burial before a death, a baptism before a birth, or an event dated "
               "after the person died.", "fix")),
    ("parents", ("A parent too young, too old or no longer alive",
                 "A child born when the mother was under 14 or over 50, the father under 15 or over 75, or "
                 "after a parent's death.", "fix")),
    ("marriage", ("A marriage that does not fit the couple's dates",
                  "Married before 15, or dated after one of the two had died.", "fix")),
    ("roles", ("Father and mother the wrong way round",
               "The family records a woman as the father or a man as the mother.", "fix")),
    ("living", ("Shown as living, but certainly not",
                "No death or dates are on record, so the site shows a name only, as it does for the living. "
                "A husband, wife or child born long ago says otherwise. A death or a burial, with its "
                "source, puts the page right.", "fix")),
    ("twice", ("Two dates on record for one birth or death",
               "Two records disagree and both dates were kept, as they should be: that is evidence. What "
               "wants a look is which of the two the page shows as the main date, and whether anyone has "
               "said why they differ. The same event entered twice is simply merged.", "look")),
    ("spacing", ("Brothers and sisters born too close together",
                 "Two children of one mother born less than nine months apart, and not on the same day.",
                 "look")),
    ("datetext", ("A date the database cannot read",
                  "The date is stored as text (another language, or a range) and cannot be sorted or shown "
                  "on the map and lifelines.", "tidy")),
    ("names", ("Something other than the name in the name",
               "A nickname in quotes, another name in brackets, a rank or a generation number sits in "
               "the name itself, or in the field meant for Jr., Sr. and III. A nickname has its own "
               "field and a married name is an alternate name.", "tidy")),
    ("unlinked", ("Linked to no one",
                  "The person has no parents, partner or children in the tree.", "tidy")),
    ("undated", ("Shown in full with no dates at all",
                 "Neither a birth nor a death year is on record. A year estimated from a marriage or a "
                 "child's birth (marked “about”) places the person on the map and the lifelines.", "tidy")),
    ("nosource", ("A direct ancestor's birth or death with no source",
                  "On the line from the starting person back, a birth or death is recorded with nothing "
                  "cited for it.", "look")),
    ("coords", ("Places the map cannot find",
                "The place has no coordinates, so events there are missing from the map.", "tidy")),
    ("variants", ("One town recorded many ways",
                  "The same town has several place records (with and without the county, “USA” against "
                  "“United States”). New proposals should reuse the commonest form exactly; the records "
                  "already there can only be merged in the research database itself.", "tidy")),
])
LEVEL_ORDER = {"fix": 0, "look": 1, "tidy": 2}
LEVEL_LABEL = {"fix": "cannot be right", "look": "needs a decision", "tidy": "housekeeping"}

POST_DEATH_OK = {"Burial", "Cremation", "Probate", "Will", "Death", "Cause Of Death", "Research Note",
                 "Research note", "Spouse Order Research Note", "AKA", "_AMTID", "_MTTAG", "_ORIG"}
_SUFFIX_OK = re.compile(r"^(jr|sr|junior|senior|esq|[ivx]{1,4}|\d(st|nd|rd|th))\.?$", re.I)
_RANK = re.compile(r"\b(Capt|Captain|Rev|Reverend|Dr|Lt|Lieut|Lieutenant|Col|Colonel|Maj|Major|Gen|Sgt|Deacon|Elder|"
                   r"Mrs|Mr|Miss)\b\.?")
_SUPERS = re.compile(r"[\u2070-\u2079\u00b9\u00b2\u00b3]")


def name_clutter(n: dict) -> list[tuple[str, str]]:
    """What sits in a name that is not the name: [(what, what a proposal would do)]. Jr., Sr. and III in the
    suffix field are where they belong and are not reported."""
    first, sur, suf = (n.get("first") or "").strip(), (n.get("surname") or "").strip(), (n.get("suffix") or "").strip()
    both, out = f"{first} {sur}", []
    if re.search(r"[\"“”„]", both):
        out.append(("a nickname in quotes", "update_person: first_name without it, and nickname for what was in quotes"))
    if re.search(r"[()\[\]]", both):
        out.append(("another name in brackets", "update_person: the birth name in first_name and surname, the other name "
                    "as married_surname or also_known_as"))
    if _SUPERS.search(both):
        out.append(("a generation number", "update_person: first_name or surname without the number"))
    if " " in first and _RANK.search(first):          # "Capt. John", not a man whose given name is Major or Elder
        out.append(("a rank or title in the first name", "update_person: first_name without it; say the rank in a note "
                    "(the applier has no title field)"))
    if re.search(r"\b(Jr|Sr|Esq)\b\.?|\s(II|III|IV)$", both):
        out.append(("Jr., Sr. or a numeral outside the suffix field", "update_person: move it to suffix"))
    if suf and not _SUFFIX_OK.match(suf):
        if re.search(r"[()\[\]]", suf):
            out.append((f"“{suf}” in the suffix field", "update_person: an empty suffix, and the name in brackets as "
                        "married_surname or also_known_as"))
        else:
            out.append((f"“{suf}” in the suffix field", "update_person: an empty suffix (it is for Jr., Sr. and III); say "
                        "a rank in a note (the applier has no title field)"))
    return out


_STREET = re.compile(r"\b(st|street|ave|avenue|rd|road|blvd|boulevard|dr|drive|ln|lane|ct|court)\.?$", re.I)


def fold(s: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFD", s or "") if not unicodedata.combining(ch)).lower()


def town_of(name: str) -> str:
    """The town a place record is in ("Chicago Ward 7, Cook, Illinois, USA" is Chicago). Same rule as the map."""
    parts = [x.strip() for x in (name or "").split(",") if x.strip()]
    first = parts[0] if parts else ""
    first = re.sub(r"^(house|čp\.?|č\.\s*p\.?)\s*\d+[a-z]?\s+", "", first, flags=re.I)
    first = re.sub(r"\s*\(.*\)$", "", first)
    first = re.sub(r"\s+(house|ward|precinct|district|čp\.?|č\.\s*p\.?)\s*\d+[a-z]?$", "", first, flags=re.I)
    first = re.sub(r"\s+\d+[a-z]?$", "", first)
    if (re.match(r"^\d", first) or _STREET.search(first)
            or re.match(r"^(house|čp\.?|č\.\s*p\.?)?$", first, re.I)) and len(parts) > 1:
        first = parts[1]
    return first


class Checker:
    def __init__(self, bundle: dict, root: str | None = None, today_year: int | None = None):
        self.B = bundle
        self.P, self.F, self.E = bundle["people"], bundle["families"], bundle["events"]
        self.PL, self.C = bundle["places"], bundle["citations"]
        self.root = root
        try:
            self.year = today_year or int(str(bundle.get("meta", {}).get("today", ""))[:4])
        except ValueError:
            self.year = 2026
        self.out: list[dict] = []

    # -- helpers ---------------------------------------------------------- #
    @staticmethod
    def name(p: dict) -> str:
        return p["name"]["display"]

    @staticmethod
    def full(p: dict | None) -> bool:
        return bool(p) and p.get("status") == "full"

    @staticmethod
    def _vital(p: dict, key: str) -> dict:
        return p.get(key) or {}

    def by(self, p: dict | None):
        return self._vital(p, "birth").get("year") if p else None

    def dy(self, p: dict | None):
        return self._vital(p, "death").get("year") if p else None

    @staticmethod
    def _date(x: dict | None) -> dict:
        return (x or {}).get("date") or {}

    def own_events(self, p: dict):
        for ref in p.get("events", []):
            e = self.E.get(ref["ref"])
            if e and ref.get("role") in (None, "Primary"):
                yield e

    def add(self, key: str, text: str, people=(), family=None, place=None, hint: str = "", events=()):
        self.out.append({"check": key, "level": CHECKS[key][2], "text": text, "people": list(people),
                         "family": family, "place": place, "hint": hint, "events": list(events)})

    def doubles(self, p: dict, kind: str, evs: list):
        """Several events of one kind on one person: entered twice, once less exactly, or two records that disagree."""
        nm, pid = self.name(p), p["id"]
        vital = kind in ("Birth", "Death")
        same = collections.defaultdict(list)
        for e in evs:
            same[(e["date"].get("text"), None if vital else e.get("place"))].append(e)
        for (text, _place), twins in same.items():
            if len(twins) > 1:
                self.add("twice", f"{nm}: the same {kind.lower()} ({text}) is recorded {len(twins)} times.", [pid],
                         events=[e["id"] for e in twins],
                         hint="the same event entered twice: merge_event with keep (the fuller, better-sourced one) and drop")
        if not vital or len(same) < 2:
            return
        one = sorted((twins[0] for twins in same.values()), key=lambda e: (e["date"].get("sort") or 0, e["date"].get("text") or ""))

        def fits(a, b):          # the same day, one of them given less exactly ("1895" and "12 May 1895")
            return all(a.get(k) == b.get(k) or a.get(k) is None or b.get(k) is None for k in ("year", "month", "day")) \
                and a.get("year") == b.get("year")
        texts = " and as ".join(e["date"].get("text") or "?" for e in one)
        if all(fits(a["date"], b["date"]) for a in one for b in one):
            self.add("twice", f"{nm}: {kind.lower()} recorded as {texts}: one date, once less exactly.", [pid],
                     events=[e["id"] for e in one],
                     hint="one date given twice, once less exactly: merge_event with keep (the exact one), drop and "
                          "allow_different")
        else:
            self.add("twice", f"{nm}: {kind.lower()} recorded as {texts}.", [pid], events=[e["id"] for e in one],
                     hint="two records that disagree: both stay. Make the better-sourced one the main date "
                          "(update_person, prefer_event) and say in a note or on a research card why they differ")

    # -- the checks ------------------------------------------------------- #
    def people_dates(self):
        for p in self.P.values():
            if not self.full(p):
                continue
            pid, nm = p["id"], self.name(p)
            b, d = self._vital(p, "birth"), self._vital(p, "death")
            bd, dd = self._date(b), self._date(d)
            by, dy = self.by(p), self.dy(p)
            if by and dy and dy < by:
                self.add("order", f"{nm}: died {dy}, born {by}.", [pid],
                         hint="update_event on the date that is wrong, citing the record")
            if not by and not dy:
                self.add("undated", f"{nm}: no birth or death year.", [pid],
                         hint="add_event Birth with date_quality about, citing the record the estimate rests on (a marriage, "
                              "a child's birth)")
            kinds = collections.defaultdict(list)
            for e in self.own_events(p):
                ed = e.get("date") or {}
                t = e["type"]
                if ed.get("modifier") == "text" or re.search(r"[A-Z]{3,}", ed.get("text") or ""):
                    self.add("datetext", f"{nm}: {t.lower()} date stored as “{ed.get('text')}”.", [pid], events=[e["id"]],
                             hint="update_event with the date as 1891, 1891-07 or 1891-07-27. The applier has no ranges: a "
                                  "span becomes its first year, with the span in the description")
                y = ed.get("year")
                if not y:
                    continue
                kinds[t].append(e)
                if dy and y > dy and t not in POST_DEATH_OK:
                    self.add("order", f"{nm}: {t.lower()} dated {ed.get('text')}, after the death in {dy}.", [pid],
                             hint="check whether the record belongs to a namesake; update_event or move it")
                if by and y < by and t != "Birth" and t not in POST_DEATH_OK:
                    self.add("order", f"{nm}: {t.lower()} dated {ed.get('text')}, before the birth in {by}.", [pid],
                             hint="check whether the record belongs to a namesake; update_event or move it")
                s = ed.get("sort")
                if t in ("Burial", "Cremation") and dd.get("sort") and s and s < dd["sort"] and ed.get("day") and dd.get("day"):
                    self.add("order", f"{nm}: buried {ed.get('text')}, died {dd.get('text')}.", [pid],
                             hint="one of the two dates is misread; update_event citing the record")
                if t in ("Baptism", "Christening") and bd.get("sort") and s and s < bd["sort"] and ed.get("day") and bd.get("day"):
                    self.add("order", f"{nm}: baptized {ed.get('text')}, born {bd.get('text')}.", [pid],
                             hint="one of the two dates is misread; update_event citing the record")
            for t, evs in kinds.items():
                if len(evs) > 1:
                    self.doubles(p, t, evs)
            for what, hint in name_clutter(p["name"]):
                self.add("names", f"{nm}: {what}.", [pid], hint=hint)
            if not p.get("parents") and not p.get("families"):
                self.add("unlinked", f"{nm}", [pid],
                         hint="add_family or update_family (add_children, set.father, set.mother), with the record that shows "
                              "the link")

    def families(self):
        for f in self.F.values():
            fa, mo = self.P.get(f.get("father") or ""), self.P.get(f.get("mother") or "")
            kids = [self.P[c["ref"]] for c in f.get("children", []) if c["ref"] in self.P]
            kids = [k for k in kids if self.full(k)]
            fid = f["id"]
            if self.full(fa) and fa.get("gender") == "F":
                self.add("roles", f"{self.name(fa)} is recorded as the father.", [fa["id"]], family=fid,
                         hint="update_family with set.father and set.mother the other way round swaps them; if the sex is what is "
                              "wrong, update_person with set.gender")
            if self.full(mo) and mo.get("gender") == "M":
                self.add("roles", f"{self.name(mo)} is recorded as the mother.", [mo["id"]], family=fid,
                         hint="update_family with set.father and set.mother the other way round swaps them; if the sex is what is "
                              "wrong, update_person with set.gender")
            for k in kids:
                kb = self.by(k)
                if not kb:
                    continue
                if self.full(mo) and self.by(mo) and not 14 <= kb - self.by(mo) <= 50:
                    self.add("parents", f"{self.name(mo)} (born {self.by(mo)}) would be {kb - self.by(mo)} at the birth of "
                             f"{self.name(k)} ({kb}).", [mo["id"], k["id"]], family=fid,
                             hint="a namesake or a wrong generation: check both births against their records")
                if self.full(fa) and self.by(fa) and not 15 <= kb - self.by(fa) <= 75:
                    self.add("parents", f"{self.name(fa)} (born {self.by(fa)}) would be {kb - self.by(fa)} at the birth of "
                             f"{self.name(k)} ({kb}).", [fa["id"], k["id"]], family=fid,
                             hint="a namesake or a wrong generation: check both births against their records")
                if self.full(mo) and self.dy(mo) and kb > self.dy(mo):
                    self.add("parents", f"{self.name(k)} was born in {kb}, after the death of the mother, "
                             f"{self.name(mo)}, in {self.dy(mo)}.", [mo["id"], k["id"]], family=fid,
                             hint="the child belongs to a later marriage, or one date is wrong")
                if self.full(fa) and self.dy(fa) and kb > self.dy(fa) + 1:
                    self.add("parents", f"{self.name(k)} was born in {kb}, more than a year after the death of the "
                             f"father, {self.name(fa)}, in {self.dy(fa)}.", [fa["id"], k["id"]], family=fid,
                             hint="the child belongs to another family, or one date is wrong")
            dated = sorted((k for k in kids if self._date(self._vital(k, "birth")).get("sort")
                            and self._date(self._vital(k, "birth")).get("day")),
                           key=lambda k: k["birth"]["date"]["sort"])
            for a, b in zip(dated, dated[1:]):
                gap = b["birth"]["date"]["sort"] - a["birth"]["date"]["sort"]
                if 1 < gap < 270:
                    self.add("spacing", f"{self.name(a)} ({a['birth']['date']['text']}) and {self.name(b)} "
                             f"({b['birth']['date']['text']}) are {gap} days apart.", [a["id"], b["id"]], family=fid,
                             hint="one birth date is a baptism or a misreading, or they are not both this couple's children")
            if f.get("status") != "full":
                continue
            for ref in f.get("events", []):
                e = self.E.get(ref["ref"])
                ed = (e or {}).get("date") or {}
                if not e or e["type"] != "Marriage" or not ed.get("year"):
                    continue
                my = ed["year"]
                for who in (fa, mo):
                    if not self.full(who):
                        continue
                    if self.by(who) and my - self.by(who) < 15:
                        self.add("marriage", f"{self.name(who)} (born {self.by(who)}) married in {my}, aged "
                                 f"{my - self.by(who)}.", [who["id"]], family=fid,
                                 hint="check the birth and the marriage against their records")
                    if self.dy(who) and my > self.dy(who):
                        self.add("marriage", f"{self.name(who)} died in {self.dy(who)}; the marriage is dated {my}.",
                                 [who["id"]], family=fid, hint="check the death and the marriage against their records")

    def presumed_dead(self):
        """Shown by name only, but a husband, wife or child born long ago means the person cannot be living."""
        limit = self.year - 110
        for p in self.P.values():
            if p.get("status") != "living" or p.get("minor"):
                continue
            bounds = []          # (year by which the person was certainly born, why)
            for fid in p.get("families", []):
                f = self.F.get(fid) or {}
                sp = self.P.get((f.get("mother") if f.get("father") == p["id"] else f.get("father")) or "")
                if self.full(sp) and self.by(sp):
                    bounds.append((self.by(sp) + 15, f"married to {self.name(sp)}, born {self.by(sp)}"))
                for c in f.get("children", []):
                    k = self.P.get(c["ref"])
                    if self.full(k) and self.by(k):
                        bounds.append((self.by(k) - 14, f"parent of {self.name(k)}, born {self.by(k)}"))
                    elif self.full(k) and self.dy(k):
                        bounds.append((self.dy(k) - 14, f"parent of {self.name(k)}, who died in {self.dy(k)}"))
            if not bounds:
                continue
            year, why = min(bounds)
            if year <= limit:
                self.add("living", f"{self.name(p)}: {why}.", [p["id"]],
                         hint="add_event Death or Burial with its source. When no record can be found, one line under "
                              "deceased in export/overrides.json settles it (Chris or Claude)")

    def direct_line(self):
        if not self.root or self.root not in self.P:
            return
        seen, queue = {self.root}, [self.root]
        while queue:
            p = self.P[queue.pop(0)]
            for fid in p.get("parents", [])[:1]:
                f = self.F.get(fid) or {}
                for k in ("father", "mother"):
                    par = f.get(k)
                    if par and par in self.P and par not in seen:
                        seen.add(par)
                        queue.append(par)
        for pid in sorted(seen):
            p = self.P[pid]
            if not self.full(p):
                continue
            missing, evs = [], []
            for key, word in (("birth", "birth"), ("death", "death")):
                ev = self.E.get(self._vital(p, key).get("event") or "")
                if ev and self._date(ev).get("year") and not ev.get("citations"):
                    missing.append(word)
                    evs.append(ev["id"])
            if missing:
                self.add("nosource", f"{self.name(p)}: {' and '.join(missing)}.", [pid],
                         hint="add_citation with event_gramps_id. If the Ancestry tree is all there is, cite it at tier "
                              "tree, confidence 1, so the page says so", events=evs)

    def places(self):
        used = collections.Counter(e.get("place") for e in self.E.values() if e.get("place"))
        groups = collections.defaultdict(list)
        for pl in self.PL.values():
            if not used.get(pl["id"]):
                continue
            if pl.get("lat") in (None, "") or pl.get("long") in (None, ""):
                self.add("coords", f"{pl.get('display') or pl['name']} ({used[pl['id']]} event"
                         f"{'s' if used[pl['id']] != 1 else ''}).", place=pl["id"],
                         hint="run export/geocode_backfill.py on the server, or reuse an existing place name")
            parts = [x.strip() for x in pl["name"].split(",") if x.strip()]
            region = fold(parts[-2] if len(parts) > 2 else (parts[-1] if len(parts) > 1 else ""))
            groups[(fold(town_of(pl["name"])), region[:4])].append(pl)
        by_town = collections.defaultdict(list)
        for (town, _region), pls in groups.items():
            by_town[town].extend(pls)
        for town, pls in sorted(by_town.items(), key=lambda kv: -len(kv[1])):
            names = sorted({pl["name"] for pl in pls})
            if town and len(names) >= 4:
                best = max(pls, key=lambda pl: used[pl["id"]])
                self.add("variants", f"{town_of(best['name'])}: {len(names)} place records. Most used: “{best['name']}”.",
                         place=best["id"], hint="in new proposals give the place exactly as the most used record has it. Merging the "
                         "records already there is done in Gramps itself (Chris): the applier has no place merge")

    def run(self) -> list[dict]:
        self.people_dates()
        self.families()
        self.presumed_dead()
        self.direct_line()
        self.places()
        order = list(CHECKS)
        self.out.sort(key=lambda r: (LEVEL_ORDER[r["level"]], order.index(r["check"]), fold(r["text"])))
        return self.out


def run_checks(bundle: dict, root: str | None = None, today_year: int | None = None) -> list[dict]:
    return Checker(bundle, root=root, today_year=today_year).run()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Consistency checks on the published bundle.")
    ap.add_argument("--bundle", default=os.path.join(ROOT, "data", "bundle.json"))
    ap.add_argument("--config", default=os.path.join(HERE, "config.json"))
    ap.add_argument("--csv", help="write the findings to this file as a worklist")
    ap.add_argument("--level", choices=list(LEVEL_ORDER), help="only this level and worse")
    args = ap.parse_args(argv)
    with open(args.bundle, encoding="utf-8") as f:
        bundle = json.load(f)
    root = None
    if os.path.exists(args.config):
        with open(args.config, encoding="utf-8") as f:
            root = json.load(f).get("root_person")
    rows = run_checks(bundle, root=root)
    if args.level:
        rows = [r for r in rows if LEVEL_ORDER[r["level"]] <= LEVEL_ORDER[args.level]]
    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["level", "check", "finding", "people", "family", "place", "events", "what a proposal would do"])
            for r in rows:
                w.writerow([r["level"], CHECKS[r["check"]][0], r["text"], " ".join(r["people"]), r["family"] or "",
                            r["place"] or "", " ".join(r["events"]), r["hint"]])
        print(f"checks: {len(rows)} findings written to {args.csv}")
        return 0
    count = collections.Counter(r["check"] for r in rows)
    for key, (title, what, level) in CHECKS.items():
        if not count.get(key):
            continue
        print(f"\n{title} — {count[key]} ({LEVEL_LABEL[level]})\n  {what}")
        for r in rows:
            if r["check"] == key:
                ids = " ".join(x for x in (*r["people"], r["family"], r["place"], *r["events"]) if x)
                print(f"  - {r['text']}  [{ids}]")
    print(f"\nchecks: {len(rows)} findings; " + ", ".join(
        f"{sum(1 for r in rows if r['level'] == lv)} {LEVEL_LABEL[lv]}" for lv in LEVEL_ORDER))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:                  # piped into head or less and cut short: not an error
        try:
            sys.stdout.close()
        except OSError:
            pass
        os._exit(0)
