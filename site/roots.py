#!/usr/bin/env python3
"""Roots: where a person's ancestors were born, as far as the family tree goes.

    python3 site/roots.py [PERSON-ID …]      # print them from data/bundle.json; no id: the site's starting person

This is the paper trail, not DNA and not citizenship. It answers "I am a quarter Czech" from the tree alone, and it
always says how much of the answer the tree cannot give yet.

How it is worked out. A person's roots are half their father's and half their mother's, by birth: an adoptive
parent, a step-parent or a foster parent is not followed. Each line is followed back as far as the tree goes. Where
it stops, because a parent is not on record, that half goes to the land where the last person on the line was born,
if that is outside North America. Somebody born in the United States or Canada whose parent is not on record leaves
that half "not traced yet", and so does somebody with no birthplace on record. Two things soften the last rule,
because the oldest generations often have no birthplace of their own:

  * a person with no birthplace who is on record as living in one land outside North America, and nowhere else
    abroad (a residence, a census, a marriage; not a death, a burial, military service, or a port they sailed
    from), counts as from there;
  * a person with no birthplace at all whose child was born outside North America counts with that child.

A living person is passed through: their own birthplace is not in the export and is never used, so what is said of
a living adult comes from ancestors shown in full. A child under 18 is never the subject, and the build writes
nothing for one.

Lands are the family's own words for where people came from: Bohemia and Moravia are told apart, the rest are the
countries sitedata.country_of() reads from a place name. Lands that are said together are also added up (GROUPS):
Bohemia and Moravia as "Czech", and, when a family has two of them, Denmark, Norway and Sweden as "Scandinavian" and
England and Scotland as "British". The pages show the group with its lands inside. A birthplace whose name says no country is listed by the
build so that the place can be put right, and counts as not traced until then.
"""
from __future__ import annotations

import collections
import json
import os
import re
import sys
from fractions import Fraction

from checks import fold
import sitedata

NORTH_AMERICA = {"United States", "Canada"}
BIRTH_LIKE = ("Birth", "Baptism", "Christening")
# where somebody lived, when no birth is on record. Not: a death, a burial or military service (a soldier buried in
# France was not born there), nor an emigration or a departure (the place is the port).
LIVED = {"Residence", "Census", "Occupation", "Confirmation", "Education", "Property", "Marriage", "Marriage Banns", "Engagement"}
NOT_BY_BIRTH = {"Adopted", "Stepchild", "Foster", "Sponsored"}

_MORAVIA = re.compile(r"morav|zlin|brumov|stitna|popov|bylnice|nedasov|svaty stepan|lidecko|valas|klobouk")
_BOHEMIA = re.compile(r"bohemia|cechy|rokycan|radnice|mostist|plzen|pilsen|prague|praha|kamenec|hlohovic")

# why a line stops where it does; the pages put these into words (templates/_roots.html, static/roots.js)
BORN, LIVED_THERE, WITH_CHILD = "born", "lived", "child"                       # counted for a land
NA_BORN, NO_PLACE, UNPLACED, LIVING = "na", "noplace", "unplaced", "living"     # not traced yet

# Lands that people also say together. The pages show the group and what it adds up to, with its lands inside.
# (name, its lands, whether the name stands even for one of them alone)
#   Czech is one country of two historic lands, so one land alone still reads "Czech (Bohemia)".
#   Scandinavian and British are countries said together: the name is used only when two of them are there, and
#   Denmark alone stays "Denmark". Ireland is left on its own: its descendants say Irish, not British.
# Another group is one line here.
GROUPS = (
    ("Czech", ("Bohemia", "Moravia", "Bohemia or Moravia"), True),
    ("Scandinavian", ("Denmark", "Norway", "Sweden"), False),
    ("British", ("England", "Scotland"), False),
)
GROUP_OF = {land: name for name, lands, _alone in GROUPS for land in lands}
GROUP_ALONE = {name for name, _lands, alone in GROUPS if alone}

# the colour a land is drawn in (static/pages.css: .rl-…); any other land takes the next of four spare ones
LAND_CLASS = {"Moravia": "moravia", "Bohemia": "bohemia", "Bohemia or Moravia": "bohemia", "England": "england",
              "Germany": "germany", "Denmark": "denmark"}


