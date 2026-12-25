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
    python3 site/checks.py --frontier      # the edge of the tree: direct ancestors with a parent still to find
    python3 site/checks.py --bundle path/to/bundle.json

Three of the checks are worklists, not errors (site update 25f): a parent link that rests only on an online tree
or Find a Grave, a direct ancestor with no original record behind them, and an index or a memorial cited beside
the record it led to. They share one rule for what a citation counts as (kind_of, below), which is the tier the
person pages show, estimated where none is set.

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
# conflict between two records and wants a decision; "work" is a worklist of where the evidence is thin, with
# nothing in it known to be wrong; "tidy" is housekeeping that makes the site read better.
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
    ("tree-parent", ("A parent link that rests only on an online tree or Find a Grave",
                     "Everything cited for who the child's parents are (on the family, on the child, on the child's "
                     "birth or baptism) is an online family tree or a Find a Grave memorial. Those lead to a record; "
                     "they are not the record. A link with nothing cited at all is not in this list.", "look")),
    ("confirmed-no-original", ("On the direct line, or rated high, with no original record",
                               "A person on the line back from the starting person, or one with a source rated "
                               "high or very high, for whom no original record is cited anywhere: not for the "
                               "person, for any of their events, or for their marriages. A source with no tier "
                               "counts as its page shows it. This is where to look next, the nearest generation "
                               "first; it does not say that anything is wrong.", "work")),
    ("derivative-alongside-original", ("An index, Find a Grave or a tree cited beside the original record",
                                       "A fact, or the sources given for a person as a whole, cites an original "
                                       "record and also an index entry, a Find a Grave memorial or an online tree. "
                                       "Often the second is how the record was found and adds nothing; sometimes "
                                       "it holds what the record does not (a gravestone's dates, a parent's name). "
                                       "Nothing is taken off automatically: this is a list to read through.",
                                       "work")),
    ("coords", ("Places the map cannot find",
                "The place has no coordinates, so events there are missing from the map.", "tidy")),
    ("variants", ("One town recorded many ways",
                  "The same town has several place records (with and without the county, “USA” against "
                  "“United States”). New proposals should reuse the commonest form exactly; the records "
                  "already there can only be merged in the research database itself.", "tidy")),
])
LEVEL_ORDER = {"fix": 0, "look": 1, "work": 2, "tidy": 3}
LEVEL_LABEL = {"fix": "cannot be right", "look": "needs a decision", "work": "worklist", "tidy": "housekeeping"}

BIRTH_LIKE = ("Birth", "Baptism", "Christening")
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


# ----------------------------------------------------------------------------- #
# what a citation counts as
# ----------------------------------------------------------------------------- #
# The tiers a citation can carry, strongest first, and the words an import or an older proposal used for them.
TIERS = ("record", "index", "compiled", "tree", "oral", "ai-draft")
TIER_ALIASES = {"published": "compiled", "hint": "tree", "newspaper": "record", "member-tree": "tree", "ai": "ai-draft"}
_REC_KEYS = ("census", "passenger", "crew list", "draft registration", "naturalization", "church record", "parish",
             "register", "acta publica", "porta fontium", "drouin", "directories", "lutheran", "certificate",
             "herald", "tribune", "intelligencer", "gazette", "reporter", "times", "newspapers.com)", "obituary,")
_COMPILED_KEYS = ("family histories", "genealogy", "lineage", "mayflower", "marriage records, 1560", "great migration",
                  "torrey", "abstract", "find a grave")
_TREE_KEYS = ("family tree", "member tree", "thrulines", "reunion", "wikitree", "geni.com")


def estimate_tier(title: str, has_image: bool):
    """-> the tier a source's title suggests, or None. Used only for a citation that carries no Tier of its own:
    the person pages show it marked "est.", and the worklists below count the citation the same way."""
    t = (title or "").lower()
    if any(k in t for k in _TREE_KEYS):
        return "tree"
    if any(k in t for k in _COMPILED_KEYS):
        return "compiled"
    if "index" in t:
        return "index"
    if any(k in t for k in _REC_KEYS):
        if "parish" in t or "acta publica" in t or "porta fontium" in t or "drouin" in t:
            return "record"
        return "record" if has_image else "index"
    return None


_GRAVE = re.compile(r"find\s*a\s*grave|findagrave|billiongraves", re.I)
KIND_WORD = {"original": "a record", "index": "an index", "grave": "Find a Grave", "tree": "an online tree",
             "compiled": "a compiled work", "oral": "family memory", "ai-draft": "an AI draft", "": "a source not yet rated"}
KIND_SHORT = {"original": "record", "index": "index", "grave": "Find a Grave", "tree": "tree", "compiled": "compiled",
              "oral": "oral", "ai-draft": "AI draft", "": "not rated"}
LEADS = ("tree", "grave")                  # they point to a record; they are never the basis of a parent link
DERIVATIVES = ("index", "grave", "tree")   # finding aids: what the third worklist looks for beside an original


def kind_of(c: dict, title: str = "") -> str:
    """What a citation counts as, for the worklists: "original", "index", "grave", "tree", "compiled", "oral",
    "ai-draft", or "" when it has no tier and its source's title does not say.

    * original: rated `record` (the record itself, read from its image), or its source marked original by the
      researcher, whatever the title says;
    * grave: a Find a Grave memorial or index, by the source's title and whatever its tier. A newspaper obituary
      that was only transcribed there is not one: it keeps its own tier;
    * otherwise the citation's tier; with no tier, the estimate from the title (estimate_tier), as on its page."""
    tier = TIER_ALIASES.get(c.get("tier"), c.get("tier"))
    rated = tier in TIERS
    if (rated and tier == "record") or str(c.get("source_type") or "").strip().lower() == "original":
        return "original"
    if _GRAVE.search(title or "") and not re.search(r"transcri", title or "", re.I):
        return "grave"
    if not rated:
        tier = estimate_tier(title, bool(c.get("media")))
    return "original" if tier == "record" else (tier or "")


def _conf(c: dict) -> int:
    """A citation's confidence, 0 to 4; anything else counts as 0."""
    try:
        return int(c.get("confidence") or 0)
    except (TypeError, ValueError):
        return 0


def _listed(words: list[str]) -> str:
    """"a", "a and b", "a, b and c"."""
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def ancestors(bundle: dict, root: str | None) -> dict:
    """{person id: (generations back, pedigree number)} for the starting person (0, 1) and everyone they descend
    from, up the family each was born into. The pedigree number is the usual one (the father of n is 2n, the
    mother 2n + 1), so sorting by it gives the nearest generation first and, within one, the father's side first."""
    P, F = bundle["people"], bundle["families"]
    if not root or root not in P:
        return {}
    seen, queue = {root: (0, 1)}, [root]
    while queue:
        pid = queue.pop(0)
        g, n = seen[pid]
        for fid in P[pid].get("parents", [])[:1]:
            f = F.get(fid) or {}
            for i, k in enumerate(("father", "mother")):
                par = f.get(k)
                if par and par in P and par not in seen:
                    seen[par] = (g + 1, 2 * n + i)
                    queue.append(par)
    return seen


def open_slots(bundle: dict, root: str | None) -> list[dict]:
    """The edge of the tree: every direct ancestor shown in full whose father or mother is not on record, the
    nearest generation first. -> [{"person": id, "gen": generations back, "missing": ["father", "mother"]}].
    A living ancestor is never listed: the site says nothing about the living beyond a name."""
    P, F = bundle["people"], bundle["families"]
    rows = []
    for pid, (g, n) in ancestors(bundle, root).items():
        p = P[pid]
        if p.get("status") != "full":
            continue
        f = F.get((p.get("parents") or [""])[0] or "") or {}
        missing = [k for k in ("father", "mother") if not (f.get(k) and f[k] in P)]
        if missing:
            rows.append({"person": pid, "gen": g, "missing": missing, "n": n})
    rows.sort(key=lambda r: (r["gen"], r["n"]))
    for r in rows:
        del r["n"]
    return rows