def land_of(name: str) -> str:
    """The land a place counts as: 'United States', 'Canada', 'Bohemia', 'Moravia', 'England' …; '' when the name
    says no country. 'Mostiště, Rokycany, Bohemia' -> Bohemia; 'Nedašov, Zlinsky, Czech Republic' -> Moravia."""
    low = fold(name or "")
    country = sitedata.country_of(name or "")
    if not country and (_MORAVIA.search(low) or _BOHEMIA.search(low)):
        country = "Bohemia and Moravia"
    if country == "Bohemia and Moravia":
        if _MORAVIA.search(low):
            return "Moravia"
        if _BOHEMIA.search(low):
            return "Bohemia"
        return "Bohemia or Moravia"
    return country


def pct(share) -> str:
    """A share as people say it: 25%, 12.5% (an exact half is kept), 3%, 'under 1%'."""
    v = float(share) * 100
    if v <= 0:
        return "0%"
    if v < 1:
        return "under 1%"
    if 99.5 <= v < 100:
        return "over 99%"
    twice = v * 2
    if abs(twice - round(twice)) < 1e-9 and round(twice) % 2 == 1:
        return f"{v:.1f}%"
    return f"{int(v + 0.5)}%"


class Roots:
    def __init__(self, bundle: dict):
        self.people = bundle.get("people") or {}
        self.families = bundle.get("families") or {}
        self.events = bundle.get("events") or {}
        self.places = bundle.get("places") or {}
        self._born: dict = {}
        self.unplaced: collections.Counter = collections.Counter()    # birthplaces whose name says no country

    # ---- one person ------------------------------------------------------- #
    def _place(self, pid) -> str:
        pl = self.places.get(pid) or {}
        return pl.get("display") or pl.get("name") or ""

    def _own_events(self, p: dict):
        for ref in p.get("events") or []:
            if isinstance(ref, dict) and (ref.get("role") or "Primary") != "Primary":
                continue
            e = self.events.get(ref.get("ref") if isinstance(ref, dict) else ref)
            if e:
                yield e

    def _family_events(self, p: dict):
        for fid in p.get("families") or []:
            for ref in (self.families.get(fid) or {}).get("events") or []:
                e = self.events.get(ref.get("ref") if isinstance(ref, dict) else ref)
                if e:
                    yield e

    def born(self, pid: str) -> tuple[str, str]:
        """-> (land, how) for one person. how: BORN (a birth or a baptism there), LIVED_THERE (no birth on record;
        lived in that one land abroad), UNPLACED (a birthplace is on record but its name says no country), or ''
        (nothing to go on). Nothing is read for anyone who is not shown in full."""
        if pid in self._born:
            return self._born[pid]
        p = self.people.get(pid) or {}
        out = ("", "")
        if p.get("status") == "full":
            names = []
            summary = p.get("birth") or {}
            if summary.get("place"):
                names.append(self._place(summary["place"]))
            for e in self._own_events(p):
                if e.get("type") in BIRTH_LIKE and e.get("place"):
                    names.append(self._place(e["place"]))
            names = list(dict.fromkeys(n for n in names if n))
            lands = [land_of(n) for n in names]
            land = next((x for x in lands if x), "")
            if land:
                out = (land, BORN)
            elif names:
                for n in names:
                    self.unplaced[n] += 1
                out = ("", UNPLACED)
            if not out[0]:
                abroad = set()
                for e in list(self._own_events(p)) + list(self._family_events(p)):
                    if e.get("type") in LIVED and e.get("place"):
                        x = land_of(self._place(e["place"]))
                        if x and x not in NORTH_AMERICA:
                            abroad.add(x)
                if len(abroad) == 1:
                    out = (abroad.pop(), LIVED_THERE)
        self._born[pid] = out
        return out

    def birth_parents(self, pid: str) -> tuple[str | None, str | None]:
        """(father, mother) by birth, each an id in the bundle or None"""
        p = self.people.get(pid) or {}
        father = mother = None
        for fid in p.get("parents") or []:
            f = self.families.get(fid) or {}
            ref = next((c for c in f.get("children") or [] if c.get("ref") == pid), {})
            if not father and f.get("father") in self.people and ref.get("frel") not in NOT_BY_BIRTH:
                father = f["father"]
            if not mother and f.get("mother") in self.people and ref.get("mrel") not in NOT_BY_BIRTH:
                mother = f["mother"]
        return father, mother

    # ---- the lines back --------------------------------------------------- #
    def _walk(self, pid: str, share: Fraction, hint: str, gen: int, path: tuple, gates: tuple, ends: list):
        """Follow one person's two lines. ends gets (share, land or '', who, why, generation): for a land, who is
        the nearest ancestor on that line who was born (or lived) there, the one the land comes through; for the
        part that is not traced, who is the person the line stops at."""
        p = self.people.get(pid) or {}
        land, how = self.born(pid)
        abroad = bool(land) and land not in NORTH_AMERICA
        if abroad:
            claim, why = land, how
            gates = gates + ((pid, land),)
        elif not land and how != UNPLACED and hint:
            claim, why = hint, WITH_CHILD
        else:
            claim = ""
            why = (LIVING if p.get("status") != "full" else NA_BORN if land else UNPLACED if how == UNPLACED else NO_PLACE)
        # what the generation above may take from this one when it has no birthplace of its own
        up = land if abroad else (hint if not land and how != UNPLACED else "")
        for parent in self.birth_parents(pid):
            if parent and parent not in path:
                self._walk(parent, share / 2, up, gen + 1, path + (pid,), gates, ends)
            elif claim:
                through = next((who for who, where in gates if where == claim), pid)
                ends.append((share / 2, claim, through, self.born(through)[1] or why, gen))
            else:
                ends.append((share / 2, "", pid, why, gen))

    def of(self, pid: str) -> dict | None:
        """One person's roots, or None when there is nothing to say: no such person, a child under 18, or no parent
        by birth on record.

        {"id", "parts": [{"land", "cls", "share", "pct", "width", "ends": [{"id", "share", "pct", "why"}], "more"}],
         "rows": the same lands as the pages show them, "untraced": the same shape with land "" or None,
         "traced": share, "generations": n, "trivial": bool}
        parts are largest first. A land's ends are the people it comes through: on each line the nearest ancestor
        who was born (or lived) there. The untraced part's ends are the people its lines stop at. Largest first,
        the first six; "more" counts the rest.
        rows puts the lands of one group (GROUPS) together: a row is a land's part, or
        {"group": "Czech", "share", "pct", "width", "parts": [its lands, largest first]}; rows are largest first by
        what each adds up to. The group's share is the exact sum, not the sum of the rounded parts. A group of
        countries (Scandinavian, British) is a row only when two of its lands are there; Czech always is."""
        p = self.people.get(pid)
        if not p or p.get("minor"):
            return None
        if not any(self.birth_parents(pid)):
            return None
        ends: list = []
        self._walk(pid, Fraction(1), "", 0, (), (), ends)
        return self._shape(pid, ends)

    def of_couple(self, a: str, b: str) -> dict | None:
        """What the children of two people inherit: half of each. Either may have no parents on record: their own
        birthplace then stands for their half."""
        ends: list = []
        for x in (a, b):
            if x not in self.people or self.people[x].get("minor"):
                return None
            self._walk(x, Fraction(1, 2), "", 1, (), (), ends)
        return self._shape(None, ends)

    def _shape(self, pid, ends: list) -> dict:
        by_land: dict = collections.defaultdict(lambda: collections.defaultdict(Fraction))
        for share, land, who, why, _gen in ends:
            by_land[land][(who, why)] += share
        spare = iter(("x1", "x2", "x3", "x4"))
        parts = []
        for land, people in by_land.items():
            rows = sorted(({"id": who, "share": s, "pct": pct(s), "why": why} for (who, why), s in people.items()),
                          key=lambda r: (-r["share"], r["id"]))
            total = sum((r["share"] for r in rows), Fraction(0))
            parts.append({"land": land, "share": total, "pct": pct(total), "width": round(float(total) * 100, 3),
                          "ends": rows[:6], "more": max(0, len(rows) - 6), "people": len(rows)})
        parts.sort(key=lambda x: (x["land"] == "", -x["share"], x["land"]))
        for part in parts:
            part["cls"] = "none" if not part["land"] else LAND_CLASS.get(part["land"]) or next(spare, "x4")
        untraced = next((x for x in parts if not x["land"]), None)
        lands = [x for x in parts if x["land"]]
        rows, groups = [], {}
        for part in lands:
            g = GROUP_OF.get(part["land"])
            if not g:
                rows.append(part)
                continue
            if g not in groups:
                groups[g] = {"group": g, "share": Fraction(0), "parts": []}
                rows.append(groups[g])
            groups[g]["share"] += part["share"]
            groups[g]["parts"].append(part)
        for row in groups.values():
            row["pct"], row["width"] = pct(row["share"]), round(float(row["share"]) * 100, 3)
        # a group of countries with only one of them there is just that country
        rows = [x["parts"][0] if "group" in x and len(x["parts"]) == 1 and x["group"] not in GROUP_ALONE else x for x in rows]
        rows.sort(key=lambda x: (-x["share"], x.get("group") or x["land"]))
        own_land, own_how = self.born(pid) if pid else ("", "")
        return {"id": pid, "parts": lands, "rows": rows, "untraced": untraced,
                "traced": sum((x["share"] for x in lands), Fraction(0)),
                "generations": max((g for *_x, g in ends), default=0),
                # nothing to tell: everything is the land the person was born in themself
                "trivial": bool(pid) and not untraced and len(lands) == 1 and lands[0]["land"] == own_land and own_how == BORN}

    # ---- everyone, for the pages ----------------------------------------- #
    def everyone(self) -> dict:
        """{person id: roots} for everybody who has any: people shown in full and living adults, never a child"""
        out = {}
        for pid in self.people:
            r = self.of(pid)
            if r:
                out[pid] = r
        return out