class Checker:
    def __init__(self, bundle: dict, root: str | None = None, today_year: int | None = None):
        self.B = bundle
        self.P, self.F, self.E = bundle["people"], bundle["families"], bundle["events"]
        self.PL, self.C = bundle["places"], bundle["citations"]
        self.S = bundle.get("sources") or {}
        self.root = root
        self.line = ancestors(bundle, root)          # the direct line: id -> (generations back, pedigree number)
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

    def add(self, key: str, text: str, people=(), family=None, place=None, hint: str = "", events=(), cited=(), rank=0):
        """cited: [(citation id, what it counts as)], for the worklists; rank orders a worklist (lowest first)."""
        self.out.append({"check": key, "level": CHECKS[key][2], "text": text, "people": list(people),
                         "family": family, "place": place, "hint": hint, "events": list(events),
                         "citations": [c for c, _k in cited], "kinds": [k for _c, k in cited], "rank": rank})

    def cited(self, ids) -> list[tuple[str, str]]:
        """[(citation id, what it counts as)] for the ids the bundle holds, each once, in the order given."""
        out, seen = [], set()
        for cid in ids:
            c = self.C.get(cid)
            if c is None or cid in seen:
                continue
            seen.add(cid)
            out.append((cid, kind_of(c, (self.S.get(c.get("source") or "") or {}).get("title") or "")))
        return out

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
        for pid in sorted(self.line):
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

    # -- the worklists: where the evidence is thin ---------------------------- #
    def parent_links(self):
        """tree-parent: a child's link to a father or mother for which only leads are cited (an online tree, a
        Find a Grave memorial). What is cited for the link: the family's own sources, the child's, and those of
        the child's birth or baptism. One finding for each child in each family; a link with nothing cited is
        uncited, not lead-only, and is not listed."""
        for f in self.F.values():
            pars = [q for q in (self.P.get(f.get(k) or "") for k in ("father", "mother")) if self.full(q)]
            if not pars:
                continue
            for ch in f.get("children", []):
                kid = self.P.get(ch["ref"])
                if not self.full(kid):
                    continue
                ids = list(f.get("citations") or []) + list(kid.get("citations") or [])
                for e in self.own_events(kid):
                    if e["type"] in BIRTH_LIKE:
                        ids += e.get("citations") or []
                cited = self.cited(ids)
                if not cited or any(k not in LEADS for _c, k in cited):
                    continue
                word = {"M": "son", "F": "daughter"}.get(kid.get("gender"), "child")
                kinds = list(dict.fromkeys(k for _c, k in cited))
                self.add("tree-parent", f"{self.name(kid)}: {word} of {_listed([self.name(q) for q in pars])}. The link "
                         f"cites only {_listed([KIND_WORD[k] for k in kinds])}.", [kid["id"]] + [q["id"] for q in pars],
                         family=f["id"], cited=cited,
                         hint="add_citation with family, citing a record that names the parents (a baptism, a birth or death "
                              "certificate, a census that gives the relationship). Until one is found the link is a lead: "
                              "name the record that would settle it on a research card (deciding_record)")

    def no_original(self):
        """confirmed-no-original: someone the tree leans on (a direct ancestor of the starting person, or anyone
        with a source rated high or very high) for whom no original record is cited: not for the person, for an
        event of theirs, for a family they head or for its events."""
        order = ("index", "grave", "tree", "compiled", "oral", "ai-draft", "")
        for p in self.P.values():
            if not self.full(p):
                continue
            ids = list(p.get("citations") or [])
            for e in self.own_events(p):
                ids += e.get("citations") or []
            for fid in p.get("families", []):
                f = self.F.get(fid) or {}
                ids += f.get("citations") or []
                for ref in f.get("events") or []:
                    ids += (self.E.get(ref["ref"]) or {}).get("citations") or []
            cited = self.cited(ids)
            if any(k == "original" for _c, k in cited):
                continue
            g = self.line[p["id"]][0] if p["id"] in self.line else None
            best = max([_conf(self.C[c]) for c, _k in cited], default=0)
            if g is None and best < 3:
                continue
            if cited:
                n = collections.Counter(k for _c, k in cited)
                what = (f"{len(cited)} source{'s' if len(cited) != 1 else ''}, none an original record ("
                        + ", ".join(f"{n[k]} {KIND_SHORT[k]}" for k in order if n[k]) + ")")
            else:
                what = "nothing is cited"
            if g is not None:
                where = f"Direct line, {g} generation{'s' if g != 1 else ''} back."
            else:
                where = f"Not on the direct line; a source is rated {'very high' if best >= 4 else 'high'}."
            self.add("confirmed-no-original", f"{self.name(p)}: {what}. {where}", [p["id"]], cited=cited,
                     rank=g if g is not None else 1000,
                     hint="add_citation (with event_gramps_id for a fact) citing the record itself, read from its image; or "
                          "rate, where a citation already there is that record and only lacks its tier and its image. "
                          "Where the original is out of reach, say where it is on a research card")

    def beside_original(self):
        """derivative-alongside-original: one fact, or the sources given for a person as a whole, cites an
        original record and also a finding aid (an index entry, a Find a Grave memorial, an online tree). A
        compiled work beside a record is left alone: a book is cited for what it argues."""
        hint = ("nothing has to be filed. Where the second source says something the record does not, both stay. Where "
                "it says nothing more, the citation can come off that fact in the research database itself (Chris): the "
                "applier has no action that removes a citation")

        def mixed(ids):
            cited = self.cited(ids)
            first = [(c, k) for c, k in cited if k == "original"]
            second = [(c, k) for c, k in cited if k in DERIVATIVES]
            if not first or not second:
                return None, ""
            return first + second, _listed(list(dict.fromkeys(KIND_WORD[k] for _c, k in second)))

        owner = {}                                  # event id -> (the people shown in full it is about, family id)
        for p in self.P.values():
            if self.full(p):
                for e in self.own_events(p):
                    owner.setdefault(e["id"], ([], None))[0].append(p)
        for f in self.F.values():
            who = [q for q in (self.P.get(f.get(k) or "") for k in ("father", "mother")) if self.full(q)]
            for ref in f.get("events") or []:
                if who and ref["ref"] in self.E:
                    owner.setdefault(ref["ref"], (who, f["id"]))
        for eid, (who, fid) in owner.items():
            e = self.E[eid]
            cited, also = mixed(e.get("citations") or [])
            if not cited:
                continue
            what = e["type"].lower()
            if fid and len(who) > 1:
                what += f" to {self.name(who[1])}"
            when = (e.get("date") or {}).get("text")
            self.add("derivative-alongside-original", f"{self.name(who[0])}: {what}{', ' + when if when else ''}, cites a "
                     f"record and also {also}.", [q["id"] for q in who], family=fid, events=[eid], cited=cited, hint=hint)
        for p in self.P.values():
            if not self.full(p):
                continue
            cited, also = mixed(p.get("citations") or [])
            if cited:
                self.add("derivative-alongside-original", f"{self.name(p)}: the sources given for the person as a whole "
                         f"include a record and also {also}.", [p["id"]], cited=cited, hint=hint)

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
        self.parent_links()
        self.no_original()
        self.beside_original()
        self.places()
        order = list(CHECKS)
        self.out.sort(key=lambda r: (LEVEL_ORDER[r["level"]], order.index(r["check"]), r["rank"], fold(r["text"])))
        return self.out


def run_checks(bundle: dict, root: str | None = None, today_year: int | None = None) -> list[dict]:
    return Checker(bundle, root=root, today_year=today_year).run()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Consistency checks on the published bundle.")
    ap.add_argument("--bundle", default=os.path.join(ROOT, "data", "bundle.json"))
    ap.add_argument("--config", default=os.path.join(HERE, "config.json"))
    ap.add_argument("--csv", help="write the findings to this file as a worklist")
    ap.add_argument("--level", choices=list(LEVEL_ORDER), help="only this level and worse")
    ap.add_argument("--frontier", action="store_true",
                    help="list the direct ancestors with a father or mother still to find, nearest generation first")
    args = ap.parse_args(argv)
    with open(args.bundle, encoding="utf-8") as f:
        bundle = json.load(f)
    root = None
    if os.path.exists(args.config):
        with open(args.config, encoding="utf-8") as f:
            root = json.load(f).get("root_person")
    if args.frontier:
        slots = open_slots(bundle, root)
        per = collections.Counter()
        for r in slots:
            per[r["gen"]] += len(r["missing"])
            print(f"gen {r['gen']:>2}  {r['person']}  {bundle['people'][r['person']]['name']['display']}: "
                  f"{' and '.join(r['missing'])} not on record")
        print(f"\nfrontier: {sum(per.values())} parents still to find on {len(slots)} direct ancestors"
              + (" (" + ", ".join(f"generation {g}: {n}" for g, n in sorted(per.items())) + ")" if per else "")
              + ("" if root else "; no root_person in the config, so nobody is on the direct line"))
        return 0
    rows = run_checks(bundle, root=root)
    if args.level:
        rows = [r for r in rows if LEVEL_ORDER[r["level"]] <= LEVEL_ORDER[args.level]]
    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            # the last two columns were added with the worklists; the first eight are as they always were
            w.writerow(["level", "check", "finding", "people", "family", "place", "events", "what a proposal would do",
                        "citations", "key"])
            for r in rows:
                w.writerow([r["level"], CHECKS[r["check"]][0], r["text"], " ".join(r["people"]), r["family"] or "",
                            r["place"] or "", " ".join(r["events"]), r["hint"],
                            " ".join(f"{c}:{KIND_SHORT[k].replace(' ', '-')}" for c, k in zip(r["citations"], r["kinds"])),
                            r["check"]])
        print(f"checks: {len(rows)} findings written to {args.csv}")
        return 0
    count = collections.Counter(r["check"] for r in rows)
    for key, (title, what, level) in CHECKS.items():
        if not count.get(key):
            continue
        print(f"\n{title} — {count[key]} ({LEVEL_LABEL[level]})\n  {what}")
        for r in rows:
            if r["check"] == key:
                ids = " ".join(x for x in (*r["people"], r["family"], r["place"], *r["events"], *r["citations"]) if x)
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