def for_page(r: dict | None) -> dict | None:
    """What a person's own page prints, a living adult's like the page of somebody who has died: their roots when at
    least one line reaches a land and there is something to tell. With nothing traced the page says nothing (the
    Roots page explains, and lists where the lines stop); and somebody born in the one land all their lines come
    from needs no sum. Nobody living is that: their own birthplace is never read, so their sum is always printed."""
    return r if r and r["parts"] and not r["trivial"] else None


def data_file(roots: Roots, results: dict, shown_name) -> dict:
    """What /data/roots.json holds for the Roots page: for each person their lands, grouped as the pages show them,
    and where each line stops, as numbers; the names of everybody mentioned; and each couple, so the page can say
    what their children inherit.
    Nothing dated and no place: the lands are the only thing said, about the living as about the dead."""
    people = roots.people
    names: dict = {}

    def name(pid):
        p = people[pid]
        names.setdefault(pid, [shown_name(p), 0 if p.get("status") == "full" else 1])
        return pid

    def rows(part):
        return [[name(e["id"]), round(float(e["share"]), 6), e["why"]] for e in part["ends"]]

    def land(x):
        return [x["land"], x["cls"], round(float(x["share"]), 6), rows(x), x["more"]]

    def shown(r):
        """the lands as the page shows them: a land is a list, a group of lands {"n": name, "s": share, "p": [lands]}"""
        return [{"n": x["group"], "s": round(float(x["share"]), 6), "p": [land(y) for y in x["parts"]]} if "group" in x else land(x)
                for x in r["rows"]]

    out_people = {}
    for pid, r in results.items():
        name(pid)
        entry = {"p": shown(r), "g": r["generations"]}
        if r["untraced"]:
            u = r["untraced"]
            entry["u"] = [round(float(u["share"]), 6), rows(u), u["more"]]
        out_people[pid] = entry
    couples = {}
    for fid, f in roots.families.items():
        a, b = f.get("father"), f.get("mother")
        if a in people and b in people and not people[a].get("minor") and not people[b].get("minor"):
            r = roots.of_couple(a, b)
            if r and (r["parts"] or r["untraced"]):
                entry = {"a": name(a), "b": name(b), "p": shown(r)}
                if r["untraced"]:
                    u = r["untraced"]
                    entry["u"] = [round(float(u["share"]), 6), rows(u), u["more"]]
                couples[fid] = entry
    return {"people": out_people, "couples": couples, "names": names}


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "data", "bundle.json"), encoding="utf-8") as f:
        bundle = json.load(f)
    with open(os.path.join(root, "site", "config.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    roots = Roots(bundle)
    for pid in argv or [cfg.get("root_person")]:
        r = roots.of(pid)
        p = bundle["people"].get(pid)
        if not p:
            print(f"{pid}: not in the bundle"); continue
        print(f"{pid} {p['name']['display']}")
        if not r:
            print("   no parent by birth on record (or a child under 18): nothing to say"); continue
        for row in r["rows"]:
            if "group" in row:
                print(f"   {row['pct']:>9}  {row['group']}: " + ", ".join(f"{x['land']} {x['pct']}" for x in row["parts"]))
        for part in r["parts"] + ([r["untraced"]] if r["untraced"] else []):
            print(f"   {part['pct']:>9}  {part['land'] or 'not traced yet'}  ({part['people']} line end{'s' if part['people'] != 1 else ''})")
            for e in part["ends"]:
                q = bundle["people"][e["id"]]
                who = q["name"]["display"] if q.get("status") == "full" else f"{e['id']} (living)"
                print(f"                {e['pct']:>9}  {who}  [{e['why']}]")
            if part["more"]:
                print(f"                           … and {part['more']} more")
    if roots.unplaced:
        print("\nbirthplaces whose name says no country:")
        for n, k in roots.unplaced.most_common():
            print(f"   {k} × {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
