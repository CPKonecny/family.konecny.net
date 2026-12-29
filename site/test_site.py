#!/usr/bin/env python3
"""Tests for site/checks.py, site/sitedata.py and site/gitlog.py, and for the pages build.py makes with them.

    python3 site/test_site.py

Every name here is invented. Covers:

  * the consistency checks find what they say they find (dates in the wrong order, a parent too young, a person
    shown as living who cannot be, a title in a name, a town recorded many ways) and never make a living person
    or a child under 18 the subject of a finding;
  * the text helpers keep initials and abbreviations whole ("Mrs. G. A. Lund") and lose no words;
  * "last worked on" is moved by a dated research note and by nothing else: who counts as a researcher, a note on a
    source counting for the people the source is about, the staleness labels, and the dates read from git (people
    added from one export to the next; each research card dated by the last commit that changed that card);
  * built from the export test's invented tree: the search index holds the living by name only and no child at all,
    "On this day" holds only people shown in full, a living relative's page is marked noindex, has no life summary
    and is not in the sitemap, and every research card has its own page.

  * the archive (site/artifacts.py): what kind of record a citation is and when it dates from, one artifact per
    record however many images and citations it has, and a reading (content/artifacts/<id>.json) checked before
    it is shown: nobody but people shown in full by id or by name, boxes inside the image, pointers that exist;
  * the timeline (site/timeline.py): each event once, the stories that carry a year, no card that names the living;
  * built from the same invented tree: the archive, a record's page and the timeline hold no living person and no
    child, a reading that names one is left out whole, and the outlines are drawn only on an image the page shows.

  * reading and tapping (site update 25e), built from the same invented tree: one list of sections writes the row
    of names and the Menu, in the same words and order, with the page you are on marked in both; the text size is
    set before the page is drawn and its buttons, like the light or dark ones, are shown only where scripts run; no
    stylesheet sets type under 0.78rem (13px); a person's page leads with the story and the family; the home page
    puts the ways in above the counter; and with no script the whole archive and timeline are on the page.

  * roots (site/roots.py, site update 25i): a person's roots are half each birth parent's, a line counts for the
    land where it reaches somebody born outside North America and is "not traced yet" where it stops short; an
    adoptive or step-parent is not followed, a living person's own birthplace is never read, a burial abroad or a
    port of departure is not an origin, and no child under 18 is ever the subject. Built from the same invented
    tree: the roots are printed on the page of somebody who has died, never on a living relative's, and the data
    file for the Roots page holds lands and names only.

  * why a source needs a look (site/flags.py, site update 25l): a reading of the checker's note is checked before
    it is used, counts only while that note is the checker's latest, and is never shown for a source a person has
    reviewed; with no reading the page says only what the verdict allows. Built from the same invented tree: the
    reason is printed under the fact, on the source's page and in the list on the health page, a reading that
    names a living person or a child is left out, and nothing is printed on a living relative's page.

The parts on the checks and the text need only the standard library; the pages need jinja2 and markdown
(site/requirements.txt) and are skipped when they, or the export test's helpers, are missing. The parts that read git history make a small
repository of their own in a temporary folder, and are skipped where there is no git.
"""
import datetime as dt
import importlib.util
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import traceback
import types
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import artifacts     # noqa: E402
import checks        # noqa: E402
import flags         # noqa: E402
import gitlog        # noqa: E402
import roots         # noqa: E402
import sitedata      # noqa: E402


def fold(t):
    return "".join(c for c in unicodedata.normalize("NFD", t) if not unicodedata.combining(c)).lower()


# ---------------------------------------------------------------- a small invented bundle
class Tree:
    """Just the parts of the bundle the checks read."""

    def __init__(self):
        self.B = {"people": {}, "families": {}, "events": {}, "places": {}, "citations": {}, "sources": {},
                  "meta": {"today": "2026-12-01"}}
        self.n = 0

    def _id(self, letter):
        self.n += 1
        return f"{letter}{self.n:04d}"

    def date(self, y, m=None, d=None, text=None, modifier=None):
        months = "January February March April May June July August September October November December".split()
        if text is None:
            text = f"{d} {months[m - 1]} {y}" if d else (f"{months[m - 1]} {y}" if m else str(y))
        sort = dt.date(y, m or 1, d or 1).toordinal() + 1721425
        return {"year": y, "month": m, "day": d, "text": text, "sort": sort, "modifier": modifier, "quality": None}

    def cite(self, title, tier=None, conf=2, image=False, **more):
        """A citation of a source with this title; no tier is how an imported one comes. -> its id"""
        sid, cid = self._id("S"), self._id("C")
        self.B["sources"][sid] = {"id": sid, "title": title}
        self.B["citations"][cid] = {"id": cid, "source": sid, "confidence": conf, "media": [{"ref": "O0001"}] if image else [],
                                    **({"tier": tier} if tier else {}), **more}
        return cid

    def event(self, kind, y=None, m=None, d=None, place=None, cited=False, cites=(), **kw):
        eid = self._id("E")
        cits = list(cites)
        if cited:
            cid = self._id("C")
            self.B["citations"][cid] = {"id": cid}
            cits = [cid]
        self.B["events"][eid] = {"id": eid, "type": kind, "date": self.date(y, m, d, **kw) if y else kw.get("raw"),
                                 "place": place, "citations": cits, "description": ""}
        return eid

    def person(self, name, gender="M", status="full", events=(), minor=False, suffix="", cites=()):
        pid = self._id("I")
        first, _, surname = name.rpartition(" ")
        p = {"id": pid, "name": {"display": " ".join(x for x in (name, suffix) if x), "first": first, "surname": surname,
                                 "suffix": suffix, "sort": name},
             "status": status, "gender": gender, "events": [{"ref": e, "role": "Primary"} for e in events],
             "parents": [], "families": [], "citations": list(cites)}
        if minor:
            p["minor"] = True
        for key, kinds in (("birth", ("Birth", "Baptism")), ("death", ("Death", "Burial"))):
            for e in events:
                ev = self.B["events"][e]
                if ev["type"] in kinds and ev.get("date") and status == "full":
                    p[key] = {"event": e, "type": ev["type"], "date": ev["date"], "year": ev["date"].get("year"), "place": ev.get("place")}
                    break
        self.B["people"][pid] = p
        return pid

    def family(self, father, mother, children=(), marriage=None, status="full", cites=()):
        fid = self._id("F")
        f = {"id": fid, "father": father or "", "mother": mother or "", "children": [{"ref": c} for c in children],
             "status": status, "events": [{"ref": marriage}] if marriage else [], "citations": list(cites)}
        self.B["families"][fid] = f
        for x in (father, mother):
            if x:
                self.B["people"][x]["families"].append(fid)
        for c in children:
            self.B["people"][c]["parents"].append(fid)
        return fid

    def place(self, name, lat=1.0, long=1.0):
        pid = self._id("P")
        self.B["places"][pid] = {"id": pid, "name": name, "display": name, "lat": lat, "long": long}
        return pid


def found(rows, check, who=None):
    return [r for r in rows if r["check"] == check and (who is None or who in r["people"])]


# ---------------------------------------------------------------- the checks
def test_dates_in_the_wrong_order(_work):
    t = Tree()
    a = t.person("Olle Ekdahl", events=[t.event("Birth", 1900, 5, 1), t.event("Death", 1890, 1, 1)])
    b = t.person("Signe Ekdahl", "F", events=[t.event("Birth", 1850, 2, 2), t.event("Death", 1907, 4, 21), t.event("Burial", 1907, 4, 20)])
    c = t.person("Gustav Ekdahl", events=[t.event("Birth", 1850, 2, 2), t.event("Death", 1900, 4, 21), t.event("Residence", 1910),
                                           t.event("Burial", 1900, 4, 24), t.event("Probate", 1902)])
    t.family(a, b, [c])
    rows = checks.run_checks(t.B)
    assert found(rows, "order", a), "a death before the birth"
    assert any("buried 20 April 1907" in r["text"] for r in found(rows, "order", b)), "a burial before the death"
    late = found(rows, "order", c)
    assert len(late) == 1 and "residence" in late[0]["text"], "a census after the death is flagged; a burial and a probate are not"
    assert all(r["level"] == "fix" for r in found(rows, "order"))


def test_a_parent_too_young_or_no_longer_alive(_work):
    t = Tree()
    mother = t.person("Karin Ekdahl", "F", events=[t.event("Birth", 1800, 1, 1), t.event("Death", 1830, 6, 1)])
    father = t.person("Lars Ekdahl", events=[t.event("Birth", 1795, 1, 1)])
    early = t.person("Nora Ekdahl", "F", events=[t.event("Birth", 1811, 3, 3)])            # the mother was 11
    late = t.person("Per Ekdahl", events=[t.event("Birth", 1832, 3, 3)])                  # the mother had died
    k1 = t.person("Tor Ekdahl", events=[t.event("Birth", 1825, 1, 10)])
    k2 = t.person("Ulf Ekdahl", events=[t.event("Birth", 1825, 5, 20)])                   # 130 days later
    twin1 = t.person("Vera Ekdahl", "F", events=[t.event("Birth", 1827, 7, 7)])
    twin2 = t.person("Ylva Ekdahl", "F", events=[t.event("Birth", 1827, 7, 7)])
    t.family(father, mother, [early, late, k1, k2, twin1, twin2])
    rows = checks.run_checks(t.B)
    assert any("would be 11" in r["text"] for r in found(rows, "parents", early))
    assert any("after the death of the mother" in r["text"] for r in found(rows, "parents", late))
    assert any("130 days apart" in r["text"] for r in found(rows, "spacing"))
    assert not found(rows, "spacing", twin1), "twins are not a finding"


def test_shown_as_living_but_certainly_not(_work):
    t = Tree()
    old_child = t.person("Hilda Brandt", "F", events=[t.event("Birth", 1880, 1, 1), t.event("Death", 1950, 1, 1)])
    young_child = t.person("Ivar Brandt", events=[t.event("Birth", 1955, 1, 1), t.event("Death", 2020, 1, 1)])
    gone = t.person("Jonas Brandt", status="living")              # no dates on record: shown as living
    alive = t.person("Klara Brandt", "F", status="living")
    child = t.person("Living child", status="living", minor=True)
    t.family(gone, None, [old_child])
    t.family(None, alive, [young_child, child])
    rows = checks.run_checks(t.B)
    assert found(rows, "living", gone), "a parent of someone born in 1880 is not living"
    assert not found(rows, "living", alive), "a parent of someone born in 1955 may be"
    assert not [r for r in rows if child in r["people"]], "a child under 18 is never in a finding"


def test_the_living_are_never_the_subject(_work):
    t = Tree()
    # a living person whose family would trip every date check if their dates were on the site: they are not
    living = t.person("Mats Capt. Öberg (Lund)", status="living")
    kid = t.person("Nils Öberg", status="living")
    t.family(living, None, [kid])
    rows = checks.run_checks(t.B)
    assert not rows, f"nothing is said about people shown by name only: {rows}"


def test_names_dates_and_people_linked_to_no_one(_work):
    t = Tree()
    a = t.person("John Whitlock", suffix="Capt.", events=[t.event("Birth", 1700), t.event("Death", 1760)])
    b = t.person("Anna “Nan” Whitlock", "F", events=[t.event("Birth", raw={"year": None, "text": "27 JULI 1891", "modifier": "text"}),
                                                    t.event("Death", 1960)])
    c = t.person("Carl Whitlock", suffix="Jr.", events=[t.event("Birth", 1890), t.event("Death", 1950)])
    d = t.person("Elder Deacon", suffix="III", events=[t.event("Birth", 1892), t.event("Death", 1951)])
    e = t.person("Greta (Holm) Whitlock", "F", events=[t.event("Birth", 1894), t.event("Death", 1952)])
    f = t.person("Hugo Whitlock Jr.", events=[t.event("Birth", 1896), t.event("Death", 1953)])     # "Jr." typed into the surname
    t.family(a, None, [c, d, e, f])
    rows = checks.run_checks(t.B)
    assert "“Capt.” in the suffix field" in found(rows, "names", a)[0]["text"]
    assert "nickname in quotes" in found(rows, "names", b)[0]["text"]
    assert "brackets" in found(rows, "names", e)[0]["text"] and "outside the suffix field" in found(rows, "names", f)[0]["text"]
    assert not found(rows, "names", c) and not found(rows, "names", d), "Jr. and III in the suffix field are where they belong"
    assert found(rows, "datetext", b), "a date kept as text in another language"
    assert found(rows, "unlinked", b) and not found(rows, "unlinked", a)
    undated = t.person("Dora Whitlock", "F")
    t.family(c, undated, [])
    assert found(checks.run_checks(t.B), "undated", undated)


def test_one_event_entered_twice_or_two_records_that_disagree(_work):
    t = Tree()
    same = t.person("Axel Nyman", events=[t.event("Birth", 1850, 3, 3), t.event("Birth", 1850, 3, 3), t.event("Death", 1900)])
    sharper = t.person("Bodil Nyman", "F", events=[t.event("Birth", 1852), t.event("Birth", 1852, 5, 12), t.event("Death", 1901)])
    differ = t.person("Claes Nyman", events=[t.event("Birth", 1854, 3, 12), t.event("Birth", 1854, 5, 19), t.event("Death", 1902)])
    census = t.person("Disa Nyman", "F", events=[t.event("Birth", 1856), t.event("Residence", 1900), t.event("Residence", 1900),
                                                  t.event("Residence", 1910), t.event("Death", 1930)])
    t.family(same, sharper, [differ, census])
    rows = checks.run_checks(t.B)
    r = found(rows, "twice", same)
    assert len(r) == 1 and "recorded 2 times" in r[0]["text"] and len(r[0]["events"]) == 2 and "merge_event" in r[0]["hint"]
    r = found(rows, "twice", sharper)
    assert len(r) == 1 and "once less exactly" in r[0]["text"] and "allow_different" in r[0]["hint"]
    r = found(rows, "twice", differ)
    assert len(r) == 1 and "12 March 1854 and as 19 May 1854" in r[0]["text"] and "prefer_event" in r[0]["hint"]
    r = found(rows, "twice", census)
    assert len(r) == 1 and "the same residence (1900)" in r[0]["text"], "two censuses in different years are not a finding"


def test_every_hint_names_an_action_the_applier_has(_work):
    """A hint that names a proposal action nobody can file sends the research agent down a dead end."""
    doc = (ROOT / "tools" / "PROPOSALS.md").read_text(encoding="utf-8")
    src = (HERE / "checks.py").read_text(encoding="utf-8")
    named = set(re.findall(r"\b((?:add|update|merge|set)_[a-z]+)\b(?!\()", src))        # not this file's own function calls
    unknown = sorted(n for n in named if not re.search(rf"\b{n}\b", doc))
    assert len(named) >= 6 and not unknown, f"checks.py names {unknown}, which tools/PROPOSALS.md does not have"
    for field in ("prefer_event", "allow_different", "date_quality", "event_gramps_id", "married_surname", "also_known_as",
                  "nickname", "add_children"):
        assert field in src and field in doc, field


def test_one_town_recorded_many_ways(_work):
    t = Tree()
    names = ["Lakeby, Mill County, Ohio, USA", "Lakeby, Mill, Ohio", "Lakeby, Ohio, USA", "Lakeby Ward 2, Mill, Ohio, United States"]
    places = [t.place(n) for n in names] + [t.place("Farby, Ohio, USA", lat=None, long=None)]
    for pl in places:
        t.person("Erik Sand", events=[t.event("Birth", 1900, place=pl), t.event("Death", 1970)])
    rows = checks.run_checks(t.B)
    v = found(rows, "variants")
    assert len(v) == 1 and "Lakeby: 4 place records" in v[0]["text"], v
    assert len(found(rows, "coords")) == 1 and "Farby" in found(rows, "coords")[0]["text"]
    assert checks.town_of("722 14th St, Milwaukee, Milwaukee, Wisconsin, USA") == "Milwaukee"


def test_a_direct_ancestors_birth_with_no_source(_work):
    t = Tree()
    gp = t.person("Olaf Ring", events=[t.event("Birth", 1850, 1, 1), t.event("Death", 1920, 1, 1, cited=True)])
    uncle = t.person("Paul Ring", events=[t.event("Birth", 1880, 1, 1)])
    parent = t.person("Quentin Ring", events=[t.event("Birth", 1882, 1, 1, cited=True), t.event("Death", 1950, 1, 1, cited=True)])
    root = t.person("Rolf Ring", status="living")
    t.family(gp, None, [uncle, parent])
    t.family(parent, None, [root])
    rows = checks.run_checks(t.B, root=root)
    assert [r["people"] for r in found(rows, "nosource")] == [[gp]], "only the ancestor's uncited birth; not the uncle's"
    assert "birth" in found(rows, "nosource")[0]["text"] and "death" not in found(rows, "nosource")[0]["text"]


# ---------------------------------------------------------------- the worklists (site update 25f)
GRAVE, TREE, PARISH, CENSUS = ("Find a Grave memorial 1: Elin Varg", "Ancestry Family Tree", "Lillby parish registers",
                               "1900 United States Federal Census")


def test_what_a_citation_counts_as(_work):
    kind = checks.kind_of
    assert kind({"tier": "record"}, "Mill County deeds") == "original"
    assert kind({"tier": "compiled", "source_type": "original"}, "The Lakeby Courier, 2 May 1901") == "original", \
        "the researcher marked the source original"
    assert kind({"tier": "index", "source_type": "derivative"}, "Mill County deeds") == "index"
    for c in ({"tier": "compiled"}, {"tier": "index"}, {}):
        assert kind(c, GRAVE) == "grave", f"Find a Grave whatever its tier: {c}"
    assert kind({}, "Ohio, U.S., Find a Grave® Index, 1600s-Current") == "grave" and kind({}, "BillionGraves") == "grave"
    assert kind({"tier": "record"}, GRAVE) == "original", "a stone read from its photograph and rated as the record is one"
    assert kind({"tier": "index"}, "The Lakeby Courier, obituary of Elin Varg, transcribed on Find a Grave memorial 1") == "index", \
        "an obituary only transcribed there keeps its own tier"
    assert kind({}, CENSUS) == "index" and kind({"media": [{"ref": "O1"}]}, CENSUS) == "original", \
        "no tier: a census sheet with its image is the record, without it an index entry, as its page says"
    assert kind({}, PARISH) == "original" and kind({}, TREE) == "tree" and kind({"tier": "hint"}, "A hint") == "tree"
    assert kind({"tier": "oral"}, "Aunt Signe") == "oral" and kind({}, "North America, Family Histories, 1500-2000") == "compiled"
    assert kind({}, "A county history") == "" and kind({"tier": "no such tier"}, "") == "", "not rated, and the title does not say"
    assert set(checks.KIND_WORD) == set(checks.KIND_SHORT) == {"original", "grave", "", *checks.TIERS} - {"record"}
    try:
        import build
    except ImportError:
        print("    (the ladder's half skipped: jinja2/markdown not installed)")
        return
    assert build.estimate_tier is checks.estimate_tier and build.TIER_ALIASES is checks.TIER_ALIASES, \
        "the evidence ladders and the worklists estimate a missing tier with one rule"
    assert tuple(build.TIER_RANK) == checks.TIERS


def test_a_parent_link_that_rests_only_on_a_tree_or_a_memorial(_work):
    t = Tree()
    dad = t.person("Arvid Varg", events=[t.event("Birth", 1850), t.event("Death", 1920)])
    mum = t.person("Brita Varg", "F", events=[t.event("Birth", 1855), t.event("Death", 1930)])
    grave = t.person("Elin Varg", "F", events=[t.event("Birth", 1880, cites=[t.cite(GRAVE, "compiled", 3)]), t.event("Death", 1950)])
    mixed = t.person("Folke Varg", events=[t.event("Birth", 1882, cites=[t.cite(GRAVE, "compiled")]),
                                           t.event("Baptism", 1882, cites=[t.cite(PARISH, "record", image=True)])])
    bare = t.person("Gerda Varg", "F", events=[t.event("Birth", 1884), t.event("Death", 1960)])
    index = t.person("Hans Varg", events=[t.event("Birth", 1886, cites=[t.cite(TREE), t.cite("Ohio Birth Index", "index")])])
    late = t.person("Ivar Varg", events=[t.event("Birth", 1888), t.event("Death", 1961, cites=[t.cite(GRAVE)])])
    own = t.person("Jon Varg", events=[t.event("Birth", 1890)], cites=[t.cite(TREE, "tree", 1)])
    living = t.person("Kaj Varg", status="living", cites=[t.cite(TREE, "tree", 1)])      # the bundle holds no such citation; the lock holds anyway
    fam = t.family(dad, mum, [grave, mixed, bare, index, late, own, living])
    rows = checks.run_checks(t.B)
    got = found(rows, "tree-parent")
    assert sorted(r["people"][0] for r in got) == sorted([grave, own]), [r["text"] for r in got]
    r = found(rows, "tree-parent", grave)[0]
    assert r["text"] == "Elin Varg: daughter of Arvid Varg and Brita Varg. The link cites only Find a Grave.", r["text"]
    assert r["people"] == [grave, dad, mum] and r["family"] == fam and r["kinds"] == ["grave"] and r["level"] == "look"
    assert "The link cites only an online tree." in found(rows, "tree-parent", own)[0]["text"], "a source on the child counts too"
    assert "add_citation with family" in r["hint"]
    for who, why in ((mixed, "a record beside the memorial"), (bare, "nothing cited is uncited, not tree-only"),
                     (index, "an index is not a tree"), (late, "the death's source says nothing of the parents"),
                     (living, "a living child")):
        assert not [x for x in got if x["people"][0] == who], why
    # the family's own sources count, for every child in it; parents shown by name only are never named
    t2 = Tree()
    a = t2.person("Lars Dal", events=[t2.event("Birth", 1850), t2.event("Death", 1920)])
    b = t2.person("Maj Dal", "F", status="living")
    kid = t2.person("Nora Dal", "F", events=[t2.event("Birth", 1880), t2.event("Death", 1950)])
    t2.family(a, b, [kid], cites=[t2.cite(TREE, "tree", 1), t2.cite(GRAVE)])
    orphan = t2.person("Olof Dal", events=[t2.event("Birth", 1881, cites=[t2.cite(TREE)]), t2.event("Death", 1951)])
    t2.family(None, t2.person("Pia Dal", "F", status="living"), [orphan])
    got = found(checks.run_checks(t2.B), "tree-parent")
    assert len(got) == 1 and got[0]["people"] == [kid, a], "the living mother is not in the finding; a child of living parents is not listed"
    assert got[0]["text"] == "Nora Dal: daughter of Lars Dal. The link cites only an online tree and Find a Grave.", got[0]["text"]


def test_on_the_direct_line_with_no_original_record(_work):
    t = Tree()
    rec = lambda: t.cite(PARISH, "record", 4, image=True)                           # noqa: E731
    ggf = t.person("Anders Holt", events=[t.event("Birth", 1820), t.event("Death", 1890)])                           # nothing cited
    ggm = t.person("Berta Holt", "F", events=[t.event("Birth", 1825, cites=[rec()])])                                # a record
    gf = t.person("Carl Holt", events=[t.event("Birth", 1850, cites=[t.cite("Ohio Birth Index", "index")]),
                                       t.event("Death", 1920, cites=[t.cite(GRAVE, "compiled", 3)])])
    gm = t.person("Dora Holt", "F", events=[t.event("Birth", 1855)])                # her only record is the marriage's
    uncle = t.person("Emil Holt", events=[t.event("Birth", 1880, cites=[t.cite("A family history", "compiled", 3)])])
    aunt = t.person("Frida Holt", "F", events=[t.event("Birth", 1882, cites=[t.cite("Ohio Birth Index", "index", 2)])])
    cousin = t.person("Greta Holt", "F", events=[t.event("Birth", 1884, cites=[t.cite("A family history", "compiled", 4), rec()])])
    parent = t.person("Hugo Holt", events=[t.event("Birth", 1886, cites=[t.cite(CENSUS)])])        # an imported census, no image
    mother = t.person("Ida Holt", "F", status="living")
    root = t.person("Jan Holt", status="living")
    t.family(ggf, ggm, [gf])
    t.family(gf, gm, [uncle, aunt, cousin, parent], marriage=t.event("Marriage", 1879, cites=[rec()]))
    t.family(parent, mother, [root])
    rows = checks.run_checks(t.B, root=root)
    got = found(rows, "confirmed-no-original")
    assert [r["people"][0] for r in got] == [parent, ggf, uncle], \
        f"the direct line nearest first, then the others: {[r['text'] for r in got]}"
    text = {r["people"][0]: r["text"] for r in got}
    assert text[parent] == "Hugo Holt: 1 source, none an original record (1 index). Direct line, 1 generation back.", text[parent]
    assert text[ggf] == "Anders Holt: nothing is cited. Direct line, 3 generations back.", text[ggf]
    assert text[uncle] == "Emil Holt: 1 source, none an original record (1 compiled). Not on the direct line; a source is rated high."
    assert all(r["level"] == "work" for r in got) and found(rows, "confirmed-no-original", parent)[0]["kinds"] == ["index"]
    for who, why in ((gf, "the record of his marriage is an original source for him"), (gm, "and for her"),
                     (ggm, "a record of her birth"), (aunt, "not on the line, and nothing rated high"),
                     (cousin, "rated very high, and a record"), (mother, "a living ancestor"), (root, "the starting person")):
        assert who not in text, why
    assert not found(checks.run_checks(t.B), "confirmed-no-original", parent), "with no starting person nobody is on the line"
    assert found(checks.run_checks(t.B), "confirmed-no-original", uncle), "and a high rating is still enough"


def test_an_index_or_a_memorial_beside_the_original(_work):
    t = Tree()
    c_rec, c_idx, c_grave, c_book = (t.cite(PARISH, "record", image=True), t.cite("Ohio Death Index", "index"), t.cite(GRAVE),
                                     t.cite("A family history", "compiled"))
    a = t.person("Knut Rask", events=[t.event("Birth", 1850, cites=[c_idx, c_rec]),                # the index is listed after the record
                                      t.event("Death", 1920, 3, 2, cites=[c_rec, c_book]),          # a book beside a record is left alone
                                      t.event("Burial", 1920, cites=[c_idx, c_grave])])            # no original: not this list's business
    b = t.person("Lena Rask", "F", events=[t.event("Birth", 1855, cites=[c_rec])], cites=[c_rec, c_grave, c_book])
    wed = t.event("Marriage", 1879, 6, 1, cites=[t.cite(PARISH, "record"), t.cite(TREE, "tree", 1)])
    fam = t.family(a, b, [], marriage=wed)
    alive = t.person("Mona Rask", "F", status="living")
    t.family(None, alive, [])
    rows = checks.run_checks(t.B)
    got = found(rows, "derivative-alongside-original")
    assert len(got) == 3, [r["text"] for r in got]
    birth = next(r for r in got if r["events"] and r["people"] == [a])
    assert birth["text"] == "Knut Rask: birth, 1850, cites a record and also an index." and birth["citations"] == [c_rec, c_idx], birth
    assert birth["kinds"] == ["original", "index"] and birth["level"] == "work"
    whole = next(r for r in got if not r["events"])
    assert whole["people"] == [b] and whole["citations"] == [c_rec, c_grave], "the book is not part of the finding"
    assert whole["text"] == "Lena Rask: the sources given for the person as a whole include a record and also Find a Grave."
    wedding = next(r for r in got if r["family"])
    assert wedding["people"] == [a, b] and wedding["family"] == fam and wedding["events"] == [wed]
    assert wedding["text"] == "Knut Rask: marriage to Lena Rask, 1 June 1879, cites a record and also an online tree.", wedding["text"]
    assert "no action that removes a citation" in got[0]["hint"] and "nothing has to be filed" in got[0]["hint"]
    assert not any(alive in r["people"] for r in rows)


def test_the_edge_of_the_tree(_work):
    t = Tree()
    dated = lambda name, g="M", **kw: t.person(name, g, events=[t.event("Birth", 1800)], **kw)      # noqa: E731
    ff, fm, mf = dated("Nils Berg"), dated("Olga Berg", "F"), dated("Per Lind")
    fff = dated("Rolf Berg")
    father, mother = dated("Sten Berg"), dated("Tyra Lind", "F")
    aunt = dated("Ulla Berg", "F")                                # not an ancestor: her missing parents are nobody's gap
    root = t.person("Vera Berg", "F", status="living")
    living_gm = t.person("Ylva Lind", "F", status="living")       # an ancestor shown by name only
    t.family(fff, None, [ff])
    t.family(ff, fm, [father])
    t.family(mf, living_gm, [mother])
    t.family(father, mother, [root])
    t.family(None, None, [aunt])
    line = checks.ancestors(t.B, root)
    assert line[root] == (0, 1) and line[father] == (1, 2) and line[mother] == (1, 3) and line[fm] == (2, 5) and line[fff] == (3, 8)
    slots = checks.open_slots(t.B, root)
    assert [(r["person"], r["gen"], r["missing"]) for r in slots] == [
        (ff, 2, ["mother"]), (fm, 2, ["father", "mother"]), (mf, 2, ["father", "mother"]), (fff, 3, ["father", "mother"])], slots
    assert living_gm in line and not any(r["person"] in (living_gm, root, aunt) for r in slots), \
        "a living ancestor is on the line but never listed; nor is anyone off it"
    assert checks.open_slots(t.B, None) == [] and checks.open_slots(t.B, "I9999") == []
    # the worklists and the frontier say nothing about people shown by name only, whatever is around them
    t2 = Tree()
    a, b = t2.person("Axel Öberg", status="living", cites=[t2.cite(GRAVE)]), t2.person("Bo Öberg", status="living")
    t2.family(a, None, [b], cites=[t2.cite(TREE, "tree")])
    assert checks.run_checks(t2.B, root=b) == [] and checks.open_slots(t2.B, b) == []


# ---------------------------------------------------------------- the text helpers
def test_sentences_keep_initials_and_lose_no_words(_work):
    text = ("Oscar's 1963 obituary says he was preceded in death by three sisters, “Mrs. G. A. Lund, Mrs. Lillie Holt and "
            "Mrs. Mollie Orm”, which names Clara among them. Florence Marie (Mrs. Adler): born 20 April 1908. The 1950 "
            "census of St. Paul lists Vernon. A third sentence follows here. And a fourth one, for length.")
    parts = sitedata.sentences(text)
    assert len(parts) == 5, parts
    assert parts[0].endswith("names Clara among them.") and parts[1].startswith("Florence Marie (Mrs. Adler)")
    assert parts[2].startswith("The 1950 census of St. Paul")
    for target in (60, 200, 2000):
        paras = sitedata.paragraphs(text, target)
        assert " ".join(paras).split() == text.split(), "the words are untouched, only the breaks are new"
    short = sitedata.short_text(text, 120)
    assert text.startswith(short.rstrip("…")) and len(short) < len(text)
    assert sitedata.short_text("One short sentence.") == "One short sentence."
    for note, body in ((" (karel): earlier records were read", "earlier records were read"), (": a 1900 census", "a 1900 census"),
                       (" Karel read (the) book", "Karel read (the) book"), (" (evening) read the film", "(evening) read the film")):
        got = sitedata.research_note({"type": "Research", "id": "N1", "text": "2026-12-13" + note})
        assert got and got["text"] == body, "only the date and the author tag after it are taken off"


def test_the_country_a_place_is_counted_under(_work):
    for name, country in (("Two Rivers, Manitowoc, Wisconsin, USA", "United States"), ("Brattleboro, VT", "United States"),
                          ("Mostiště, Rokycany, Bohemia", "Bohemia and Moravia"), ("Granby, Québec, Canada", "Canada"),
                          ("Henlow, Bedfordshire, England", "England"), ("Somewhere", "")):
        assert sitedata.country_of(name) == country, (name, sitedata.country_of(name))
    assert sitedata.slug("Štítná nad Vláří") == "stitna-nad-vlari"


# ---------------------------------------------------------------- when a question was last worked on
def _note(nid, text, kind="Research"):
    return {"id": nid, "type": kind, "text": text}


def test_who_counts_as_having_done_research(_work):
    names = ("karel", "woodside")
    for text, who in (("2026-12-22 (woodside): Read the parish register.", "woodside"),
                      ("2026-12-22 (Karel): Read it.", "karel"),                        # the name's case does not matter
                      ("2026-12-22 (karel, woodside): Read it together.", "karel, woodside"),
                      ("2026-12-22: Read it; nobody signed.", ""),                       # dated, unsigned: counts
                      ("2026-12-22 (evening) Read it late.", "")):                       # a remark, not a signature
        got = sitedata.research_note(_note("N1", text), names)
        assert got and got["date"] == "2026-12-22" and got["who"] == who, (text, got)
    for text in ("Validator (some-model, 2026-12-21): supports the claim.",              # the checker never counts
                 "2026-12-22: Validator (some-model): supports the claim.",
                 "2026-12-22 (karel): rated record, 3 (high). Read from the image.",     # nor the rating pass
                 "2026-12-22 (karel): rated ai-draft, 0 (very low). A guess.",
                 "2026-12-22 (stranger): signed by someone who is not a researcher here.",
                 "2026-13-45 (karel): not a date.",
                 "Read the register on 2026-12-22.",                                     # the date must come first
                 ""):
        assert sitedata.research_note(_note("N1", text), names) is None, text
    for kind in ("Transcript", "Citation", "Person Note", "Source text", None):
        assert sitedata.research_note(_note("N1", "2026-12-22 (karel): Copied the entry.", kind), names) is None, kind
    assert sitedata.research_note(None, names) is None
    assert sitedata.research_note(_note("N1", "2026-12-22 (karel): Rated a fair reading by the archive's own index."), names), \
        "only the applier's own rating line is left out, not a sentence that happens to begin with the word"
    got = sitedata.research_note(_note("N1", "2026-12-17 (karel): Harvest job H079 (17 Dec 2026, extra run). The draft card "
                                             "of Oskar Lund, read from the image. Tier: record"), names)
    assert got["text"] == "The draft card of Oskar Lund, read from the image.", got      # the job label and the tier are housekeeping
    cfg = json.load(open(ROOT / "site" / "config.json", encoding="utf-8"))
    listed = {str(r).lower() for r in cfg.get("researchers") or []}
    assert {"karel", "annie", "woodside", "parish", "konecny", "toepel", "chill", "morris", "mayflower", "gsmd"} <= listed, listed


def _research_site():
    """Oskar and Elsa Lund (dead), their living son, and Tage Berg, a witness at Oskar's baptism."""
    person = lambda pid, status="full", notes=(): {"id": pid, "status": status, "notes": list(notes), "name": {"sort": pid}}   # noqa: E731
    cite = lambda cid, on, notes, source=None: {"id": cid, "cited_by": [{"id": i, "type": t} for i, t in on],              # noqa: E731
                                                 "notes": list(notes), "source": source}
    s = types.SimpleNamespace(warnings=[])
    s.people = {"I1": person("I1", notes=["N7", "N8"]), "I2": person("I2"), "I3": person("I3", "living"),
                "I4": person("I4"), "I5": person("I5")}
    s.families = {"F1": {"id": "F1", "father": "I1", "mother": "I2", "children": ["I3"], "notes": ["N11"]}}
    s.events = {"E1": {"id": "E1", "type": "Baptism", "notes": ["N10"], "families": [],
                       "participants": [{"person": "I1", "role": "Primary"}, {"person": "I4", "role": "Witness"}]},
                "E2": {"id": "E2", "type": "Marriage", "participants": [], "families": [{"family": "F1", "role": "Family"}]}}
    s.sources = {"S1": {"id": "S1", "title": "<i>Parish register of Lillby</i>"}}
    s.citations = {"C1": cite("C1", [("E1", "event")], ["N1"], "S1"),          # his baptism
                   "C2": cite("C2", [("E2", "event")], ["N2"]),                # their marriage
                   "C3": cite("C3", [("F1", "family")], ["N3", "N4"]),         # the family; N3 is the checker's
                   "C4": cite("C4", [("I3", "person")], ["N5"]),               # the living son
                   "C5": cite("C5", [("I5", "person")], ["N6"])}               # signed by a stranger
    s.notes = {n["id"]: n for n in (
        _note("N1", "2026-12-10 (karel): Read the baptism entry."),
        _note("N2", "2026-12-12 (woodside): Found the marriage in the next parish."),
        _note("N3", "Validator (some-model, 2026-12-21): supports the claim."),
        _note("N4", "2026-12-05: Checked the family against the census."),
        _note("N5", "2026-12-20 (karel): Looked at the son's record."),
        _note("N6", "2026-12-21 (stranger): Not one of ours."),
        _note("N7", "2026-11-01 (karel): Summary of what is known of Oskar."),
        _note("N8", "2026-12-19 (karel): A family letter, copied out.", "Person Note"),
        _note("N10", "2026-12-21 (karel): a second Baptism record (E9) was merged into this one."),
        _note("N11", "2026-12-21 (karel): this Marriage record was corrected (a proposal file)."))}
    return s


def test_a_note_on_a_source_counts_for_the_people_it_is_about(_work):
    site = _research_site()
    notes = sitedata.research_notes(site, ("karel", "woodside"))
    ids = lambda pid: sorted(n["id"] for n in notes.get(pid, []))             # noqa: E731
    assert ids("I1") == ["N1", "N2", "N4", "N7"], ids("I1")                    # his baptism's source, the marriage's, the family's, his own note
    assert ids("I2") == ["N2", "N4"], ids("I2")                                # a family she heads; not her husband's baptism
    # N10 and N11 sit on the event and the family themselves: the applier's record of a merge, not research
    assert ids("I4") == [], "witnessing someone else's baptism is not research on the witness"
    assert "I3" not in notes, "nothing is gathered about a living person"
    assert ids("I5") == [], "a note signed by someone off the list does not count"
    by = {n["id"]: n for n in notes["I1"]}
    assert by["N1"]["href"] == "/citation/C1/" and by["N1"]["label"] == "Parish register of Lillby" and by["N1"]["on"] == "citation"
    assert by["N7"]["href"] == "/person/I1/#notes" and by["N7"]["on"] == "person"
    assert by["N2"]["label"] == "note on a source", "a citation with no source still gets a link"

    today = dt.date(2026, 12, 22)
    oskar, tage = site.people["I1"], site.people["I4"]
    board = [{"id": "K1", "status": "open", "people": [oskar, site.people["I2"]], "updated": "2026-12-15"},
             {"id": "K2", "status": "next", "people": [oskar], "last_worked": "2026-12-20", "last_worked_by": "Annie"},
             {"id": "K3", "status": "now", "people": [oskar], "last_worked": "2026-12-01", "last_worked_by": "annie"},
             {"id": "K4", "status": "open", "people": []},
             {"id": "K5", "status": "stuck", "people": [tage]},
             {"id": "K6", "status": "done", "done": "2026-08-14", "people": [oskar]},
             {"id": "K7", "status": "open", "people": [], "last_worked": "2026-10-31"}]
    sitedata.enrich_board(site, board, {}, notes=notes, card_dates={"K1": "2026-11-10", "K2": "2026-11-10"}, today=today)
    k = {it["id"]: it for it in board}
    assert [n["id"] for n in k["K1"]["latest"]] == ["N2", "N1", "N4", "N7"], "newest first, each note once"
    assert (k["K1"]["worked"], k["K1"]["worked_by"], k["K1"]["stale"]["label"]) == ("2026-12-12", "woodside", "Quiet 10d")
    assert (k["K2"]["worked"], k["K2"]["worked_by"], k["K2"]["stale"]["label"]) == ("2026-12-20", "annie", "Worked 2d ago"), \
        "last_worked is used when it is later than every note"
    assert (k["K3"]["worked"], k["K3"]["worked_by"]) == ("2026-12-12", "woodside"), "and not when a note is later"
    assert k["K4"]["worked"] is None and k["K4"]["stale"]["label"] == "Not yet worked"
    assert k["K5"]["worked"] is None, "a card about the witness was not worked on"
    assert k["K6"]["stale"]["label"] == "Settled 14 Aug" and k["K6"]["worked"] == "2026-12-12"
    assert k["K7"]["stale"]["label"] == "Stale: 52d", "a card with no people can still carry its own date"
    assert (k["K1"]["changed"], k["K2"]["changed"], k["K3"]["changed"]) == ("2026-12-15", "2026-11-10", None), \
        "updated: the later of the card's own field and its date in git; none where neither is known"
    assert k["K1"]["changed_short"] == "15 Dec" and k["K2"]["changed_txt"] == "10 Nov 2026"

    # a date that has not come yet is a slip, not work: it is left out and the build says so
    site.notes["N9"] = _note("N9", "2027-12-10 (karel): A slip of the keyboard.")
    site.people["I1"]["notes"].append("N9")
    board = [{"id": "K1", "status": "open", "people": [oskar]}, {"id": "K8", "status": "open", "people": [], "last_worked": "2031-01-01"}]
    sitedata.enrich_board(site, board, {}, notes=sitedata.research_notes(site, ("karel", "woodside")), today=today)
    assert board[0]["worked"] == "2026-12-12" and board[1]["worked"] is None
    assert any("N9" in w for w in site.warnings) and any("K8" in w for w in site.warnings), site.warnings


def test_a_cards_searches_that_found_nothing_and_the_record_that_would_settle_it(_work):
    site = _research_site()
    today = dt.date(2026, 12, 22)
    oskar = site.people["I1"]                          # his newest research note is of 12 December
    good = {"date": "2026-12-20", "source": "Lillby parish registers, burials", "years": "1880–1899", "query": "Lund", "control_ok": True}
    board = [
        {"id": "K1", "status": "open", "people": [oskar], "deciding_record": "  The burial entry that names\n his father. ",
         "negatives": [{"date": "2026-11-09", "source": "funeral-home, school and newspaper sites", "years": "", "query": "", "control_ok": None},
                       good,
                       {"date": "2026-12-01", "source": "The county death index", "years": 1890, "control_ok": False},
                       {"date": "9 Nov 2026", "source": "a date in words"},
                       {"date": "2031-01-01", "source": "a day that has not come"},
                       {"date": "2026-12-02", "source": "  "},
                       {"date": "2026-12-03", "source": "said yes, not true", "control_ok": "yes"},
                       {"date": "2026-12-03", "source": "a number, not true", "control_ok": 1},
                       "a line of text"]},
        {"id": "K2", "status": "open", "people": [], "negatives": [{"date": "2026-12-21", "source": "The same index"},
                                                                      {"date": "2026-12-11", "source": "the  same INDEX "}]},
        {"id": "K3", "status": "open", "people": [], "negatives": {"date": "2026-12-21", "source": "not a list"}, "deciding_record": ["a list"]},
        {"id": "K4", "status": "open", "people": [oskar], "last_worked": "2026-12-21", "last_worked_by": "annie", "negatives": [good]},
        {"id": "K5", "status": "open", "people": []}]
    sitedata.enrich_board(site, board, {}, notes=sitedata.research_notes(site, ("karel", "woodside")), today=today)
    k = {it["id"]: it for it in board}
    negs = k["K1"]["negs"]
    assert [(n["date"], n["control"]) for n in negs] == [("2026-12-20", "ok"), ("2026-12-01", "fail"), ("2026-11-09", "none")], negs
    assert negs[0] == {"date": "2026-12-20", "date_txt": "20 Dec 2026", "source": "Lillby parish registers, burials",
                       "years": "1880–1899", "query": "Lund", "control": "ok", "control_label": "Control search passed"}, negs[0]
    assert negs[1]["years"] == "1890" and negs[2]["years"] == "" and negs[2]["control_label"] == "No control search recorded"
    dropped = [w for w in site.warnings if w.startswith("board K1: negative ") and " dropped — " in w]
    assert len(dropped) == 6 and any("9 Nov 2026" in w for w in dropped) and any("has not come yet" in w for w in dropped) \
        and any("'yes'" in w for w in dropped) and any("control_ok is 1" in w for w in dropped), site.warnings
    assert k["K1"]["avenues"] == 2, "a search whose control failed says nothing, so it is not one of the avenues tried"
    assert k["K1"]["deciding"] == "The burial entry that names his father.", "one line"
    assert (k["K1"]["worked"], k["K1"]["worked_by"]) == ("2026-12-20", ""), "a search that found nothing is research done that day"
    assert (k["K2"]["worked"], k["K2"]["avenues"]) == ("2026-12-21", 1), "the same source searched twice is one avenue"
    assert k["K3"]["negs"] == [] and k["K3"]["deciding"] == "" and k["K3"]["worked"] is None
    assert any(w.startswith("board K3: negatives dropped") for w in site.warnings) \
        and any(w.startswith("board K3: deciding_record dropped") for w in site.warnings), site.warnings
    assert (k["K4"]["worked"], k["K4"]["worked_by"]) == ("2026-12-21", "annie"), "last_worked is later than the search"
    assert k["K5"]["negs"] == [] and k["K5"]["avenues"] == 0 and k["K5"]["deciding"] == ""
    assert not [w for w in site.warnings if "K5" in w or "K4" in w or "K2" in w]
    again = list(board)
    sitedata.enrich_board(site, again, {}, notes=sitedata.research_notes(site, ("karel", "woodside")), today=today)
    assert again[0]["negs"] == negs, "checking a card twice gives the same list"
    # the living-name check reads every word the page shows, these included
    text = sitedata.card_text({"title": "The deed", "deciding_record": "A letter from Maja Holm",
                               "negatives": [{"source": "Asked Erik Lindqvist", "query": "Sara Lindqvist", "years": "1931"}, "text"]})
    assert all(w in text for w in ("the deed", "maja holm", "erik lindqvist", "sara lindqvist", "1931"))
    assert sitedata.card_text({"negatives": "not a list"}).strip() == ""


def _gap_site(bundle, living_names=(), child_files=()):
    return types.SimpleNamespace(warnings=[], people=bundle["people"], living_names=set(living_names),
                                 names_child=lambda rel, part=None: rel in child_files)


def test_what_the_researchers_say_of_each_gap(_work):
    t = Tree()
    dated = lambda name, g="M", **kw: t.person(name, g, events=[t.event("Birth", 1800)], **kw)      # noqa: E731
    ff, fm, mf, fff = dated("Nils Berg"), dated("Olga Berg", "F"), dated("Per Lind"), dated("Rolf Berg")
    father, mother, aunt = dated("Sten Berg"), dated("Tyra Lind", "F"), dated("Ulla Berg", "F")
    root = t.person("Vera Berg", "F", status="living")
    living_gm = t.person("Ylva Lind", "F", status="living")
    t.family(fff, None, [ff])
    t.family(ff, fm, [father])
    t.family(mf, living_gm, [mother])
    t.family(father, mother, [root])
    t.family(None, None, [aunt])
    P = t.B["people"]
    slots = checks.open_slots(t.B, root)                       # ff (mother), fm, mf (both), then fff (both)
    card = lambda cid, people=(), status="open", **kw: {"id": cid, "status": status, "title": cid, "people": [P[i] for i in people], **kw}   # noqa: E731
    board = [card("K1", avenues=2, deciding="The 1801 baptism."), card("K2", avenues=5), card("K3", [ff, fm]),
             card("K4", [ff], status="done"), card("K5", [fm], avenues=1)]
    raw = {"_readme": "kept by hand", "items": [
        {"person": ff, "mother": "probable", "father": "confirmed", "card": "K1", "note": "The 1801 baptism\n names her."},
        {"person": fm, "father": "brick_wall", "mother": "stalled", "card": "K2"},
        {"person": mf, "father": "brick_wall", "card": "K9"},
        {"person": fm, "father": "open"},                                    # listed twice
        {"person": fff, "father": "certain"},                                # not one of the seven words
        {"person": fff},                                                     # no status at all
        {"person": "I9999", "father": "open"},                               # nobody on the site
        {"father": "open"}, "a line of text",                                # no person
        {"person": aunt, "father": "open"},                                  # not an ancestor
        {"person": living_gm, "mother": "open"}]}                            # an ancestor shown by name only
    site = _gap_site(t.B)
    fr = sitedata.frontier(site, slots, raw, board)
    rows = {r["person"]["id"]: r for r in fr["rows"]}
    assert list(rows) == [ff, fm, mf, fff] and (fr["people"], fr["slots"], fr["judged"], fr["wall"]) == (4, 7, 4, 5), fr["judged"]
    assert [(g["gen"], g["name"], g["slots"], g["open"]) for g in fr["gens"]] == [(2, "Grandparents", 5, True), (3, "Great-grandparents", 2, True)]
    assert rows[ff]["status"] == {"mother": "probable"} and rows[ff]["labels"] == {"mother": "Probable"} and rows[ff]["same"]
    assert [c["id"] for c in rows[ff]["cards"]] == ["K1", "K3"], "the card named first, then the open cards on the person; not a settled one"
    assert rows[ff]["note"] == "The 1801 baptism names her." and rows[ff]["deciding"] == "The 1801 baptism."
    assert (rows[ff]["logged"], rows[ff]["short_of_wall"]) == (2, False)
    assert rows[fm]["status"] == {"father": "brick_wall", "mother": "stalled"} and not rows[fm]["same"]
    assert (rows[fm]["logged"], rows[fm]["short_of_wall"]) == (5, False) and [c["id"] for c in rows[fm]["cards"]] == ["K2", "K3", "K5"]
    assert rows[mf]["status"] == {"father": "stalled", "mother": "unassessed"} and rows[mf]["cards"] == [], \
        "marked a brick wall with nothing logged: shown as stalled until five different searches are"
    assert (rows[mf]["logged"], rows[mf]["short_of_wall"], rows[mf]["labels"]["father"]) == (0, True, "Stalled")
    assert rows[fff]["status"] == {"father": "unassessed", "mother": "unassessed"} and rows[fff]["same"] and rows[fff]["logged"] is None
    assert [(s["key"], s["n"]) for s in fr["by_status"]] == [("unassessed", 3), ("open", 0), ("stalled", 2), ("brick_wall", 1),
                                                             ("disputed", 0), ("probable", 1), ("confirmed", 0)]
    w = site.warnings
    dropped = [x for x in w if " dropped — " in x]
    assert len(dropped) == 6, w
    for want in (f"frontier {fm}: dropped — listed twice", f"frontier {fff}: dropped — father is 'certain'",
                 f"frontier {fff}: dropped — it gives no status", "frontier I9999: dropped — there is no such person",
                 "frontier entry 8: dropped", "frontier entry 9: dropped"):
        assert any(x.startswith(want) for x in w), (want, w)
    for want in (f"frontier {ff}: the father is on record now", f"frontier {mf}: card 'K9' is not on the board",
                 f"frontier {mf}: marked a brick wall with 0 of 5", f"frontier {aunt}: not used", f"frontier {living_gm}: not used"):
        assert any(x.startswith(want) for x in w), (want, w)
    assert not any("brick wall" in x and fm in x for x in w), "five searches are logged on its card"
    assert not any(n in " ".join(w) for n in ("Ylva", "Lind", "Berg")), "the build log is public: ids, never names"
    assert not any(r["person"]["id"] in (living_gm, root, aunt) for r in fr["rows"])

    # nothing kept by hand: every gap is there, not yet looked at; the open cards are still linked
    site = _gap_site(t.B)
    fr = sitedata.frontier(site, slots, None, board)
    assert fr["judged"] == 0 and fr["people"] == 4 and site.warnings == [] and [c["id"] for c in fr["rows"][0]["cards"]] == ["K3"]
    assert all(set(r["status"].values()) == {"unassessed"} and r["note"] == "" and r["deciding"] == "" for r in fr["rows"])
    # a note that names a living person, a note that is not text, a file that is not a list, a file that names a child
    site = _gap_site(t.B, living_names={"ylva lind"})
    fr = sitedata.frontier(site, slots, {"items": [{"person": ff, "mother": "open", "note": "Ask Ylva Lind about her."},
                                                    {"person": fm, "mother": "open", "note": ["a list"]}]}, [])
    assert fr["judged"] == 0 and len(site.warnings) == 2 and "names a living person" in site.warnings[0] and "is not text" in site.warnings[1]
    for bad in ({"items": {"person": ff}}, [{"person": ff, "mother": "open"}], "text"):
        site = _gap_site(t.B)
        assert sitedata.frontier(site, slots, bad, [])["judged"] == 0 and site.warnings == ["frontier: dropped — frontier.json holds one list, called items"]
    site = _gap_site(t.B, child_files={"research/frontier.json"})
    fr = sitedata.frontier(site, slots, {"items": [{"person": ff, "mother": "open"}]}, [])
    assert fr["judged"] == 0 and fr["people"] == 4 and site.warnings == ["frontier: dropped — frontier.json names a child under 18 (the export report says where)"]
    assert sitedata.frontier(_gap_site(t.B), [], None, [])["rows"] == []
    # the nearest generations open, the far ones folded: never fewer than two open, about thirty people at most
    many = [{"person": ff, "gen": g, "missing": ["father"]} for g in (3, 4, 5, 6, 7) for _ in range(12)]
    assert [g["open"] for g in sitedata.frontier(_gap_site(t.B), many, None, [])["gens"]] == [True, True, False, False, False]
    assert sitedata.generation_name(1) == "Parents" and sitedata.generation_name(4) == "2× great-grandparents"


def test_how_long_since_a_question_was_worked_on(_work):
    today = dt.date(2026, 12, 21)
    label = lambda worked, status="open", done=None: sitedata.staleness(worked, today, status, done)     # noqa: E731
    assert (label("2026-12-21")["label"], label("2026-12-21")["cls"]) == ("Worked today", "fresh")
    assert label("2026-12-18")["label"] == "Worked 3d ago"
    assert (label("2026-12-14")["label"], label("2026-12-14")["cls"]) == ("Worked 7d ago", "fresh")       # a week is still fresh
    assert (label("2026-12-13")["label"], label("2026-12-13")["cls"]) == ("Quiet 8d", "quiet")
    assert label("2026-12-02")["label"] == "Quiet 19d"
    assert (label("2026-11-21")["label"], label("2026-11-21")["cls"]) == ("Quiet 30d", "quiet")           # thirty days is still quiet
    assert (label("2026-11-20")["label"], label("2026-11-20")["cls"]) == ("Stale: 31d", "stale")
    assert label("2026-10-31")["label"] == "Stale: 51d"
    assert (label(None)["label"], label(None)["cls"]) == ("Not yet worked", "never")
    assert label("not a date")["cls"] == "never"
    assert label("2026-12-20", "done", "2026-08-14")["label"] == "Settled 14 Aug", "a settled card is not stale, whatever its age"
    assert label(None, "done", "2025-08-14")["label"] == "Settled 14 Aug 2025" and label(None, "done")["label"] == "Settled"
    assert label("2026-12-25")["label"] == "Worked today", "a day ahead (another time zone) is today, not minus four"


# ---------------------------------------------------------------- what git knows: people added, each card's last edit
def test_people_added_are_counted_from_one_export_to_the_next(_work):
    day = 86400
    ref = 1_800_000_000                                       # tonight's export
    exports = {"e0": {"I1", "I2"},                            # 40 days ago: two people
               "e1": {"I1", "I2", "I3"},                      # 8 days ago: one more
               "e2": {"I1", "I2", "I3", "I4", "I9"},          # last night
               "e3": {"I1", "I2", "I3", "I4", "I5", "I6"}}    # tonight: I9 has been merged away, two are new
    snaps = [(ref, "e3"), (ref - day + 40, "e2"), (ref - 8 * day, "e1"), (ref - 40 * day, "e0")]      # newest first
    got = gitlog.added_since(exports["e3"], ref, [1, 7, 30, 365], snaps, exports.get)
    assert got == {1: 2, 7: 3, 30: 4, 365: None}, got
    # day: against last night's export, though it was made 40 seconds after the day began; someone since removed is not "added"
    # week: against the export of 8 days ago, the one the site was showing when the week began
    # month: against the export of 40 days ago, for the same reason
    # year: the history is 40 days long, so no count is given (one from a later start would say less than its label)
    assert gitlog.added_since_start(exports["e3"], snaps, exports.get) == 4
    assert gitlog.added_since(exports["e3"], ref, [1], [(ref, "e3")], exports.get) == {1: None}, "one export is no history"
    assert gitlog.added_since(exports["e3"], ref, [1], snaps, lambda _k: None) == {1: None}, "an export that cannot be read"
    assert gitlog.added_since_start(exports["e3"], [], exports.get) is None
    # an extra export in the afternoon does not shrink "the last day" to a few hours
    snaps = [(ref, "e3"), (ref - 10 * 3600, "e2"), (ref - day, "e1")]
    assert gitlog.added_since(exports["e3"], ref, [1], snaps, exports.get) == {1: 3}


def _git_repo(path):
    """A git repository for a test, or None where there is no git. commit(when, message) commits everything."""
    if not shutil.which("git"):
        return None
    os.makedirs(path, exist_ok=True)
    base = ["git", "-C", path, "-c", "user.name=Site test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
            "-c", "core.autocrlf=false"]
    if subprocess.run(base + ["init", "-q"], capture_output=True).returncode != 0:
        return None

    def commit(when, message):
        env = dict(os.environ, GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
        subprocess.run(base + ["add", "-A"], check=True, capture_output=True, env=env)
        subprocess.run(base + ["commit", "-q", "-m", message], check=True, capture_output=True, env=env)
    return commit


def test_each_card_is_dated_by_the_last_commit_that_changed_it(work):
    repo = os.path.join(work, "repo")
    commit = _git_repo(repo)
    if not commit:
        print("    (skipped: no git here)")
        return
    board = os.path.join(repo, "content", "research", "board.json")
    stories = os.path.join(repo, "content", "stories")
    bundle = os.path.join(repo, "data", "bundle.json")
    for d in (os.path.dirname(board), stories, os.path.dirname(bundle)):
        os.makedirs(d)

    def put(path, obj, **kw):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(obj, f, **kw)

    r1 = {"id": "R1", "status": "open", "title": "The farm deed at Sjöbo", "summary": "Where is it?"}     # not ASCII, on purpose
    r2 = {"id": "R2", "status": "open", "title": "The boat", "summary": "Who built it?"}
    put(board, {"items": [r1, r2]}, indent=2, ensure_ascii=False)
    put(os.path.join(stories, "stories.json"), {"title": "Stories"})
    put(bundle, {"people": {"I1": {"name": "Åsa"}, "I2": {}}}, ensure_ascii=False)
    commit("2026-11-07T10:00:00+00:00", "the board, two cards")
    r2b = dict(r2, summary="Built at Lillby in 1931.")
    put(board, {"items": [r1, r2b]}, indent=2)
    commit("2026-11-20T10:00:00+00:00", "R2: what was found")
    put(board, {"_readme": "reordered, respaced, nothing said differently", "items": [r2b, r1]})
    put(bundle, {"people": {"I1": {}, "I2": {}, "I3": {}}})
    commit("2026-12-01T10:00:00+00:00", "tidy the file; tonight's export")
    r3 = {"id": "R3", "status": "next", "title": "The school records", "summary": "Not yet looked for."}
    put(board, {"_readme": "reordered, respaced, nothing said differently", "items": [r2b, r1, r3]})
    commit("2026-12-15T10:00:00+00:00", "a new card")

    dates = {k: v[:10] for k, v in gitlog.card_dates(board).items()}
    assert dates == {"R1": "2026-11-07", "R2": "2026-11-20", "R3": "2026-12-15"}, dates
    # editing R2 moved R2 only; reordering and respacing the file moved nothing; a new card is dated from its first commit
    assert (gitlog.last_commit(stories) or "")[:10] == "2026-11-07", "the stories last changed with the first commit"
    assert (gitlog.last_commit(os.path.dirname(board)) or "")[:10] == "2026-12-15"
    top, rel = gitlog.repo_of(bundle)
    assert top and rel == "data/bundle.json", (top, rel)
    snaps = gitlog.commits(top, rel)
    assert len(snaps) == 2 and snaps[0][0] > snaps[1][0], "the two commits that changed the bundle, newest first"
    assert gitlog.people_at(top, snaps[1][1], rel) == {"I1", "I2"} and gitlog.people_at(top, snaps[0][1], rel) == {"I1", "I2", "I3"}
    assert gitlog.people_at(top, "0" * 40, rel) is None
    # git's output is read as UTF-8 whatever the locale says (the files hold Š and ö as they are)
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import gitlog; "
            "print(sorted(gitlog.people_at(sys.argv[2], sys.argv[3], sys.argv[4])), len(gitlog.card_dates(sys.argv[5])))")
    plain_env = dict(os.environ, LC_ALL="C", LANG="C", PYTHONUTF8="0", PYTHONCOERCECLOCALE="0")
    r = subprocess.run([sys.executable, "-c", code, str(HERE), top, snaps[1][1], rel, board], capture_output=True, text=True, env=plain_env)
    assert r.returncode == 0 and r.stdout.strip() == "['I1', 'I2'] 3", r.stdout + r.stderr

    # an edit not yet committed changes no date; a card that exists only in the working copy has none
    put(board, {"items": [r2b, dict(r1, summary="Edited, not committed."), r3, {"id": "R4", "status": "open", "title": "New"}]})
    dates = {k: v[:10] for k, v in gitlog.card_dates(board).items()}
    assert dates.get("R1") == "2026-11-07" and "R4" not in dates, dates

    # where the history is not at hand nothing is guessed: a shallow copy (the pull-request check), a plain folder
    shallow = os.path.join(work, "shallow")
    r = subprocess.run(["git", "clone", "-q", "--depth", "1", "file://" + repo, shallow], capture_output=True, text=True)
    if r.returncode == 0:
        inside = os.path.join(shallow, "content", "research", "board.json")
        assert gitlog.repo_of(inside) == (None, None) and gitlog.card_dates(inside) == {}
        assert gitlog.last_commit(os.path.join(shallow, "content", "stories")) is None
    plain = os.path.join(work, "plain")
    os.makedirs(plain)
    put(os.path.join(plain, "board.json"), {"items": [r1]})
    assert gitlog.card_dates(os.path.join(plain, "board.json")) == {} and gitlog.last_commit(plain) is None
    assert gitlog.repo_of(os.path.join(plain, "nothing-here.json")) == (None, None)


# ---------------------------------------------------------------- the pages, built from the export test's invented tree
def _export_helpers():
    spec = importlib.util.spec_from_file_location("export_tests", ROOT / "export" / "test_gramps_export.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_pages_keep_the_privacy_rules(work):
    try:
        import jinja2, markdown  # noqa: F401
    except ImportError:
        print("    (skipped: jinja2/markdown not installed)")
        return
    try:
        x = _export_helpers()
        t, h = x.lindqvist()
        rc, B, _text, report, err, out = x.run_export(t, work)
    except (AttributeError, TypeError, ValueError) as e:
        print(f"    (skipped: the export test's helpers have changed: {e})")
        return
    assert rc == 0, report[-2000:] + err
    cfg = json.load(open(ROOT / "site" / "config.json", encoding="utf-8"))
    cfg.update({"lines": [], "root_person": t.gid(h["erik"])})
    cfg_path = os.path.join(work, "config.json")
    json.dump(cfg, open(cfg_path, "w", encoding="utf-8"))
    site = os.path.join(work, "_site")
    r = subprocess.run([sys.executable, str(ROOT / "site" / "build.py"), "--bundle", os.path.join(out, "data", "bundle.json"),
                        "--media", os.path.join(out, "media"), "--config", cfg_path, "--content", os.path.join(out, "content"),
                        "--out", site], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr

    def page(rel):
        return open(os.path.join(site, rel), encoding="utf-8").read()

    for rel in ("lines/index.html", "records/index.html", "numbers/index.html", "search/index.html", "cs/index.html",
                "research/health/index.html", "research/R2/index.html", "data/search.json", "data/days.json", "sitemap.xml",
                "robots.txt"):
        assert os.path.exists(os.path.join(site, rel)), f"{rel} was not built"
    assert not os.path.exists(os.path.join(site, "research", "R1")), "a card that names a child has no page either"

    children = {t.gid(h[k]) for k in ("tove", "nils", "young_anton")}
    living = {t.gid(h[k]) for k in ("erik", "maja", "ingrid", "sara", "saga")}
    full = {t.gid(h[k]) for k in ("anton", "ebba")}
    search = json.loads(page("data/search.json"))
    ids = {p[0] for p in search["people"]}
    assert not ids & children and living | full <= ids, "the living are in the search index, children under 18 are not"
    for p in search["people"]:
        if p[0] in living:
            assert p[2] == "" and p[5] == 1, f"a living person has no years in the index: {p}"
    maja = next(p for p in search["people"] if p[0] == t.gid(h["maja"]))
    assert "Lindqvist" in maja[1] + " " + maja[4], "a married name finds her"
    everything = fold(json.dumps(search, ensure_ascii=False))
    assert "tove" not in everything and "nils" not in everything
    days = json.loads(page("data/days.json"))
    day_ids = {row[2] for rows in days.values() for row in rows}
    assert day_ids and day_ids <= full | set(B["families"]), "On this day holds only people shown in full"
    assert "04-02" in days, "Anton was born on 2 April"

    for pid in living:
        html = page(f"person/{pid}/index.html")
        assert '<meta name="robots" content="noindex">' in html, f"{pid}: a living relative's page is not for search engines"
        assert 'class="brief"' not in html, "and has no life summary"
    ebba = page(f"person/{t.gid(h['ebba'])}/index.html")
    assert '<meta name="robots" content="index,follow">' in ebba
    assert re.search(r'<p class="brief">Ebba \(Berg\) Lindqvist was born on 2 February 1905\. She died on 3 March 1980, aged 75\.</p>',
                     ebba), re.search(r'<p class="brief">.*?</p>', ebba, re.S)
    sm = page("sitemap.xml")
    assert f"/person/{t.gid(h['anton'])}/" in sm and not any(f"/person/{pid}/" in sm for pid in living | children)
    health = page("research/health/index.html")
    for pid in living | children:
        assert f"/person/{pid}/" not in health, "no living person is the subject of a check"
    assert "The 1931 deed" in page("research/R2/index.html") and 'id="R2"' in page("research/index.html")
    assert 'aria-current="page"' in page("stories/lake/index.html") and "forty years" in page("stories/lake/index.html")

    # the counter on the home page, and when each question was last worked on. Built in a folder with no history:
    # the totals are there, and every line that needs the history is left out, not guessed
    def words(html):
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()

    def strip_of(html):
        return words(html[html.index('<section class="strip"'):].split("</section>")[0])

    n_full, n_living = B["meta"]["counts_people"]["full"], B["meta"]["counts_people"]["living"]
    home = strip_of(page("index.html"))
    assert home.startswith(f"{n_full + n_living} people on the site {n_full} with their records · {n_living} living, by name only"), home
    assert "People added" not in home and "records changed" in home and "Full activity table" in home, home
    assert 'href="/research/health/#activity"' in page("index.html") and 'id="activity"' in health
    assert "People added" not in health and "(edited or added)" in health
    index = page("research/index.html")
    assert 'data-f-sort="stale"' in index and re.search(r'id="R2"[^>]*data-worked=""', index), "sortable; R2 has no date yet"
    assert "Not yet worked" in words(index) and "updated" not in words(index.split('id="R2"')[1].split("</article>")[0])
    assert "Stories last changed" not in page("stories/index.html")
    assert "No research note is on record" in page("research/R2/index.html")

    # the same site inside a repository with a history: an earlier export without Ebba, a board that links R2 to
    # Anton, and a research note about him dated three days before the build
    commit = _git_repo(out)
    if not commit:
        print("    (the history half skipped: no git here)")
        return
    made = dt.datetime.fromisoformat(B["meta"]["generated"].replace("Z", "+00:00"))
    today = made.date()
    bundle_path = os.path.join(out, "data", "bundle.json")
    board_path = os.path.join(out, "content", "research", "board.json")
    anton, ebba = t.gid(h["anton"]), t.gid(h["ebba"])
    now_b = json.load(open(bundle_path, encoding="utf-8"))
    a_note = next(n for n in now_b["notes"].values() if n["id"] in now_b["people"][anton]["notes"])
    worked = (today - dt.timedelta(days=3)).isoformat()
    now_b["notes"]["N9001"] = dict(a_note, id="N9001", type="Research", text=f"{worked} (karel): Read the 1931 deed book at Lillby.")
    now_b["notes"]["N9002"] = dict(a_note, id="N9002", type="Research", text=f"Validator (some-model, {today.isoformat()}): supports the claim.")
    now_b["people"][anton]["notes"] += ["N9001", "N9002"]
    before = json.loads(json.dumps(now_b))
    del before["people"][ebba]                                   # the earlier export had one person fewer
    board = json.load(open(board_path, encoding="utf-8"))
    next(it for it in board["items"] if it["id"] == "R2")["people"] = [anton]
    board["items"].append({"id": "R3", "status": "open", "line": "konecny", "title": "The boat shed", "summary": "Who built it?",
                           "people": [anton], "last_worked": worked, "last_worked_by": "Erik Lindqvist"})     # a living relative, in full
    json.dump(board, open(board_path, "w", encoding="utf-8"))
    json.dump(before, open(bundle_path, "w", encoding="utf-8"))
    first = made - dt.timedelta(days=20)
    commit(first.isoformat(), "the export of twenty days ago; the board")
    json.dump(now_b, open(bundle_path, "w", encoding="utf-8"))
    commit(made.isoformat(), "tonight's export")
    site2 = os.path.join(work, "_site2")
    r = subprocess.run([sys.executable, str(ROOT / "site" / "build.py"), "--bundle", bundle_path, "--media", os.path.join(out, "media"),
                        "--config", cfg_path, "--content", os.path.join(out, "content"), "--out", site2, "--today", today.isoformat()],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "board R3: dropped" in r.stdout and not os.path.exists(os.path.join(site2, "research", "R3")), \
        "a card that gives a living person's full name in any field it shows is left out, last_worked_by included"

    def page2(rel):
        return open(os.path.join(site2, rel), encoding="utf-8").read()

    home = strip_of(page2("index.html"))
    assert re.search(r"People added \+1 \+1 – ", home), home         # day and week: Ebba; month: the history is 20 days long
    health2 = words(page2("research/health/index.html"))
    assert re.search(r"People added \+1 \+1 – – ", health2), health2[health2.find("People added") - 80:][:260]   # nor a year
    index = page2("research/index.html")
    card = index.split('id="R2"')[1].split("</article>")[0]
    assert f'data-worked="{worked}"' in card and "Worked 3d ago" in card, words(card)
    assert re.search(r"updated \d{1,2} [A-Z][a-z]{2}", words(card)), words(card)
    r2 = words(page2("research/R2/index.html"))
    assert re.search(r"Last worked on \d{1,2} [A-Z][a-z]{2} \d{4} \(karel\) · Card updated \d{1,2} [A-Z][a-z]{2} \d{4}", r2), r2[:400]
    assert "Read the 1931 deed book at Lillby." in r2 and "supports the claim" not in r2, "the checker's note is not research"
    assert re.search(r"Stories last changed \d{1,2} [A-Z][a-z]+ \d{4}\.", words(page2("stories/index.html")))
    for html in (page2("index.html"), index, page2("research/R2/index.html")):
        text = fold(words(html))
        assert "tove" not in text and "nils" not in text, "no child is named in any of the new parts"
    for pid in living | children:
        assert f"/person/{pid}/" not in index, "the board links only people shown in full"


def test_the_worklists_the_searches_and_the_edge_of_the_tree_on_the_pages(work):
    """Site update 25f, on the export test's invented tree with a little more in it: a daughter known only from a
    memorial site, a record and its index on her father's birth, and nothing at all cited for her mother."""
    try:
        import jinja2, markdown  # noqa: F401
    except ImportError:
        print("    (skipped: jinja2/markdown not installed)")
        return
    try:
        x = _export_helpers()
        t, h = x.lindqvist()
        person = lambda handle: next(p for p in t.t["people"] if p["handle"] == handle)      # noqa: E731
        k_birth = t.event("Birth", 1930, 5, 5)
        karin = t.person("Karin", "Lindqvist", gender=0, events=[k_birth, t.event("Death", 1990, 6, 6)])
        fam = next(f for f in t.t["families"] if f["father_handle"] == h["anton"])
        fam["child_ref_list"].append({"ref": karin, "frel": "Birth", "mrel": "Birth", "private": False, "citation_list": [], "note_list": []})
        person(karin)["parent_family_list"].append(fam["handle"])
        a_birth = person(h["anton"])["event_ref_list"][0]["ref"]
        c_grave = t.citation(t.source("Find a Grave memorial 7: Karin Lindqvist"), "memorial 7", confidence=3, tier="compiled", on=[k_birth])
        c_rec = t.citation(t.source("Lillby parish registers"), "births 1900, no. 12", confidence=4, tier="record", on=[a_birth])
        c_idx = t.citation(t.source("Sweden, Indexed Birth Records"), "Anton, 1900", on=[a_birth])
        anton, ebba, erik, maja = (t.gid(h[k]) for k in ("anton", "ebba", "erik", "maja"))
        board = {"reviewed": "2026-11-20", "items": [
            x.BOARD["items"][0],                                             # R1 names a child: the site leaves it out, as before
            {"id": "R2", "status": "open", "line": "konecny", "title": "Anton's parents", "summary": "Who were they?", "people": [anton],
             "deciding_record": "The 1900 baptism at Lillby, which names both parents.",
             "negatives": [{"date": "2026-11-09", "source": "The county death index", "years": "1890–1910", "query": "Lindqvist",
                            "control_ok": True},
                           {"date": "9 November", "source": "a date in words"}]},
            {"id": "R3", "status": "open", "line": "konecny", "title": "The deed", "summary": "Where is it?", "people": [],
             "negatives": [{"date": "2026-11-10", "source": "Asked Maja Holm"}]}]}             # a living relative, in full
        frontier = {"items": [{"person": anton, "father": "probable", "mother": "stalled", "card": "R2",
                               "note": "The 1900 baptism should name them."},
                              {"person": ebba, "father": "sure"},                              # not one of the seven words
                              {"person": erik, "father": "open"}]}                             # living: nothing is said of him
        rc, B, _text, report, err, out = x.run_export(t, work, extra={"research/board.json": board, "research/frontier.json": frontier})
    except (AttributeError, TypeError, ValueError, StopIteration, KeyError, IndexError) as e:
        print(f"    (skipped: the export test's helpers have changed: {e!r})")
        return
    assert rc == 0, report[-2000:] + err
    karin, c_grave, c_rec, c_idx = t.gid(karin), t.gid(c_grave), t.gid(c_rec), t.gid(c_idx)
    cfg = json.load(open(ROOT / "site" / "config.json", encoding="utf-8"))
    cfg.update({"lines": [], "root_person": erik})
    cfg_path = os.path.join(work, "config.json")
    json.dump(cfg, open(cfg_path, "w", encoding="utf-8"))
    site = os.path.join(work, "_site")
    r = subprocess.run([sys.executable, str(ROOT / "site" / "build.py"), "--bundle", os.path.join(out, "data", "bundle.json"),
                        "--media", os.path.join(out, "media"), "--config", cfg_path, "--content", os.path.join(out, "content"),
                        "--out", site, "--today", "2026-12-01"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr

    def page(rel):
        return open(os.path.join(site, rel), encoding="utf-8").read()

    def words(html):
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()

    def group(html, key):
        return html[html.index(f'id="chk-{key}"'):].split("</details>")[0]

    living = {t.gid(h[k]) for k in ("erik", "maja", "ingrid", "sara", "saga")}
    children = {t.gid(h[k]) for k in ("tove", "nils", "young_anton")}

    # the three worklists on the checks page
    health = page("research/health/index.html")
    link = words(group(health, "tree-parent"))
    assert "Karin Lindqvist daughter of Anton Lindqvist and Ebba Berg. The link cites only Find a Grave." in link, link
    assert f'href="/citation/{c_grave}/"' in group(health, "tree-parent") and "needs a decision" in link
    thin = words(group(health, "confirmed-no-original"))
    assert "worklist" in thin and "nothing is cited. Direct line, 1 generation back." in thin and "Ebba" in thin, thin
    assert "Karin Lindqvist 1 source, none an original record (1 Find a Grave). Not on the direct line; a source is rated high." in thin, thin
    assert thin.index("Ebba") < thin.index("Karin"), "the direct line first"
    assert f"/person/{anton}/" not in group(health, "confirmed-no-original"), "Anton has the register entry"
    beside = group(health, "derivative-alongside-original")
    assert "birth, 2 April 1900, cites a record and also an index." in words(beside), words(beside)
    assert beside.index(f"/citation/{c_rec}/") < beside.index(f"/citation/{c_idx}/"), "the record, then the index beside it"
    assert re.search(rf'href="/citation/{c_rec}/">{c_rec} <small>record</small>', beside), beside[:600]
    for cid in (c_grave, c_rec, c_idx):
        assert os.path.exists(os.path.join(site, "citation", cid, "index.html")), f"{cid}: every source a worklist names has its page"
    assert "not counted in the numbers above" in words(health) and 'href="/research/frontier/"' in health

    # a card's searches that found nothing, and the record that would settle it
    r2 = words(page("research/R2/index.html"))
    assert "The record that would settle it The 1900 baptism at Lillby, which names both parents." in r2, r2[:500]
    assert "Searched, and not found" in r2 and "9 Nov 2026 The county death index 1890–1910 Searched for: Lindqvist Control search passed" in r2, r2
    assert "a date in words" not in r2 and "board R2: negative 2 dropped — its date is not YYYY-MM-DD" in r.stdout, r.stdout
    assert "Last worked on 9 Nov 2026" in r2, "the search is the newest research on the question"
    assert "board R3: dropped — names a living person" in r.stdout and not os.path.exists(os.path.join(site, "research", "R3")), \
        "what a search says was searched is read for living names like the rest of the card"
    index = page("research/index.html")
    assert re.search(r'<a class="wide" href="/research/frontier/"><b>4</b><span>parents still to find on the direct line</span></a>', index)

    # the edge of the tree
    gaps = page("research/frontier/index.html")
    text = words(gaps)
    assert "These are the 2 direct ancestors of Erik, the person this site starts from" in text and "4 parents to find" in text, text[:400]
    rows = gaps[gaps.index('<ul class="frlist">'):].split("</ul>")[0].split("<li>")[1:]
    assert len(rows) == 2 and f"/person/{anton}/" in rows[0] and f"/person/{ebba}/" in rows[1], "his father's side first"
    first, second = words(rows[0]), words(rows[1])
    assert "Father Probable Mother Stalled Research card R2" in first and "The 1900 baptism should name them." in first, first
    assert "Would settle it: The 1900 baptism at Lillby, which names both parents." in first and 'href="/research/R2/"' in rows[0]
    assert "1 different search logged as coming up empty." in first, first
    assert "Father and mother Not yet looked at" in second and "Research card" not in second, second
    assert f"frontier {ebba}: dropped — father is 'sure'" in r.stdout and f"frontier {erik}: not used" in r.stdout, r.stdout
    assert "/research/frontier/" in page("sitemap.xml")
    for html, where in ((gaps, "the edge of the tree"), (health, "the checks"), (page("research/R2/index.html"), "the card")):
        for pid in living | children:
            assert f"/person/{pid}/" not in html, f"{where}: nobody shown by name only is linked"
        low = fold(words(html[html.index("<main"):html.index("</main>")]))
        assert "tove" not in low and "nils" not in low and "maja" not in low, f"{where}: no child and no living relative is named"
    assert "Erik" in text and "Lindqvist, the person" not in text, "the starting person is a first name, as everywhere"
    log = "\n".join(ln for ln in r.stdout.splitlines() if ln.startswith("warning: frontier") or "negative" in ln)
    assert log and not any(n in log for n in ("Erik", "Ebba", "Lindqvist", "Maja")), f"the build log is public: ids only: {log}"

    # nothing kept by hand: the page is there all the same, with every gap not yet looked at
    os.remove(os.path.join(out, "content", "research", "frontier.json"))
    site2 = os.path.join(work, "_site2")
    r = subprocess.run([sys.executable, str(ROOT / "site" / "build.py"), "--bundle", os.path.join(out, "data", "bundle.json"),
                        "--media", os.path.join(out, "media"), "--config", cfg_path, "--content", os.path.join(out, "content"),
                        "--out", site2, "--today", "2026-12-01"], capture_output=True, text=True)
    assert r.returncode == 0 and "warning: frontier" not in r.stdout, r.stdout + r.stderr
    rows = open(os.path.join(site2, "research", "frontier", "index.html"), encoding="utf-8").read()
    rows = rows[rows.index('<ul class="frlist">'):].split("</ul>")[0].split("<li>")[1:]
    assert "Father and mother Not yet looked at Research card R2" in words(rows[0]), "the open card on him is linked by itself"
    # no starting person: no direct line, so no page and no tile; the checks page still stands
    cfg["root_person"] = ""
    json.dump(cfg, open(cfg_path, "w", encoding="utf-8"))
    site3 = os.path.join(work, "_site3")
    r = subprocess.run([sys.executable, str(ROOT / "site" / "build.py"), "--bundle", os.path.join(out, "data", "bundle.json"),
                        "--media", os.path.join(out, "media"), "--config", cfg_path, "--content", os.path.join(out, "content"),
                        "--out", site3, "--today", "2026-12-01"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert not os.path.exists(os.path.join(site3, "research", "frontier")) and "/research/frontier/" not in open(
        os.path.join(site3, "research", "index.html"), encoding="utf-8").read()
    assert 'id="chk-tree-parent"' in open(os.path.join(site3, "research", "health", "index.html"), encoding="utf-8").read()


# ---------------------------------------------------------------- the archive: records, and the readings of them
def _png(path, w, h):
    """a small plain PNG, so a test needs no image library"""
    import struct
    import zlib

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    rows = b"".join(b"\x00" + b"\xd8\xcc\xb0" * w for _ in range(h))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def test_a_record_is_dated_and_named_from_its_citation(work):
    kind = artifacts.record_kind
    assert kind("1940 United States Federal Census") == "census"
    assert kind("Lillby parish registers (regional archive)", "LB 4 baptisms") == "parish-register"
    assert kind("Quebec, Canada, Vital and Church Records (Drouin Collection), 1621-1968") == "parish-register"
    assert kind("U.S., World War I Draft Registration Cards, 1917-1918") == "military"
    assert kind("U.S., Find a Grave Index, 1600s-Current") == "gravestone"
    assert kind("Minnesota, U.S., Death Index, 1908-2017") == "civil"
    assert kind("The Lillby Herald") == "newspaper"
    assert kind("New York, U.S., Arriving Passenger and Crew Lists") == "passenger"
    assert kind("Rhode Island, U.S., Wills and Probate Records") == "probate", "an island is not land"
    assert kind("", "", "") == "other"
    assert kind("Something unheard of", "a census page") == "census", "the page decides when the title says nothing"
    year = artifacts.record_year
    assert year({"year": 1950}, "anything 1912") == (1950, True), "the citation's own date first"
    assert year(None, "Year: 1940; Census Place: Lillby; Roll: m-t0627-04495; Page: 1B") == (1940, False)
    assert year(None, "Lillby 20, deaths 1861–1888, spread 1872–74, row 8, d. 7 Apr 1874") == (1874, False), "a span dates nothing"
    assert year(None, "memorial 12345, accessed 3 Nov 2026") == (None, False), "nor does the day it was looked up"
    assert year(None, "born 1889; household of 1940", known={1940}) == (1940, False), "a year a fact also carries is preferred"
    assert year(None, "", None) == (None, False)
    for number in ("Registration County: Milwaukee County; NARA M1509 (Ancestry dbid 6482, rec 17407529)",
                   "record 28615741 (same record as citation C1707, image already on C1707)", "Roll: T625_1994; Page: 7B; film 1953x"):
        assert year(None, number) == (None, False), f"four digits inside a roll or record number are not a year: {number}"
    assert year(None, "NARA M1509; registered 5 June 1917") == (1917, False)
    assert year(None, "born 1889; household of 1940", known={1889}, within=(1940, 1940)) == (1940, False), "nor a year the title rules out"
    assert year(None, "b. 13 Feb 1898", known={1898}, within=(1917, 1918)) == (None, False)
    assert artifacts.title_year("1940 United States Federal Census") == 1940
    assert artifacts.title_year("Vital and Church Records, 1621-1968") is None
    rng = artifacts.title_range
    assert rng("U.S., World War I Draft Registration Cards, 1917-1918") == (1917, 1918) and rng("Death Records, 1907-2017") == (1907, 2017)
    assert rng("Lillby parish, births N 4727 (1870–1886)") == (1870, 1886) and rng("Petition no. 855, 28 Dec 1921 (vol 5, img571)") == (1921, 1921)
    for limit in ("Town Birth Records, pre-1870 (Barbour Collection)", "Find a Grave Index, 1600s-Current", "Baptisms to 1812", "Deaths from 1900",
                  "State Censuses, 1747, 1782", "Death Records, 1959-1967 & 1969-1997", "The Lillby Herald", "registers, RO02 deaths, vol 30067788"):
        assert rng(limit) is None, f"a limit, several years or none set nothing: {limit}"
    assert artifacts.detect_languages("Pater: Wenceslaus, domkář; baptizatus est") == ["cs", "la"]
    assert artifacts.detect_languages("Born 29 Jan 1864, baptized 31 Jan 1864.") == [], "an English summary says nothing of the record's language"
    assert artifacts.descriptive("Lillby parish, marriages 1866, folio 14")
    assert not artifacts.descriptive("Family Tree_media/M-T0627-04495-00403.jpg") and not artifacts.descriptive("8721404393_491f75acf7_b")
    assert artifacts.excerpt("Transcription (as written): Married on the first day of June.") == "Married on the first day of June."
    assert artifacts.excerpt("word " * 80).endswith("…") and len(artifacts.excerpt("word " * 80)) <= 151
    png = os.path.join(work, "a.png")
    _png(png, 30, 20)
    assert artifacts.image_size(png) == (30, 20) and artifacts.image_size(os.path.join(work, "none.png")) is None
    assert sitedata.country_in("1940 United States Federal Census") == "United States"
    assert sitedata.country_in("", "Year: 1940; Census Place: Two Rivers, Manitowoc, Wisconsin; Roll: x") == "United States"
    assert sitedata.country_in("Quebec, Canada, Vital and Church Records") == "Canada"
    assert sitedata.country_in("The Lillby Herald") == "", "no guessing from a newspaper's name"


def _reading_bundle():
    def person(pid, first, sur, status="full", minor=False):
        p = {"id": pid, "status": status, "name": {"display": f"{first} {sur}", "first": first, "surname": sur}, "alt_names": []}
        if minor:
            p["minor"] = True
        return p
    return {
        "people": {"I0001": person("I0001", "Anton", "Lindqvist"), "I0002": person("I0002", "Erik", "Lindqvist", "living"),
                   "I0003": person("I0003", "Living", "child", "living", minor=True),
                   "I0004": person("I0004", "Anton", "Lindqvist", "living"),             # a living namesake of the dead Anton
                   "I0005": person("I0005", "Maja", "Holm", "living"),
                   "I0006": person("I0006", "Anna Maja", "Holm")},                        # dead; her name contains the living Maja's
        "events": {"E0001": {"id": "E0001", "type": "Birth"}}, "citations": {"C0001": {"id": "C0001"}},
        "places": {"P0001": {"id": "P0001", "name": "Lillby"}}, "media": {"O0001": {"id": "O0001", "checksum": "abc"}},
    }


def _reading(**over):
    sc = {"schema": "artifact-1", "id": "O0001", "media_checksum": "abc", "languages": ["la"],
          "people": [{"id": "I0001", "role": "principal"}],
          "regions": [{"r": "r1", "box": [0.1, 0.2, 0.4, 0.06], "certainty": "certain"}],
          "lines": [{"r": "r1", "orig": "Antonius, filius legitimus", "en": "Anton, a son born in wedlock", "cs": "Antonín, manželský syn"}],
          "facts": [{"r": "r1", "type": "Birth", "date": "1900-04-02", "person": "I0001", "event": "E0001", "text": "born 2 April 1900"}],
          "by": [{"who": "karel", "date": "2026-12-27", "did": "transcribed"}], "checked_by": []}
    sc.update(over)
    return sc


def test_a_reading_is_checked_before_it_is_shown(work):
    B = _reading_bundle()
    pats, namesakes = artifacts.living_patterns(B["people"])
    assert any("I0004" in n for n in namesakes) and not any(pat.pid == "I0004" for pat in pats), "a namesake of the dead is not searched for"

    def check(aid="O0001", allow=(), **over):
        sc = _reading(**over)
        if aid != "O0001":
            sc["id"] = aid
        p = artifacts.living_patterns(B["people"], allow)[0]
        return artifacts.check_sidecar(aid, sc, B, p, ["karel"], None)

    def has(found, key, words):
        return any(words in line for line in found[key])

    good = check()
    assert good == {"privacy": [], "shape": [], "refs": [], "notes": []}, good
    # privacy: nobody but people shown in full, by id or by name
    assert has(check(people=[{"id": "I0002"}]), "privacy", "I0002 is not shown in full")
    assert has(check(people=[{"id": "I0003"}]), "privacy", "I0003 is not shown in full"), "a child under 18"
    assert has(check(facts=[{"text": "godfather", "person": "I0002"}]), "privacy", "facts[0]")
    named = check(lines=[{"orig": "Survived by his son Erik  Lindqvist of Lillby."}])
    assert has(named, "privacy", "names a living person: Erik Lindqvist (I0002)"), named
    assert not check(lines=[{"orig": "Survived by his son Erik."}])["privacy"], "a first name alone is not a living person's name"
    assert not check(lines=[{"orig": "Anton Lindqvist, farmer."}])["privacy"], "the dead Anton's name is not his living namesake's"
    assert not check(allow={"I0002"}, lines=[{"orig": "Survived by his son Erik Lindqvist."}])["privacy"], "unless Chris has agreed to it"
    assert has(check(summary={"en": "Maja Holm kept the letter"}), "privacy", "Maja Holm"), "every field with words is read"
    assert not check(summary={"en": "Anna Maja Holm, widow, kept the letter"})["privacy"], "the words inside a dead woman's fuller name are hers"
    assert has(check(summary={"en": "Anna Maja Holm left it to Maja Holm"}), "privacy", "Maja Holm"), "but not when they also stand alone"
    assert artifacts.names_living("Anna  Maja\nHolm and Erik Lindqvist", pats) == [("I0002", "Erik Lindqvist")]
    # shape
    assert has(check(media_checksum=None), "shape", "media_checksum")
    assert has(check(regions=[{"r": "r1", "box": [0.9, 0.2, 0.2, 0.06]}]), "shape", "inside the image")
    assert has(check(regions=[{"r": "r1", "box": [120, 300, 400, 60]}]), "shape", "not pixels")
    assert has(check(regions=[{"r": "r1", "box": [0.1, 0.2, 0.4]}]), "shape", "[x, y, width, height]")
    assert has(check(regions=[{"r": "r1", "box": [0.1, 0.2, 0.4, 0.06]}, {"r": "r1", "box": [0.1, 0.3, 0.4, 0.06]}]), "shape", "used twice")
    assert has(check(lines=[{"r": "r9", "orig": "x"}]), "shape", 'no region "r9"')
    assert has(check(lines=[{"r": "r1"}]), "shape", "has no text")
    assert has(check(lines=[{"r": "r1", "orig": "x", "certainty": "sure"}]), "shape", "certain, probable or unclear")
    assert has(check(by=[]), "shape", '"by" is required')
    assert has(check(kind="scroll"), "shape", '"kind" must be one of')
    assert has(check(date="2 April 1900"), "shape", "YYYY")
    assert has(check(colour="sepia"), "shape", '"colour" is not a field')
    assert has(check(file="files/a.jpg"), "shape", "only for a document of its own")
    assert has(check(schema="artifact-0"), "shape", "schema")
    # pointers the bundle does not have
    assert has(check(facts=[{"text": "x", "event": "E0009"}]), "refs", "E0009")
    assert has(check(place="P0009"), "refs", "P0009")
    assert has(check(people=[{"id": "I0099"}]), "refs", "I0099")
    assert has(check(citations=["C0009"]), "refs", "C0009")
    assert has(check("O0009"), "refs", "O0009 is not an image")
    # the image changed since: said, not wrong
    stale = check(media_checksum="older")
    assert not stale["shape"] and not stale["privacy"] and any(n.startswith("stale") for n in stale["notes"])
    # a document of its own: a file, with its rights said and a smaller copy beside it
    content = os.path.join(work, "content")
    _png(os.path.join(content, "artifacts", "files", "deed.png"), 40, 30)
    own = {"media_checksum": None, "title": "The 1931 deed", "file": "files/deed.png", "rights": "Held by the family; published with their leave.",
           "living_checked": True}

    def doc(**over):
        sc = _reading(**dict(own, **over))
        sc["id"] = "A-deed-1931"
        sc.pop("media_checksum")
        return artifacts.check_sidecar("A-deed-1931", sc, B, pats, ["karel"], content)

    assert has(doc(), "shape", "smaller copy beside it"), doc()
    _png(os.path.join(content, "artifacts", "files", "deed-800.png"), 20, 15)
    assert doc() == {"privacy": [], "shape": [], "refs": [], "notes": []}, doc()
    assert has(doc(rights=""), "shape", '"rights" is required')
    assert has(doc(living_checked=False), "shape", "living_checked")
    assert has(doc(file="../secret.png"), "shape", "under content/artifacts/files/")
    assert has(doc(file="files/missing.png"), "shape", "is not in content/artifacts/")
    assert has(doc(file=None, title=""), "shape", '"title" is required')
    assert has(doc(file=None), "shape", "regions need an image")
    # the command says the same, and its exit code is what a pull request's check goes by
    json.dump(dict(B, meta={}), open(os.path.join(work, "bundle.json"), "w", encoding="utf-8"))
    os.makedirs(os.path.join(content, "artifacts"), exist_ok=True)
    put = lambda name, sc: json.dump(sc, open(os.path.join(content, "artifacts", name), "w", encoding="utf-8"))      # noqa: E731
    put("O0001.json", _reading())
    cmd = [sys.executable, str(HERE / "artifacts.py"), "--bundle", os.path.join(work, "bundle.json"), "--content", content,
           "--config", os.path.join(work, "no-config.json")]
    r = subprocess.run(cmd, capture_output=True, text=True)
    assert r.returncode == 0 and "ok (1 readings" in r.stdout, r.stdout + r.stderr
    put("C0001.json", _reading(id="C0001", people=[{"id": "I0002"}]))
    put("not an id.json", {})
    r = subprocess.run(cmd, capture_output=True, text=True)
    assert r.returncode == 1 and "PRIVACY" in r.stdout and "not an artifact id" in r.stdout, r.stdout + r.stderr


def _build():
    try:
        import jinja2, markdown  # noqa: F401
    except ImportError:
        return None
    spec = importlib.util.spec_from_file_location("site_build", HERE / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _archive_bundle():
    """Anton and Ebba (dead, married 1925), their son Erik and his wife Maja (living), a child. A census page held as
    two images of one file, cited for Anton and for Ebba; the same entry cited again with no image; a parish entry
    held as a transcription only; a citation with neither; an image filed with Anton under a file's name."""
    def name(first, sur):
        return {"display": f"{first} {sur}", "first": first, "surname": sur, "sort": f"{sur}, {first}", "call": "", "nick": "",
                "prefix": "", "suffix": "", "title": "", "citations": []}

    def date(y, m=None, d=None):
        months = "January February March April May June July August September October November December".split()
        text = f"{d} {months[m - 1]} {y}" if d else str(y)
        return {"year": y, "month": m, "day": d, "modifier": None, "quality": None, "sort": y * 10000 + (m or 0) * 100 + (d or 0),
                "text": text, "iso": f"{y}-{m:02d}-{d:02d}" if d else str(y)}

    def person(pid, first, sur, status="full", events=(), families=(), parents=(), minor=False, gender="M"):
        p = {"id": pid, "name": name(first, sur), "status": status, "gender": gender, "alt_names": [], "attributes": [],
             "events": [{"ref": e, "role": "Primary"} for e in events], "families": list(families), "parents": list(parents),
             "citations": [], "media": [], "notes": [], "flags": [], "review": "unreviewed", "tags": [], "urls": [], "xref": {}, "change": 1}
        if minor:
            p["minor"] = True
        return p

    def event(eid, kind, d, who=(), fams=(), cites=(), place=None):
        return {"id": eid, "type": kind, "date": d, "place": place, "description": "", "citations": list(cites), "notes": [], "media": [],
                "participants": [{"person": p, "role": "Primary"} for p in who], "families": [{"family": f} for f in fams],
                "attributes": [], "flags": [], "review": "unreviewed", "tags": [], "change": 1}

    def cite(cid, src, page, by, media=(), notes=(), d=None, tier="record"):
        return {"id": cid, "source": src, "page": page, "date": d, "confidence": 3, "tier": tier, "flags": [], "review": "ai",
                "media": [{"ref": m} for m in media], "notes": list(notes), "cited_by": [{"type": t, "id": i} for t, i in by], "tags": [], "change": 1}

    def note(nid, text, kind="Transcript"):
        return {"id": nid, "type": kind, "text": text, "html": f"<p>{text}</p>", "preformatted": False, "flags": [], "review": "unreviewed",
                "tags": [], "change": 1}

    def medium(mid, desc, checksum, to):
        return {"id": mid, "access": "login", "desc": desc, "checksum": checksum, "mime": "image/jpeg", "date": None, "attributes": {},
                "attached_to": [{"type": t, "id": i} for t, i in to], "citations": [], "notes": [], "flags": [], "review": "unreviewed", "tags": [],
                "private_url": f"https://private.example/media/{mid}"}

    census = "Year: 1930; Census Place: Lillby; Roll: 12; Page: 4A"
    people = {
        "I0001": person("I0001", "Anton", "Lindqvist", events=["E0001", "E0002", "E0005"], families=["F0001"]),
        "I0002": person("I0002", "Ebba", "Berg", events=["E0003", "E0006"], families=["F0001"], gender="F"),
        "I0003": person("I0003", "Erik", "Lindqvist", "living", families=["F0002"], parents=["F0001"]),
        "I0004": person("I0004", "Maja", "Holm", "living", families=["F0002"], gender="F"),
        "I0005": person("I0005", "Living", "child", "living", parents=["F0002"], minor=True),
    }
    for pid, b, dth in (("I0001", "E0001", "E0002"), ("I0002", "E0003", None)):
        people[pid]["birth"] = {"event": b, "type": "Birth", "year": 1900 if pid == "I0001" else 1905, "date": date(1900, 4, 2) if pid == "I0001" else date(1905, 2, 2)}
        if dth:
            people[pid]["death"] = {"event": dth, "type": "Death", "year": 1970, "date": date(1970, 1, 9)}
    return {
        "people": people,
        "families": {
            "F0001": {"id": "F0001", "father": "I0001", "mother": "I0002", "status": "full", "children": [{"ref": "I0003"}],
                      "events": [{"ref": "E0004", "role": "Family"}], "citations": [], "media": [], "notes": [], "attributes": [],
                      "marriage": {"date": date(1925, 6, 6), "event": "E0004"}, "flags": [], "review": "unreviewed", "tags": [], "type": "Married", "change": 1},
            "F0002": {"id": "F0002", "father": "I0003", "mother": "I0004", "status": "living", "children": [{"ref": "I0005"}],
                      "events": [], "citations": [], "media": [], "notes": [], "attributes": [], "flags": [], "review": "unreviewed", "tags": [],
                      "type": "Married", "change": 1},
        },
        "events": {
            "E0001": event("E0001", "Birth", date(1900, 4, 2), ["I0001"], cites=["C0004"], place="P0001"),
            "E0002": event("E0002", "Death", date(1970, 1, 9), ["I0001"]),
            "E0003": event("E0003", "Birth", date(1905, 2, 2), ["I0002"]),
            "E0004": event("E0004", "Marriage", date(1925, 6, 6), fams=["F0001"], place="P0001"),
            "E0005": event("E0005", "Census", date(1930), ["I0001"], cites=["C0001", "C0003"], place="P0001"),
            "E0006": event("E0006", "Census", date(1930), ["I0002"], cites=["C0002"], place="P0001"),
        },
        "places": {"P0001": {"id": "P0001", "name": "Lillby, Dalarna, Sweden", "display": "Lillby, Dalarna, Sweden", "lat": 60.1, "long": 15.2,
                             "alt_names": [], "citations": [], "enclosed_by": [], "hierarchy": [], "media": [], "notes": [], "flags": [], "tags": [],
                             "type": "Town", "urls": [], "review": "unreviewed"}},
        "citations": {
            "C0001": cite("C0001", "S0001", census, [("event", "E0005")], media=["O0001"], notes=["N0001"]),
            "C0002": cite("C0002", "S0001", census, [("event", "E0006")], media=["O0002"]),
            "C0003": cite("C0003", "S0001", "another wording of the same page", [("event", "E0005")], notes=["N0002"]),
            "C0004": cite("C0004", "S0002", "LB 4, fol. 12, d. 2 Apr 1900", [("event", "E0001")], notes=["N0003"], tier="index"),
            "C0005": cite("C0005", "S0002", "LB 4, fol. 12, d. 2 Apr 1900", [("person", "I0002")]),
            "C0006": cite("C0006", "S0002", "LB 9", [("person", "I0003")], notes=["N0004"]),       # an export never sends this: a living person's
        },
        "sources": {"S0001": {"id": "S0001", "title": "1930 Census of Dalarna", "citations": ["C0001", "C0002", "C0003"], "repositories": [], "notes": [],
                              "media": [], "attributes": [], "flags": [], "tags": [], "review": "unreviewed"},
                    "S0002": {"id": "S0002", "title": "Lillby parish registers", "citations": ["C0004", "C0005", "C0006"], "repositories": [], "notes": [],
                              "media": [], "attributes": [], "flags": [], "tags": [], "review": "unreviewed"}},
        "repositories": {},
        "notes": {"N0001": note("N0001", "Transcription (as written): Lindqvist Anton, head, 30, farmer."),
                  "N0002": note("N0002", "Transcription (as  written): Lindqvist Anton, head, 30,  farmer."),       # the same words, spaced otherwise
                  "N0003": note("N0003", "Antonius, filius legitimus, natus 2 Aprilis 1900"),
                  "N0004": note("N0004", "Ericus, natus 1975")},
        "media": {"O0001": medium("O0001", "Tree_media/M-0001.jpg", "same-file", [("citation", "C0001")]),
                  "O0002": medium("O0002", "Tree_media/M-0001 (1).jpg", "same-file", [("citation", "C0002")]),
                  "O0003": medium("O0003", "8721404393_491f75acf7_b", "portrait", [("person", "I0001")])},
        "meta": {"generated": "2026-12-01T08:00:00+00:00", "counts_people": {"full": 2, "living": 3}, "living_rule": {"max_age": 110}, "counts": {},
                 "today": "2026-12-01", "minor_text": []},
    }


def test_one_record_is_one_artifact(work):
    build = _build()
    if not build:
        print("    (skipped: jinja2/markdown not installed)")
        return
    cfg = {"lines": [], "researchers": ["karel"], "world_events": []}
    content = os.path.join(work, "content")
    os.makedirs(os.path.join(content, "artifacts"))

    def collect(bundle=None):
        site = build.Site(bundle or _archive_bundle(), cfg)
        said = []
        return artifacts.collect(site, content, os.path.join(work, "media"), {}, sitedata.country_of, said.append, sitedata.country_in), said

    res, said = collect()
    arts = {a["id"]: a for a in res["list"]}
    assert set(arts) == {"O0001", "O0003", "C0004", "C0006"}, sorted(arts)
    page = arts["O0001"]
    assert page["media_ids"] == ["O0001", "O0002"] and res["alias"] == {"O0002": "O0001"}, "two images of one file are one record"
    assert page["citations"] == ["C0001", "C0002", "C0003"], "and the same words read again, with no image, are that record too"
    assert [p["id"] for p in page["people"]] == ["I0001", "I0002"] and len(page["notes"]) == 1
    assert (page["title"], page["kind"], page["year"], page["year_exact"]) == ("1930 Census of Dalarna", "census", 1930, False)
    assert page["place"]["id"] == "P0001" and page["town"] == "Lillby" and page["excerpt"] == "Lindqvist Anton, head, 30, farmer."
    assert page["flags"] == "x" and page["image"] is None and page["private_url"].endswith("/media/O0001")
    assert arts["C0004"]["of"] == "text" and arts["C0004"]["citations"] == ["C0004"], "a page reference alone joins nothing (C0005 has no words)"
    assert arts["C0004"]["year"] == 1900 and arts["C0004"]["languages"] == ["la"] and arts["C0004"]["kind"] == "parish-register"
    undated = _archive_bundle()
    undated["citations"]["C0004"]["page"] = "roll M1509, fol. 12 (same record as citation C1707)"
    a4 = {a["id"]: a for a in collect(undated)[0]["list"]}["C0004"]
    assert (a4["year"], a4["year_exact"]) == (1900, False), "no year on the card: the year of the one fact it is cited for, never a roll number"
    for title, want, why in (("Lillby Death Records, 1907-2017", None, "a birth of 1900 does not date a death record of 1907 to 2017"),
                             ("Lillby Draft Registration Cards, 1917-1918", 1917, "a draft card is of the draft's years, not of the year its man was born"),
                             ("Lillby parish registers, 1880-1949", 1900, "inside the years the title allows, the fact's year stands")):
        undated["sources"]["S0002"]["title"] = title
        a4 = {a["id"]: a for a in collect(undated)[0]["list"]}["C0004"]
        assert a4["year"] == want, f"{why}: {a4['year']}"
    assert arts["O0003"]["title"] == "Image kept with Anton Lindqvist" and arts["O0003"]["year"] is None, "a file's name is not a title"
    assert arts["C0006"]["people"] == [], "a living person is never listed, even if a citation of theirs got into the bundle"
    assert res["of_person"] == {"I0001": ["C0004", "O0001", "O0003"], "I0002": ["O0001"]}, res["of_person"]
    assert res["of_citation"]["C0003"] == "O0001" and res["of_media"]["O0002"] == "O0001"
    assert [a["id"] for a in res["list"]] == ["C0004", "O0001", "O0003", "C0006"], "by year, the undated last, by title"
    assert page["prev"]["id"] == "C0004" and page["next"]["id"] == "O0003" and page["n"] == 2
    rows = artifacts.index_rows(res["list"], [])
    assert rows["rows"][1][:3] == ["O0001", "1930 Census of Dalarna", 1930] and rows["rows"][1][8] == "I0001 I0002"
    assert "I0003" not in json.dumps(rows) and "I0005" not in json.dumps(rows)

    # readings: the one for the second image of the file goes to the record; a second reading of the record is left out;
    # one that names the living is left out whole; a pointer that is gone is dropped and the reading kept
    put = lambda name, sc: json.dump(sc, open(os.path.join(content, "artifacts", name + ".json"), "w", encoding="utf-8"))      # noqa: E731
    put("O0002", _reading(id="O0002", media_checksum="same-file", date="1930-04-01", kind="census", title="The Lindqvists in the 1930 census",
                          facts=[{"r": "r1", "type": "Census", "person": "I0001", "event": "E0099", "text": "head of household, farmer"}]))
    put("O0001", _reading(media_checksum="same-file"))
    put("C0004", _reading(id="C0004", media_checksum=None, regions=[], people=[{"id": "I0001"}, {"id": "I0003"}],
                          lines=[{"orig": "Antonius"}], facts=[]))
    put("C0099", _reading(id="C0099", media_checksum=None, regions=[], lines=[{"orig": "x"}], facts=[]))
    res, said = collect()
    arts = {a["id"]: a for a in res["list"]}
    page = arts["O0001"]
    assert page["sidecar"]["id"] == "O0001" and not page["stale"], "the reading filed under the record's own id is read first"
    assert any("artifact O0002: reading left out" in w and "already has a reading" in w for w in said), said
    assert arts["C0004"]["sidecar"] is None and any("artifact C0004: reading left out" in w and "I0003 is not shown in full" in w for w in said)
    assert any("artifact C0099: reading left out" in w for w in said)
    os.remove(os.path.join(content, "artifacts", "O0001.json"))
    res, said = collect()
    page = {a["id"]: a for a in res["list"]}["O0001"]
    assert page["sidecar"]["id"] == "O0002" and page["title"] == "The Lindqvists in the 1930 census" and page["year_exact"]
    assert page["date"]["text"] == "1 April 1930" and "event" not in page["sidecar"]["facts"][0], "the pointer is dropped, the fact kept"
    assert any("E0099" in w and "the reading kept" in w for w in said), said
    assert page["flags"] == "xt" and page["sidecar"]["translated"] == ["cs", "en"], "boxes are not counted where no image is shown"
    view = build.reading_view(build.Site(_archive_bundle(), cfg), page)
    assert view["regions"] == [] and not view["boxes"] and view["lines"][0]["anchor"] == "l-r1" and view["facts"][0]["person"]["id"] == "I0001"
    # the image changes in the research database: the words stay, marked; the outlines would not be drawn
    stale = _archive_bundle()
    stale["media"]["O0001"]["checksum"] = stale["media"]["O0002"]["checksum"] = "a-new-scan"
    res, said = collect(stale)
    assert {a["id"]: a for a in res["list"]}["O0001"]["stale"] is True
    # the export found a child's name in a reading: it is left out, whatever else it says
    marked = _archive_bundle()
    marked["meta"]["minor_text"] = [{"file": "content/artifacts/O0002.json", "id": None}]
    res, said = collect(marked)
    assert {a["id"]: a for a in res["list"]}["O0001"]["sidecar"] is None and any("names a child under 18" in w for w in said)


def test_the_timeline_holds_each_event_once(work):
    build = _build()
    if not build:
        print("    (skipped: jinja2/markdown not installed)")
        return
    import timeline
    cfg = {"lines": [], "researchers": ["karel"],
           "world_events": [{"year": 1620, "label": "Far too early"}, {"year": 1914, "label": "The war"}, {"year": 2040, "label": "Not yet"}]}
    stories = {"sections": [
        {"id": "military", "heading": "Military", "entries": [{"lead": "1917–18", "title": "Anton, Private", "detail": "Served. Source: the roll.", "status": "Proven"},
                                                              {"lead": "WWII", "title": "No year in this one", "detail": "x"}]},
        {"id": "ships", "heading": "Ships", "columns": ["Who", "Ship", "Arrived", "Source"],
         "rows": [["Anton Lindqvist, age 20", "Kungsholm, from Gothenburg", "New York, 20 Aug 1920", "the list"], ["Someone", "A ship", "no date", ""]]}]}
    content = os.path.join(work, "content")
    os.makedirs(os.path.join(content, "timeline"))
    json.dump({"items": [
        {"id": "T1", "year": 1931, "title": "The deed to the farm", "text": "Anton bought the lake field.", "people": ["I0001", "I0003"], "href": "/artifact/O0001/"},
        {"id": "T2", "year": 1999, "title": "A wedding", "text": "Erik Lindqvist married."},                 # a living person, in full
        {"id": "T3", "title": "No year"},
        {"id": "T4", "year": 1950, "title": "Marked by the export"},
        {"id": "T5", "year": 1955, "title": "Elsewhere", "href": "https://example.com/x"}]},
        open(os.path.join(content, "timeline", "cards.json"), "w", encoding="utf-8"))
    bundle = _archive_bundle()
    bundle["meta"]["minor_text"] = [{"file": "content/timeline/cards.json", "id": "T4"}]
    # a second marriage of Anton's, to someone living, as no export would send it: left out, because a family's
    # date is said only when both partners are shown in full, whatever the family's own status says
    bundle["events"]["E0007"] = dict(bundle["events"]["E0004"], id="E0007", date=dict(bundle["events"]["E0004"]["date"], year=1960, iso="1960"),
                                     families=[{"family": "F0003"}])
    bundle["families"]["F0003"] = dict(bundle["families"]["F0001"], id="F0003", mother="I0004", children=[], marriage=None,
                                       events=[{"ref": "E0007", "role": "Family"}])
    bundle["people"]["I0001"]["families"].append("F0003")
    bundle["people"]["I0001"]["events"].append({"ref": "E0003", "role": "Witness"})          # Anton stood witness at Ebba's baptism
    site = build.Site(bundle, cfg)
    said = []
    tl = timeline.collect(site, [], stories, content, {}, build.EVENT_LABEL, {}, said.append)
    events = [r for d in tl["decades"] for r in d["rows"] if r["t"] == "event"]
    assert [(r["year"], r["label"], [p["id"] for p in r["people"]]) for r in events] == [
        (1900, "Born", ["I0001"]), (1905, "Born", ["I0002"]), (1925, "Married", ["I0001", "I0002"]), (1930, "Census", ["I0001"]),
        (1930, "Census", ["I0002"]), (1970, "Died", ["I0001"])], [(r["year"], r["label"], [p["id"] for p in r["people"]]) for r in events]
    assert tl["events"] == 6 and tl["people"] == 2 and (tl["first"], tl["last"]) == (1900, 1970)
    assert {r["event"]["id"] for r in events}.isdisjoint({"E0007"}), "the living have no dates here, whatever a family's status says"
    assert [d["decade"] for d in tl["decades"] if d["events"]] == [1900, 1920, 1930, 1970], "and no decade is opened for them"
    cards = [r for d in tl["decades"] for r in d["rows"] if r["t"] == "card"]
    assert [(c["year"], c["title"]) for c in cards] == [(1917, "Anton, Private"), (1920, "Anton Lindqvist, age 20: the crossing to New York"),
                                                         (1931, "The deed to the farm"), (1955, "Elsewhere")], [(c["year"], c["title"]) for c in cards]
    assert cards[0]["text"] == "Served." and cards[0]["href"] == "/stories/military/", "a story entry's source line is on its own page"
    assert [p["id"] for p in cards[2]["people"]] == ["I0001"] and cards[2]["href"] == "/artifact/O0001/" and cards[3]["href"] == ""
    for card, why in (("T2", "names a living person"), ("T3", "needs a year"), ("T4", "names a child under 18")):
        assert any(f"timeline card {card}: dropped" in w and why in w for w in said), (card, said)
    eras = [r["label"] for d in tl["decades"] for r in d["rows"] if r["t"] == "era"]
    assert eras == ["The war"], "the world's events only where the family's own years are"
    assert [d["decade"] for d in tl["decades"]] == [1900, 1910, 1920, 1930, 1950, 1970]
    assert dict((g[0], g[2]) for g in tl["groups"]) == {"b": 2, "m": 1, "d": 1, "r": 2}
    assert timeline.group_of("Immigration") == "x" and timeline.group_of("Nobility Title") == "z" and timeline.first_year("c. 1770s") == 1770


def test_the_archive_and_the_timeline_keep_the_privacy_rules(work):
    try:
        import jinja2, markdown  # noqa: F401
    except ImportError:
        print("    (skipped: jinja2/markdown not installed)")
        return
    try:
        x = _export_helpers()
        t, h = x.lindqvist()
        rc, B, _text, report, err, out = x.run_export(t, work)
    except (AttributeError, TypeError, ValueError) as e:
        print(f"    (skipped: the export test's helpers have changed: {e})")
        return
    assert rc == 0, report[-2000:] + err
    anton, ebba, erik = (t.gid(h[k]) for k in ("anton", "ebba", "erik"))
    children = {t.gid(h[k]) for k in ("tove", "nils", "young_anton")}
    living = {t.gid(h[k]) for k in ("erik", "maja", "ingrid", "sara", "saga")}
    # the export's tree has no citations: give Anton's birth a register entry held as an image, and Ebba's a transcription
    donor = _archive_bundle()
    birth_a = next(e for e in B["events"].values() if e["type"] == "Birth" and e["participants"][0]["person"] == anton)
    birth_e = next(e for e in B["events"].values() if e["type"] == "Birth" and e["participants"][0]["person"] == ebba)
    B["sources"]["S9001"] = dict(donor["sources"]["S0002"], id="S9001", citations=["C9001", "C9002"])
    B["citations"]["C9001"] = dict(donor["citations"]["C0004"], id="C9001", source="S9001", page="LB 4, fol. 12, 2 Apr 1900", notes=["N9001"],
                                   media=[{"ref": "O9001"}], cited_by=[{"type": "event", "id": birth_a["id"]}])
    B["citations"]["C9002"] = dict(donor["citations"]["C0004"], id="C9002", source="S9001", page="LB 5, fol. 3, 2 Feb 1905", notes=["N9002"],
                                   media=[], cited_by=[{"type": "event", "id": birth_e["id"]}])
    B["notes"]["N9001"] = dict(donor["notes"]["N0003"], id="N9001")
    B["notes"]["N9002"] = dict(donor["notes"]["N0003"], id="N9002", text="Ebba, filia legitima, nata 2 Februarii 1905", html="<p>Ebba, filia legitima</p>")
    B["media"]["O9001"] = dict(donor["media"]["O0001"], id="O9001", desc="Lillby parish registers, LB 4 baptisms 1900, fol. 12 — a file name",
                               checksum="lb4-12", attached_to=[{"type": "citation", "id": "C9001"}], access="public",
                               file="media/O9001.png", thumb="media/O9001.png")
    B["media"]["O9001"].pop("private_url")
    birth_a["citations"], birth_e["citations"] = ["C9001"], ["C9002"]
    bundle_path = os.path.join(out, "data", "bundle.json")
    json.dump(B, open(bundle_path, "w", encoding="utf-8"))
    _png(os.path.join(out, "media", "O9001.png"), 60, 40)
    content = os.path.join(out, "content")
    arts_dir = os.path.join(content, "artifacts")
    os.makedirs(arts_dir, exist_ok=True)
    put = lambda sc: json.dump(sc, open(os.path.join(arts_dir, sc["id"] + ".json"), "w", encoding="utf-8"), ensure_ascii=False)      # noqa: E731
    put(_reading(id="O9001", media_checksum="lb4-12", people=[{"id": anton, "role": "the child"}], kind="parish-register", date="1900-04-02",
                 regions=[{"r": "r1", "box": [0.1, 0.2, 0.5, 0.25], "certainty": "probable"}, {"r": "r2", "box": [0.1, 0.5, 0.5, 0.25]},
                          {"r": "unused", "box": [0.7, 0.7, 0.2, 0.2]}],
                 lines=[{"r": "r1", "orig": "<i>Antonius</i>, filius legitimus <b>", "en": "Anton, a son born in wedlock", "cs": "Antonín, manželský syn", "certainty": "probable"},
                        {"r": "r1", "orig": "natus 2 Aprilis", "en": "born 2 April"}],
                 facts=[{"r": "r2", "type": "Birth", "person": anton, "event": birth_a["id"], "text": "born 2 April 1900", "cs": "narozen 2. dubna 1900"}],
                 glosses=[{"term": "legitimus", "en": "born in wedlock", "cs": "manželský"}],
                 summary={"en": "Anton's baptism.", "cs": "Antonínův křest."}))
    put(_reading(id="C9002", media_checksum=None, regions=[], people=[{"id": ebba}, {"id": erik}],
                 lines=[{"orig": "Ebba, filia legitima"}], facts=[]))                                        # links a living person: left out whole
    _png(os.path.join(arts_dir, "files", "deed.png"), 80, 50)
    _png(os.path.join(arts_dir, "files", "deed-800.png"), 40, 25)
    deed = _reading(id="A-deed-1931", title="The deed to the lake field", kind="family-papers", date="1931", file="files/deed.png",
                    rights="Held by the family; published with their leave.", living_checked=True, people=[{"id": anton}],
                    regions=[{"r": "r1", "box": [0.1, 0.1, 0.8, 0.3]}], lines=[{"r": "r1", "orig": "Sold to A. Lindqvist <u>here</u>"}], facts=[])
    deed.pop("media_checksum")                       # a document of its own is no image in the research database
    put(deed)
    put({"schema": "artifact-1", "id": "A-letter", "title": "A letter home", "lines": [{"orig": "Greetings to Maja Holm and the children."}],
         "by": [{"who": "karel", "date": "2026-12-27"}]})                                                   # names a living person in its words
    os.makedirs(os.path.join(content, "timeline"), exist_ok=True)
    json.dump({"items": [{"id": "T1", "year": 1931, "title": "The deed to the lake field", "text": "Anton bought it.", "people": [anton, erik]},
                         {"id": "T2", "year": 1999, "title": "A wedding", "text": "Maja Holm married."}]},
              open(os.path.join(content, "timeline", "cards.json"), "w", encoding="utf-8"))
    cfg = json.load(open(ROOT / "site" / "config.json", encoding="utf-8"))
    cfg.update({"lines": [], "root_person": erik})
    cfg_path = os.path.join(work, "config.json")
    json.dump(cfg, open(cfg_path, "w", encoding="utf-8"))
    site = os.path.join(work, "_site")
    r = subprocess.run([sys.executable, str(ROOT / "site" / "build.py"), "--bundle", bundle_path, "--media", os.path.join(out, "media"),
                        "--config", cfg_path, "--content", content, "--out", site], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    for sid, why in (("C9002", "is not shown in full"), ("A-letter", "names a living person: Maja Holm")):
        assert f"artifact {sid}: reading left out" in r.stdout and why in r.stdout, r.stdout
    assert "timeline card T2: dropped" in r.stdout

    def page(rel):
        return open(os.path.join(site, rel), encoding="utf-8").read()

    def words(html):
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()

    for rel in ("artifacts/index.html", "artifact/O9001/index.html", "artifact/C9002/index.html", "artifact/A-deed-1931/index.html",
                "timeline/index.html", "data/artifacts.json", "artifacts/files/deed.png"):
        assert os.path.exists(os.path.join(site, rel)), f"{rel} was not built"
    assert not os.path.exists(os.path.join(site, "artifact", "A-letter")), "a reading that names the living has no page"
    index = json.loads(page("data/artifacts.json"))
    ids = [row[0] for row in index["rows"]]
    assert set(ids) == {"O9001", "C9002", "A-deed-1931", t.gid(h["farm"])}, ids
    named = {pid for row in index["rows"] for pid in row[8].split()}
    assert named == {anton, ebba}, "only people shown in full are listed with a record"
    docs = json.loads(page("data/search.json"))["docs"]
    assert {d[0] for d in docs} == set(ids) and all("Erik" not in d[4] and "Maja" not in d[4] for d in docs)
    new_pages = [page("artifacts/index.html"), page("timeline/index.html"), page("data/artifacts.json")] + \
        [page(f"artifact/{i}/index.html") for i in ids]
    for html in new_pages:
        text = fold(words(html))
        assert "tove" not in text and "nils" not in text, "no child is named in the archive or on the timeline"
        for pid in living | children:
            assert f"/person/{pid}/" not in html, "no living person and no child is linked from the archive or the timeline"
        assert "maja" not in text and "holm" not in text, "nor named"

    # the record with its image and its reading: the outlines, the lines, the translation, who read it
    rec = page("artifact/O9001/index.html")
    boxes = re.findall(r'<a class="ar-box cert-(\w+)" id="b-([\w-]+)" href="#([\w-]+)" data-r="[\w-]+" style="left:([\d.]+)%;top:([\d.]+)%;width:([\d.]+)%;height:([\d.]+)%">', rec)
    assert boxes == [("probable", "r1", "l-r1", "10.00", "20.00", "50.00", "25.00"), ("certain", "r2", "f-r2", "10.00", "50.00", "50.00", "25.00")], boxes
    assert rec.count('id="l-r1"') == 1 and 'id="f-r2"' in rec, "an outline leads to one line, or to its fact; one with nothing to say is not drawn"
    assert '<img src="/media/O9001.png"' in rec and 'width="60" height="40"' in rec and "aspect-ratio: 60 / 40" in rec
    first_line = rec.split('class="lo"')[1].split("</p>")[0]
    assert "&lt;i&gt;Antonius&lt;/i&gt;, filius <abbr" in first_line and "&lt;b&gt;" in first_line, "a reading's words are escaped"
    assert "<i>" not in first_line and "<b>" not in first_line, "before an explained word and after it"
    assert 'title="born in wedlock · manželský"' in rec
    assert 'id="tr-en" checked' in rec and 'id="tr-cs"' in rec and 'for="tr-orig"' in rec
    assert '<p class="lt t-en">Anton, a son born in wedlock</p>' in rec and '<p class="lt t-cs" lang="cs">Antonín, manželský syn</p>' in rec
    assert '<p class="lt t-any">born 2 April</p>' in rec, "a line translated into one language keeps it whichever is chosen"
    assert "Read by Karel, 2026-12-27" in words(rec) and "No second reader has checked" in words(rec)
    assert f'href="/person/{anton}/"' in rec and "the child" in rec and "2 April 1900" in words(rec)
    assert "probable reading" in words(rec) and 'data-cs="Co záznam říká"' in rec
    card = page("artifacts/index.html").split('href="/artifact/O9001/"')[1].split("</li>")[0]
    assert '<img class="ac-img" src="/media/O9001.png"' in card and "translated" in card and ">image<" in card
    # the reading that was left out: the record keeps its page, with the transcription its citation carries
    plain = page("artifact/C9002/index.html")
    assert "Ebba, filia legitima" in plain and "Nobody has read this record line by line yet" in words(plain) and "ar-box" not in plain
    assert "We hold this record as a transcription" in words(plain) and f"/person/{erik}/" not in plain
    # a document of its own, and an image filed with a person and held behind the login
    deed_page = page("artifact/A-deed-1931/index.html")
    assert '<img src="/artifacts/files/deed.png"' in deed_page and 'width="80" height="50"' in deed_page
    assert "Held by the family" in deed_page and 'class="ar-box' in deed_page
    assert "Sold to A. Lindqvist &lt;u&gt;here&lt;/u&gt;" in deed_page and "<u>" not in deed_page, "escaped with no explained words too"
    assert "The image is on the family side of the site" in words(page(f"artifact/{t.gid(h['farm'])}/index.html"))
    # the person's and the citation's pages lead to the record
    assert 'href="/artifact/O9001/"' in page(f"person/{anton}/index.html") and 'id="records"' in page(f"person/{anton}/index.html")
    assert 'href="/artifact/O9001/"' in page("citation/C9001/index.html")
    assert 'id="records"' not in page(f"person/{erik}/index.html"), "a living person's page lists no records"
    # the timeline: the events of people shown in full, the card without its living relative, nothing of the living
    tl = page("timeline/index.html")
    assert tl.count('<li class="tl-ev') == len([e for e in B["events"].values() if (e.get("date") or {}).get("year")]), "every dated event, once"
    assert "The deed to the lake field" in tl and f'href="/person/{anton}/"' in tl and "A wedding" not in tl
    assert "/timeline/" in page("sitemap.xml") and "/artifact/O9001/" in page("sitemap.xml") and "/artifact/A-letter/" not in page("sitemap.xml")
    home = page("index.html")
    assert 'href="/timeline/"' in home and 'href="/artifacts/"' in home
    # the image changes in the research database: the words stay, with a notice, and the outlines are not drawn
    B["media"]["O9001"]["checksum"] = "a-new-scan"
    json.dump(B, open(bundle_path, "w", encoding="utf-8"))
    site2 = os.path.join(work, "_site2")
    r = subprocess.run([sys.executable, str(ROOT / "site" / "build.py"), "--bundle", bundle_path, "--media", os.path.join(out, "media"),
                        "--config", cfg_path, "--content", content, "--out", site2], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    rec2 = open(os.path.join(site2, "artifact", "O9001", "index.html"), encoding="utf-8").read()
    assert "The image changed after this reading was made" in words(rec2) and 'class="ar-box' not in rec2 and "Antonius" in rec2


# ---------------------------------------------------------------- reading and tapping (site update 25e)
NAV = ["Family tree", "People", "Stories", "Map", "Timeline", "Documents", "Family lines", "Sources", "Research", "About"]


def test_the_pages_are_easy_to_read_and_to_tap(work):
    try:
        import jinja2, markdown  # noqa: F401
    except ImportError:
        print("    (skipped: jinja2/markdown not installed)")
        return
    try:
        x = _export_helpers()
        t, h = x.lindqvist()
        rc, B, _text, report, err, out = x.run_export(t, work)
    except (AttributeError, TypeError, ValueError) as e:
        print(f"    (skipped: the export test's helpers have changed: {e})")
        return
    assert rc == 0, report[-2000:] + err
    cfg = json.load(open(ROOT / "site" / "config.json", encoding="utf-8"))
    cfg.update({"lines": [], "root_person": t.gid(h["erik"])})
    cfg_path = os.path.join(work, "config.json")
    json.dump(cfg, open(cfg_path, "w", encoding="utf-8"))
    site = os.path.join(work, "_site")
    r = subprocess.run([sys.executable, str(ROOT / "site" / "build.py"), "--bundle", os.path.join(out, "data", "bundle.json"),
                        "--media", os.path.join(out, "media"), "--config", cfg_path, "--content", os.path.join(out, "content"),
                        "--out", site], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr

    def page(rel):
        return open(os.path.join(site, rel), encoding="utf-8").read()

    def words(html):
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()

    anton, ebba, erik = (t.gid(h[k]) for k in ("anton", "ebba", "erik"))

    # one list of sections, written twice: the row of names on a wide screen, the Menu on a narrow one
    marks = {"tree/index.html": "Family tree", "people/index.html": "People", "stories/index.html": "Stories", "map/index.html": "Map",
             "timeline/index.html": "Timeline", "artifacts/index.html": "Documents", "lines/index.html": "Family lines",
             "records/index.html": "Sources", "sources/index.html": "Sources", "places/index.html": "Sources",
             "research/index.html": "Research", "about/index.html": "About", "index.html": None, "search/index.html": None,
             f"person/{anton}/index.html": "People"}
    seen = 0
    for rel, here in marks.items():
        if rel == "map/index.html" and not os.path.exists(os.path.join(site, rel)):
            continue                                              # the invented tree has no place with a position: no map is drawn
        html = page(rel)
        seen += 1
        head = html[html.index('<header class="top">'):html.index("</header>")]
        row = head[head.index('<nav class="nav"'):].split("</nav>")[0]
        assert html.count('<details class="menu" id="menu">') == 1 and "<details class=\"menu\" id=\"menu\" open" not in html, f"{rel}: one Menu, closed"
        menu = head[head.index('<nav class="menu-list"'):].split("</nav>")[0]
        assert re.findall(r"<a [^>]*>([^<]+)</a>", row) == NAV, f"{rel}: the row of names: {re.findall(r'<a [^>]*>([^<]+)</a>', row)}"
        assert re.findall(r"<a [^>]*><b>([^<]+)</b>", menu) == NAV, f"{rel}: the Menu, in the same words and order"
        assert re.findall(r'<a href="([^"]+)"', row) == re.findall(r'<a href="([^"]+)"', menu), f"{rel}: and to the same pages"
        assert all(re.search(r"<b>[^<]+</b><span>[^<]{12,}</span>", a) for a in menu.split("<a ")[1:]), f"{rel}: each Menu name says what is there"
        now_row = re.findall(r'aria-current="page">([^<]+)<', row)
        now_menu = re.findall(r'aria-current="page"><b>([^<]+)</b>', menu)
        assert now_row == now_menu == ([here] if here else []), f"{rel}: the page you are on is marked in both: {now_row} {now_menu}"
        assert "<summary><span class=\"m-open\">Menu</span><span class=\"m-close\">Close</span></summary>" in head, f"{rel}: the button says Menu"
        # text size and light or dark: three choices each, in the header and again in the Menu, shown only where scripts run
        assert head.count('data-text-set=""') == 2 and head.count('data-text-set="l"') == 2 and head.count('data-text-set="xl"') == 2, rel
        assert head.count('data-theme-set="system"') == 2 and head.count('data-theme-set="dark"') == 2, rel
        for group in re.findall(r'<div class="(?:tsize|theme)"[^>]*>', head) + re.findall(r'<button[^>]*class="tsize-one"[^>]*>', head):
            assert "data-needs-js" in group and " hidden" not in group, f"{rel}: {group}"
        assert 'aria-label="Larger text"' in head and 'aria-label="Standard text"' in head and 'aria-label="Largest text"' in head, rel
        # before the page is drawn: "js" on <html>, then the saved theme and text size
        script = re.search(r"<script>(\(function\(d\)\{.*?\}\)\(document\.documentElement\))</script>", html.split("</head>")[0], re.S)
        assert script and "d.className+=' js'" in script.group(1) and "fk-text" in script.group(1) and "data-text" in script.group(1), rel
        assert script.group(1).index("' js'") < script.group(1).index("try{"), f"{rel}: the class is set even where storage is refused"
    assert seen >= len(marks) - 1
    css = {n: open(ROOT / "site" / "static" / n, encoding="utf-8").read() for n in ("site.css", "pages.css", "archive.css", "tree.css")}
    assert "html:not(.js) [data-needs-js] { display: none !important; }" in css["site.css"]
    assert re.search(r"html \{ font-size: 106\.25%;", css["site.css"]) and 'html[data-text="l"] { font-size: 118.75%; }' in css["site.css"] \
        and 'html[data-text="xl"] { font-size: 131.25%; }' in css["site.css"], "17px, 19px and 21px: every size on the site is in rem"

    # no type under 13px: 0.78rem at the standard size, and nothing set in pixels below it
    for name, text in css.items():
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        sizes = []
        for decl in re.findall(r"font(?:-size)?\s*:\s*([^;}]+)", text):
            head_ = decl.split("/")[0]                              # "500 0.8rem/1.3 var(--mono)": the size is before the slash
            for num, unit in re.findall(r"(?<![\w.#-])(\d*\.?\d+)(rem|px)\b", head_ if "font-size" not in decl else decl):
                sizes.append((float(num), unit, decl.strip()[:60]))
        small = [s_ for s_ in sizes if (s_[1] == "rem" and s_[0] < 0.78) or (s_[1] == "px" and s_[0] < 13)]
        assert sizes and not small, f"{name}: type under 13px: {small[:4]}"

    # a person's page: the name, then the story and the family, then the evidence; the side list comes after them
    ebba_page = page(f"person/{ebba}/index.html")
    art = ebba_page[ebba_page.index('<article class="person'):]
    order = [art.index(k) for k in ("<h1", '<div class="pfirst">', '<p class="brief">', 'id="family"', '<aside class="pside"', 'id="life"')]
    assert order == sorted(order), f"name, story, family, side list, life with the evidence: {order}"
    first = art[art.index('<div class="pfirst">'):art.index('<aside class="pside"')]
    assert "Ebba (Berg) Lindqvist was born on 2 February 1905" in words(first) and "Anton" in words(first), "the story and the family are in the first block"
    erik_page = page(f"person/{erik}/index.html")
    assert '<div class="pfirst">' in erik_page and 'class="brief"' not in erik_page, "a living relative: the family links lead, and there is no life story"

    # the home page: the search box, then the ways in (the family tree first), then the counter
    home = page("index.html")
    at = [home.index(k) for k in ('<form class="find', '<section class="doors"', '<section class="strip"')]
    assert at == sorted(at), f"search, the ways in, the counter: {at}"
    assert "Find yourself" in words(home[at[1]:at[2]]) and 'href="/tree/"' in home[at[1]:at[2]]
    assert "Start here" not in words(home[at[1]:at[2]]), "“Start here” is the name of the video overview's button, and of nothing else on the page"

    # the tree and the map: one button for the lesser controls on a narrow screen; the steps are written by tree.js
    for rel in ("tree/index.html", "map/index.html"):
        html = page(rel) if os.path.exists(os.path.join(site, rel)) else open(ROOT / "site" / "templates" / (rel.split("/")[0] + ".html"), encoding="utf-8").read()
        assert re.search(r'<button type="button" class="tx-optbtn" data-tx-opts aria-expanded="false" aria-controls="\w+-chips">Options</button>', html), rel
    tree_js = open(ROOT / "site" / "static" / "tree.js", encoding="utf-8").read()
    for want in ("data-step", "data-kids", "'Father'", "'Mother'", "Children", "Start from here", "P[pid].st !== 'm'"):
        assert want in tree_js, f"tree.js: {want}"
    tree_data = fold(page("data/tree.json"))
    assert "tove" not in tree_data and "nils" not in tree_data, "the picture's data names no child, so no step button can"

    # long lists: with no script the whole of each is on the page; "Show more" is added by archive.js and hides nothing for good
    for rel in ("artifacts/index.html", "timeline/index.html"):
        assert "paged" not in page(rel) and "showmore" not in page(rel), f"{rel}: nothing is held back in the page itself"
    archive_js = open(ROOT / "site" / "static" / "archive.js", encoding="utf-8").read()
    assert "classList.toggle('paged'" in archive_js and ".paged { display: none !important; }" in css["pages.css"]
    assert "@media print { .menu, .tsize, .tsize-one, .totop, .showmore { display: none !important; } }" in css["pages.css"]


# ---------------------------------------------------------------- roots: where a person's ancestors were born
from fractions import Fraction as _F       # noqa: E402

ROOT_PLACES = {"moravia": "Štítná nad Vláří 37, Štítná nad Vláří, Moravia", "bohemia": "Mostiště, Rokycany, Bohemia",
               "usa": "Albany, New York, USA", "canada": "Granby, Quebec, Canada", "england": "Henlow, Bedfordshire, England",
               "germany": "Hamburg, Germany", "denmark": "Sæby, Denmark", "france": "Verdun, France", "sweden": "Lillby, Sweden",
               "norway": "Bergen, Norway", "leiden": "Leiden, Zuid-Holland, Netherlands", "nowhere": "Irchester"}


def _roots_tree():
    t = Tree()
    pl = {k: t.place(n) for k, n in ROOT_PLACES.items()}

    def born(name, where=None, year=1850, gender="M", **kw):
        return t.person(name, gender, events=[t.event("Birth", year, place=pl[where] if where else None)], **kw)
    return t, pl, born


def _lands(r):
    return {x["land"]: x["share"] for x in r["parts"]}


def test_roots_are_half_each_parents_and_say_what_is_not_traced(_work):
    t, pl, born = _roots_tree()
    vaclav, bozena = born("Vaclav Novak", "moravia", 1820), born("Bozena Kralova", "bohemia", 1822, "F")
    father = born("Frank Novak", "usa", 1850)
    t.family(vaclav, bozena, [father])
    amos = born("Amos Reed", "usa", 1825)                                  # born in the United States, no parents on record
    john = born("John Hale", "england", 1790)
    mary = t.person("Mary Unknown", "F")                                   # nothing on record at all
    ruth = t.person("Ruth Hale", "F", events=[t.event("Death", 1900, place=pl["usa"])])      # no birthplace
    t.family(john, mary, [ruth])
    mother = born("Ellen Reed", "usa", 1852, "F")
    t.family(amos, ruth, [mother])
    me = born("Sam Novak", "usa", 1880)
    home = t.family(father, mother, [me])
    R = roots.Roots(t.B)
    r = R.of(me)
    assert _lands(r) == {"Moravia": _F(1, 4), "Bohemia": _F(1, 4), "England": _F(1, 8)}, _lands(r)
    assert [x["land"] for x in r["parts"]] == ["Bohemia", "Moravia", "England"], "largest first, then by name"
    assert r["untraced"]["share"] == _F(3, 8) and r["traced"] + r["untraced"]["share"] == 1
    through = {x["land"]: [e["id"] for e in x["ends"]] for x in r["parts"]}
    assert through == {"Moravia": [vaclav], "Bohemia": [bozena], "England": [john]}, "each land names who it comes through"
    stops = [(e["id"], e["share"], e["why"]) for e in r["untraced"]["ends"]]
    assert stops == [(amos, _F(1, 4), roots.NA_BORN), (mary, _F(1, 8), roots.NO_PLACE)], stops
    assert [x["pct"] for x in r["parts"]] == ["25%", "25%", "12.5%"] and r["untraced"]["pct"] == "37.5%"
    assert r["generations"] == 3 and not r["trivial"]
    assert abs(sum(x["width"] for x in r["parts"]) + r["untraced"]["width"] - 100) < 0.01, "the bar adds up"
    # a couple's children inherit half of each: here exactly what their child has
    c = R.of_couple(father, mother)
    assert _lands(c) == _lands(r) and c["untraced"]["share"] == _F(3, 8)
    # somebody with no parents on record has nothing to say for themself; in a couple their own birthplace stands
    assert R.of(vaclav) is None and R.of(amos) is None
    c = R.of_couple(vaclav, bozena)
    assert _lands(c) == {"Moravia": _F(1, 2), "Bohemia": _F(1, 2)} and c["untraced"] is None
    # born in the old country to parents born there: one land, their own, is nothing to tell
    assert R.of(father)["trivial"] is False and _lands(R.of(father)) == {"Moravia": _F(1, 2), "Bohemia": _F(1, 2)}
    son = born("Karel Novak", "moravia", 1845)
    t.B["families"][t.B["people"][father]["parents"][0]]["children"].append({"ref": son})
    t.B["people"][son]["parents"].append(t.B["people"][father]["parents"][0])
    vaclav_only = t.family(vaclav, None, [born("Petr Novak", "moravia", 1848)])
    petr = t.B["families"][vaclav_only]["children"][0]["ref"]
    assert roots.Roots(t.B).of(petr)["trivial"], "all Moravia, and born there: no block is printed for that"
    # born in Canada with no parents on record: North America, so not traced, and never a land called Canada
    alice = born("Alice Morris", "canada", 1881, "F")
    dick = born("Dick Toepel", "usa", 1905)
    t.family(None, alice, [dick])
    r = roots.Roots(t.B).of(dick)
    assert _lands(r) == {} and r["untraced"]["share"] == 1 and (alice, _F(1, 2), roots.NA_BORN) in [(e["id"], e["share"], e["why"]) for e in r["untraced"]["ends"]]
    # every subject's parts add up to the whole
    for pid, x in roots.Roots(t.B).everyone().items():
        assert x["traced"] + (x["untraced"]["share"] if x["untraced"] else 0) == 1, pid
    assert home in t.B["families"]


def test_roots_use_what_a_missing_birthplace_leaves_to_go_on(_work):
    t, pl, born = _roots_tree()
    jan = born("Jan Dvorak", "moravia", 1860)
    old = t.person("Old Dvorak")                                           # nothing on record: counts with his son, born in Moravia
    anna = t.person("Anna Dvorakova", "F", events=[t.event("Residence", 1850, place=pl["bohemia"])])    # lived in Bohemia
    t.family(old, anna, [jan])
    kate = born("Kate Smith", "usa", 1862, "F")
    joe = born("Joe Dvorak", "usa", 1890)
    t.family(jan, kate, [joe])
    R = roots.Roots(t.B)
    r = R.of(joe)
    assert _lands(r) == {"Moravia": _F(1, 4), "Bohemia": _F(1, 4)} and r["untraced"]["share"] == _F(1, 2)
    assert {x["land"]: [e["id"] for e in x["ends"]] for x in r["parts"]} == {"Moravia": [jan], "Bohemia": [anna]}
    assert R.born(anna) == ("Bohemia", roots.LIVED_THERE) and R.born(old) == ("", "")
    # what is not an origin: where a soldier fell and was buried, the port somebody sailed from, two countries at once
    soldier = t.person("Frank Wood", events=[t.event("Military Service", 1918, place=pl["france"]), t.event("Death", 1918, place=pl["france"]),
                                             t.event("Burial", 1918, place=pl["france"])])
    sailed = t.person("Tom Tauber", events=[t.event("Emigration", 1907, place=pl["germany"]), t.event("Departure", 1907, place=pl["germany"])])
    moved = t.person("Nils Berg", events=[t.event("Residence", 1850, place=pl["denmark"]), t.event("Residence", 1860, place=pl["sweden"])])
    stayed = t.person("Lars Berg", events=[t.event("Census", 1850, place=pl["denmark"]), t.event("Residence", 1880, place=pl["usa"])])
    for who, want in ((soldier, ("", "")), (sailed, ("", "")), (moved, ("", "")), (stayed, ("Denmark", roots.LIVED_THERE))):
        assert R.born(who) == want, (t.B["people"][who]["name"]["display"], R.born(who))
    # a baptism stands in for a birth; a birthplace that names no country is listed, and nothing is taken from below it
    baptised = t.person("Ole Berg", events=[t.event("Baptism", 1840, place=pl["norway"])])
    christened = t.person("Per Berg", events=[t.event("Christening", 1842, place=pl["norway"])])
    assert R.born(baptised) == ("Norway", roots.BORN) and R.born(christened) == ("Norway", roots.BORN)
    # a land is carried up only through people with no birthplace: somebody born in America breaks it
    unknown = t.person("Nobody Known")
    back = born("Return Novak", "usa", 1830)
    t.family(unknown, None, [back])
    ivan = born("Ivan Novak", "moravia", 1860)
    t.family(back, None, [ivan])
    ned = born("Ned Novak", "usa", 1890)
    t.family(ivan, None, [ned])
    r = roots.Roots(t.B).of(ned)
    assert _lands(r) == {"Moravia": _F(1, 4)}, "Ivan's missing mother counts with him; his American-born father's line does not"
    assert {(e["id"], e["share"], e["why"]) for e in r["untraced"]["ends"]} == {(ned, _F(1, 2), roots.NA_BORN), (back, _F(1, 8), roots.NA_BORN),
                                                                                (unknown, _F(1, 8), roots.NO_PLACE)}
    lost = born("Hugh Lost", "nowhere", 1600)
    child = born("Ann Lost", "england", 1630, "F")
    t.family(lost, None, [child])
    kid = born("Will Lost", "usa", 1660)
    t.family(None, child, [kid])
    R = roots.Roots(t.B)
    r = R.of(kid)
    assert R.born(lost) == ("", roots.UNPLACED) and R.unplaced == {"Irchester": 1}
    # Will's father is not on record (born in America: not traced); his mother Ann, born in England, has no mother on
    # record (England, through Ann) and a father whose birthplace names no country (not traced, and not England by guess)
    assert _lands(r) == {"England": _F(1, 4)} and r["untraced"]["share"] == _F(3, 4), (_lands(r), r["untraced"])
    assert {(e["id"], e["why"]) for e in r["untraced"]["ends"]} == {(kid, roots.NA_BORN), (lost, roots.UNPLACED)}
    # born in Leiden to English parents: English; with no parents on record, the birthplace is all there is
    e1, e2 = born("Giles Carver", "england", 1580), born("Joan Carver", "england", 1582, "F")
    w = born("Isaac Carver", "leiden", 1612)
    t.family(e1, e2, [w])
    lone = born("Moses Fletcher", "leiden", 1614)
    k1, k2 = born("Eli Carver", "usa", 1640), born("Seth Fletcher", "usa", 1642)
    t.family(w, None, [k1]); t.family(lone, None, [k2])
    R = roots.Roots(t.B)
    assert _lands(R.of(k1)) == {"England": _F(1, 2)} and [e["id"] for e in R.of(k1)["parts"][0]["ends"]] == [e1, e2]
    assert _lands(R.of(k2)) == {"Netherlands": _F(1, 2)}


def test_roots_follow_birth_and_never_read_the_living(_work):
    t, pl, born = _roots_tree()
    # adopted by both: nothing to say. A stepfather is not followed; the birth mother is
    a1, a2 = born("Adam Holm", "sweden", 1900), born("Eva Holm", "sweden", 1902, "F")
    kai = born("Kai Holm", "usa", 1930)
    adoptive = t.family(a1, a2, [kai])
    t.B["families"][adoptive]["children"][0].update(frel="Adopted", mrel="Adopted")
    step, mum = born("Sven Dahl", "denmark", 1900), born("Liv Moe", "norway", 1904, "F")
    lena = born("Lena Moe", "usa", 1932, "F")
    f = t.family(step, mum, [lena])
    t.B["families"][f]["children"][0].update(frel="Stepchild")
    R = roots.Roots(t.B)
    assert R.of(kai) is None and R.birth_parents(kai) == (None, None)
    r = R.of(lena)
    assert R.birth_parents(lena) == (None, mum)
    assert _lands(r) == {"Norway": _F(1, 2)} and "Denmark" not in _lands(r), "the stepfather's Denmark is not hers by birth"
    assert [(e["id"], e["why"]) for e in r["untraced"]["ends"]] == [(lena, roots.NA_BORN)]
    # a living parent is passed through; nothing of their own is read, even if a place were to slip into the bundle
    gran = born("Greta Lind", "sweden", 1890, "F")
    dad = t.person("Olof Lind", status="living", events=[t.event("Birth", 1925, place=pl["france"]), t.event("Residence", 1950, place=pl["germany"])])
    t.family(None, gran, [dad])
    girl = t.person("Maja Lind", "F", status="living")
    home = t.family(dad, None, [girl])
    small = t.person("Living child", "U", status="living", minor=True)
    t.family(girl, None, [small])
    R = roots.Roots(t.B)
    assert R.born(dad) == ("", ""), "a living person's own birthplace is never read"
    r = R.of(girl)
    assert _lands(r) == {"Sweden": _F(1, 4)} and r["untraced"]["share"] == _F(3, 4)
    assert {(e["id"], e["share"], e["why"]) for e in r["untraced"]["ends"]} == {(girl, _F(1, 2), roots.LIVING), (dad, _F(1, 4), roots.LIVING)}
    # a child under 18 is never the subject, alone or in a couple, and is in nothing the Roots page is given
    assert R.of(small) is None and R.of_couple(girl, small) is None and small not in R.everyone()
    data = roots.data_file(R, R.everyone(), lambda p: p["name"]["display"])
    assert small not in data["people"] and small not in data["names"] and "Living child" not in json.dumps(data)
    assert data["names"][girl] == ["Maja Lind", 1] and data["names"][gran] == ["Greta Lind", 0], "name, and whether living"
    assert data["people"][girl]["p"] == [["Sweden", "x1", 0.25, [[gran, 0.25, roots.BORN]], 0]], data["people"][girl]
    assert data["people"][girl]["u"][0] == 0.75 and home in t.B["families"]
    assert set(data["couples"]) == {adoptive, f}, "a couple is two people who may be named; a family with one parent, or a child for one, is not"
    assert [(x["n"], x["s"], [y[0] for y in x["p"]]) for x in data["couples"][f]["p"]] == [("Scandinavian", 1.0, ["Denmark", "Norway"])], \
        "what their own children would inherit is half of each of them, and Denmark with Norway is said together"
    text = json.dumps(data)
    assert "1925" not in text and "France" not in text and "Germany" not in text, "no date, and nothing of a living person's places"
    # what a person's own page prints, the living like the dead: the roots, when a line reaches a land. Nobody living
    # is "born in the one land all their lines come from", because their own birthplace is not read: their page gets
    # the sum, through their parents. Somebody who has died and was born there needs none.
    per = t.person("Per Holm", status="living")
    tor = born("Tor Holm", "sweden", 1931)
    t.family(a1, a2, [per, tor])
    ann = t.person("Ann Holm", "F", status="living")
    t.family(kai, None, [ann])
    R = roots.Roots(t.B)
    r = R.of(per)
    assert _lands(r) == {"Sweden": _F(1)} and not r["trivial"] and roots.for_page(r) is r
    assert {e["id"] for e in r["parts"][0]["ends"]} == {a1, a2}, "through his parents, never his own birth"
    r = R.of(tor)
    assert _lands(r) == {"Sweden": _F(1)} and r["trivial"] and roots.for_page(r) is None
    r = R.of(girl)
    assert roots.for_page(r) is r, "a quarter traced is something to print"
    r = R.of(ann)
    assert not r["parts"] and r["untraced"]["share"] == 1 and roots.for_page(r) is None, "nothing traced: her page prints nothing"


def test_roots_put_lands_that_are_said_together_in_a_group(_work):
    t, pl, born = _roots_tree()
    vaclav, bozena = born("Vaclav Novak", "moravia", 1820), born("Bozena Kralova", "bohemia", 1822, "F")
    jan = born("Jan Novak", "usa", 1850)
    t.family(vaclav, bozena, [jan])
    hilde = born("Hilde Braun", "germany", 1852, "F")
    eva = born("Eva Novak", "usa", 1880, "F")
    t.family(jan, hilde, [eva])
    R = roots.Roots(t.B)
    # Bohemia and Moravia are still told apart, and are added together as Czech, with the two inside
    r = R.of(jan)
    assert _lands(r) == {"Bohemia": _F(1, 2), "Moravia": _F(1, 2)}, "the lands themselves are not merged"
    assert len(r["rows"]) == 1 and r["rows"][0]["group"] == "Czech" and r["rows"][0]["share"] == 1 and r["rows"][0]["pct"] == "100%"
    assert [(x["land"], x["share"]) for x in r["rows"][0]["parts"]] == [("Bohemia", _F(1, 2)), ("Moravia", _F(1, 2))]
    assert {e["id"] for x in r["rows"][0]["parts"] for e in x["ends"]} == {vaclav, bozena}, "each land keeps who it comes through"
    r = R.of(eva)
    assert [(x.get("group") or x["land"], x["share"]) for x in r["rows"]] == [("Czech", _F(1, 2)), ("Germany", _F(1, 2))]
    assert "group" not in r["rows"][1] and r["rows"][1]["land"] == "Germany", "a land in no group is a row of its own, as before"
    # a group stands where what it adds up to puts it, and its share is the exact sum, not the sum of the rounded parts
    ends = [(_F(15, 128), "Bohemia", "A", roots.BORN, 3), (_F(1, 128), "Moravia", "B", roots.BORN, 7),
            (_F(3, 32), "Germany", "C", roots.BORN, 4), (_F(25, 32), "", "D", roots.NA_BORN, 2)]
    r = R._shape(None, ends)
    assert [x.get("group") or x["land"] for x in r["rows"]] == ["Czech", "Germany"], "an eighth together comes before three thirty-seconds"
    czech = r["rows"][0]
    assert czech["share"] == _F(1, 8) and czech["pct"] == "12.5%" and czech["width"] == 12.5
    assert [(x["land"], x["pct"]) for x in czech["parts"]] == [("Bohemia", "12%"), ("Moravia", "under 1%")], "largest first inside the group"
    assert [x["land"] for x in r["parts"]] == ["Bohemia", "Germany", "Moravia"], "the plain list of lands is as it was"
    # one land of the group on its own is still a row of the group: the pages say "Czech (Bohemia)"
    r = R._shape(None, [(_F(1, 4), "Bohemia", "A", roots.BORN, 2), (_F(3, 4), "", "D", roots.NA_BORN, 1)])
    assert len(r["rows"]) == 1 and r["rows"][0]["group"] == "Czech" and [x["land"] for x in r["rows"][0]["parts"]] == ["Bohemia"]
    # a birthplace that says only "Austria" is Bohemia or Moravia, and belongs to the group too
    r = R._shape(None, [(_F(1, 2), "Bohemia or Moravia", "A", roots.BORN, 1), (_F(1, 2), "Moravia", "B", roots.BORN, 1)])
    assert [x.get("group") for x in r["rows"]] == ["Czech"] and [x["land"] for x in r["rows"][0]["parts"]] == ["Bohemia or Moravia", "Moravia"]
    assert roots.GROUP_OF == {"Bohemia": "Czech", "Moravia": "Czech", "Bohemia or Moravia": "Czech", "Denmark": "Scandinavian", "Norway": "Scandinavian",
                              "Sweden": "Scandinavian", "England": "British", "Scotland": "British"} and roots.GROUP_ALONE == {"Czech"}
    # countries that are said together are a group only when two of them are there: Denmark alone is Denmark
    A, Bn = roots.BORN, roots.NA_BORN
    r = R._shape(None, [(_F(1, 4), "Denmark", "A", A, 1), (_F(3, 4), "", "D", Bn, 1)])
    assert [x.get("group") or x["land"] for x in r["rows"]] == ["Denmark"] and "group" not in r["rows"][0]
    r = R._shape(None, [(_F(1, 4), "Denmark", "A", A, 1), (_F(1, 8), "Sweden", "B", A, 2), (_F(1, 16), "Norway", "C", A, 3), (_F(9, 16), "", "D", Bn, 1)])
    assert [(x["group"], x["pct"], [y["land"] for y in x["parts"]]) for x in r["rows"]] == [("Scandinavian", "44%", ["Denmark", "Sweden", "Norway"])]
    r = R._shape(None, [(_F(1, 8), "England", "A", A, 1), (_F(1, 8), "Scotland", "B", A, 1), (_F(1, 4), "Ireland", "C", A, 1), (_F(1, 2), "", "D", Bn, 1)])
    assert [(x.get("group") or x["land"], x["share"]) for x in r["rows"]] == [("British", _F(1, 4)), ("Ireland", _F(1, 4))], "Ireland is said on its own"
    r = R._shape(None, [(_F(1, 8), "England", "A", A, 1), (_F(1, 4), "Germany", "B", A, 1), (_F(5, 8), "", "D", Bn, 1)])
    assert [x.get("group") or x["land"] for x in r["rows"]] == ["Germany", "England"], "England alone is England"
    # several groups at once, each where its sum puts it
    r = R._shape(None, [(_F(1, 4), "Denmark", "A", A, 1), (_F(1, 8), "Norway", "B", A, 1), (_F(1, 8), "England", "C", A, 1), (_F(1, 4), "Bohemia", "E", A, 1), (_F(1, 4), "", "D", Bn, 1)])
    assert [(x.get("group") or x["land"], x["pct"]) for x in r["rows"]] == [("Scandinavian", "37.5%"), ("Czech", "25%"), ("England", "12.5%")]
    assert [x["land"] for x in r["rows"][1]["parts"]] == ["Bohemia"], "Czech stands for one of its lands alone"
    # the Roots page is given the same rows: a land is a list, a group says its name, its sum and its lands
    data = roots.data_file(R, R.everyone(), lambda p: p["name"]["display"])
    assert data["people"][jan]["p"] == [{"n": "Czech", "s": 1.0, "p": [["Bohemia", "bohemia", 0.5, [[bozena, 0.5, roots.BORN]], 0],
                                                                        ["Moravia", "moravia", 0.5, [[vaclav, 0.5, roots.BORN]], 0]]}]
    assert data["people"][eva]["p"][0]["n"] == "Czech" and data["people"][eva]["p"][0]["s"] == 0.5
    assert data["people"][eva]["p"][1] == ["Germany", "germany", 0.5, [[hilde, 0.5, roots.BORN]], 0]
    couple = next(c for c in data["couples"].values() if {c["a"], c["b"]} == {vaclav, bozena})
    assert couple["p"] == data["people"][jan]["p"], "what a couple's children inherit is grouped the same way"
    # being born where all the lines come from is still judged by the land, not by the group
    franz = born("Franz Novak", "moravia", 1851)
    t.family(vaclav, bozena, [franz])
    R = roots.Roots(t.B)
    assert not R.of(franz)["trivial"] and roots.for_page(R.of(franz)), "born in Moravia, half Bohemian: there is something to tell"


def test_roots_in_words(_work):
    for share, words in ((_F(1, 4), "25%"), (_F(1, 8), "12.5%"), (_F(1, 16), "6%"), (_F(1, 32), "3%"), (_F(3, 8), "37.5%"),
                         (_F(1, 256), "under 1%"), (_F(255, 256), "over 99%"), (_F(1), "100%"), (_F(0), "0%"), (0.592, "59%")):
        assert roots.pct(share) == words, (share, roots.pct(share))
    for name, land in (("Mostiště, Rokycany, Bohemia", "Bohemia"), ("Štítná house 12", "Moravia"), ("Popov", "Moravia"),
                       ("Nedašov, Zlinsky, Czech Republic", "Moravia"), ("house 35 Svatý Štěpán, parish Brumov na Vláře", "Moravia"),
                       ("Plzeň, Bohemia", "Bohemia"), ("Austria", "Bohemia or Moravia"), ("Germany", "Germany"),
                       ("Two Rivers, Manitowoc, Wisconsin, USA", "United States"), ("Granby, Quebec, Canada", "Canada"),
                       ("Henlow, Bedfordshire, England", "England"), ("Irchester", ""), ("", "")):
        assert roots.land_of(name) == land, (name, roots.land_of(name))


def test_roots_on_the_pages(work):
    try:
        import jinja2, markdown  # noqa: F401
    except ImportError:
        print("    (skipped: jinja2/markdown not installed)")
        return
    try:
        x = _export_helpers()
        t, h = x.lindqvist()
        rc, B, _text, report, err, out = x.run_export(t, work)
    except (AttributeError, TypeError, ValueError) as e:
        print(f"    (skipped: the export test's helpers have changed: {e})")
        return
    assert rc == 0, report[-2000:] + err
    anton, ebba, erik, maja, ingrid, saga = (t.gid(h[k]) for k in ("anton", "ebba", "erik", "maja", "ingrid", "saga"))
    children = {pid for pid, p in B["people"].items() if p.get("minor")}
    assert children, "the invented tree has children under 18"
    # Anton's parents, born in Sweden and in Norway; Ebba born in Sweden. Their son Erik is living.
    place = lambda pid, name: {"id": pid, "name": name, "display": name, "alt_names": [], "citations": [], "code": "", "enclosed_by": [],      # noqa: E731
                               "flags": [], "handle": pid, "hierarchy": [pid], "lat": None, "long": None, "media": [], "notes": [],
                               "provenance": [], "review": "unreviewed", "tags": [], "type": "Town", "urls": []}
    B["places"].update({"P9001": place("P9001", "Lillby, Sweden"), "P9002": place("P9002", "Bergen, Norway"),
                        "P9003": place("P9003", "Albany, New York, USA")})
    a = B["people"][anton]
    for pid, eid, first, sur, where, gender in (("I9001", "E9001", "Gustav", "Lindqvist", "P9001", "M"), ("I9002", "E9002", "Solveig", "Dahl", "P9002", "F")):
        ev = dict(B["events"][a["birth"]["event"]], id=eid, handle=eid, place=where, participants=[{"person": pid, "role": "Primary"}])
        ev["date"] = dict(ev["date"], year=1870, text="1870", iso="1870", month=None, day=None)
        B["events"][eid] = ev
        B["people"][pid] = dict(a, id=pid, handle=pid, gender=gender, events=[{"ref": eid, "role": "Primary"}], families=["F9001"], parents=[],
                                media=[], notes=[], name=dict(a["name"], display=f"{first} {sur}", first=first, surname=sur, sort=f"{sur}, {first}"),
                                birth=dict(a["birth"], event=eid, place=where, date=ev["date"], year=1870))
    B["families"]["F9001"] = dict(B["families"][a["families"][0]], id="F9001", handle="F9001", father="I9001", mother="I9002",
                                  children=[{"ref": anton}], events=[], citations=[], media=[], notes=[])
    a["parents"] = ["F9001"]
    # Amos, born in New York; his father is on record with nothing known of him, his mother is not on record
    B["events"]["E9004"] = dict(B["events"]["E9001"], id="E9004", handle="E9004", place="P9003", participants=[{"person": "I9004", "role": "Primary"}])
    B["people"]["I9004"] = dict(B["people"]["I9001"], id="I9004", handle="I9004", events=[{"ref": "E9004", "role": "Primary"}], families=[], parents=["F9002"],
                                name=dict(a["name"], display="Amos Reed", first="Amos", surname="Reed", sort="Reed, Amos"),
                                birth=dict(B["people"]["I9001"]["birth"], event="E9004", place="P9003"))
    B["people"]["I9005"] = dict(B["people"]["I9001"], id="I9005", handle="I9005", events=[], families=["F9002"], parents=[], birth=None,
                                name=dict(a["name"], display="Old Reed", first="Old", surname="Reed", sort="Reed, Old"))
    B["families"]["F9002"] = dict(B["families"]["F9001"], id="F9002", handle="F9002", father="I9005", mother=None, children=[{"ref": "I9004"}])
    # Karel, born in Bohemia, and Marta, born in Moravia, had Vera in New York; Karel and Solveig had Olga there
    B["places"].update({"P9004": place("P9004", "Plzeň, Bohemia"), "P9005": place("P9005", "Brumov, Moravia")})
    for pid, eid, first, sur, where, gender, fams, parents in (
            ("I9007", "E9007", "Karel", "Novak", "P9004", "M", ["F9004", "F9005"], []), ("I9008", "E9008", "Marta", "Kralova", "P9005", "F", ["F9004"], []),
            ("I9009", "E9009", "Vera", "Novak", "P9003", "F", ["F9006"], ["F9004"]), ("I9010", "E9010", "Olga", "Novak", "P9003", "F", [], ["F9005"]),
            ("I9011", "E9011", "Nora", "Lindqvist", "P9003", "F", [], ["F9006"])):
        B["events"][eid] = dict(B["events"]["E9001"], id=eid, handle=eid, place=where, participants=[{"person": pid, "role": "Primary"}])
        B["people"][pid] = dict(B["people"]["I9001"], id=pid, handle=pid, gender=gender, events=[{"ref": eid, "role": "Primary"}], families=fams, parents=parents,
                                name=dict(a["name"], display=f"{first} {sur}", first=first, surname=sur, sort=f"{sur}, {first}"),
                                birth=dict(B["people"]["I9001"]["birth"], event=eid, place=where))
    B["families"]["F9004"] = dict(B["families"]["F9001"], id="F9004", handle="F9004", father="I9007", mother="I9008", children=[{"ref": "I9009"}])
    B["families"]["F9005"] = dict(B["families"]["F9001"], id="F9005", handle="F9005", father="I9007", mother="I9002", children=[{"ref": "I9010"}])
    B["people"]["I9002"]["families"] = ["F9001", "F9005"]
    # and Vera had Nora with Gustav, who was born in Sweden
    B["families"]["F9006"] = dict(B["families"]["F9001"], id="F9006", handle="F9006", father="I9001", mother="I9009", children=[{"ref": "I9011"}])
    B["people"]["I9001"]["families"] = ["F9001", "F9006"]
    # Ruth, Amos's daughter, is living: every line of hers stops in America
    B["people"]["I9006"] = dict(B["people"][erik], id="I9006", handle="I9006", families=[], parents=["F9003"],
                                name=dict(B["people"][erik]["name"], display="Ruth Reed", first="Ruth", surname="Reed", sort="Reed, Ruth"))
    B["families"]["F9003"] = dict(B["families"]["F9002"], id="F9003", handle="F9003", father="I9004", mother=None, children=[{"ref": "I9006"}])
    B["people"]["I9004"]["families"] = ["F9003"]
    e = B["people"][ebba]
    e["birth"] = dict(e["birth"], place="P9001")
    B["events"][e["birth"]["event"]]["place"] = "P9001"
    bundle_path = os.path.join(out, "data", "bundle.json")
    json.dump(B, open(bundle_path, "w", encoding="utf-8"))
    cfg = json.load(open(ROOT / "site" / "config.json", encoding="utf-8"))
    cfg.update({"lines": [], "root_person": erik})
    cfg_path = os.path.join(work, "config.json")
    json.dump(cfg, open(cfg_path, "w", encoding="utf-8"))
    site = os.path.join(work, "_site")
    r = subprocess.run([sys.executable, str(ROOT / "site" / "build.py"), "--bundle", bundle_path, "--media", os.path.join(out, "media"),
                        "--config", cfg_path, "--content", os.path.join(out, "content"), "--out", site], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr

    def page(rel):
        return open(os.path.join(site, rel), encoding="utf-8").read()

    def words(html):
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()

    # somebody who has died: the roots are printed on the page, after the family and before the evidence
    html = page(f"person/{anton}/index.html")
    block = html[html.index('<section class="roots" id="roots">'):]
    block = block[:block.index("</section>")]
    said = words(block)
    assert "100% Scandinavian 50% Norway through Solveig Dahl 50% Sweden through Gustav Lindqvist" in said, said
    assert block.count('class="rgroup"') == 1, "Norway and Sweden are said together"
    assert "not DNA" in said and f'href="/roots/#{anton}"' in block and 'href="/person/I9001/"' in block
    assert "Not traced yet" not in said, "both lines reach the old country"
    assert html.index('id="family"') < html.index('id="roots"') < html.index('id="life"'), "the story, the family, the roots, then the evidence"
    assert '<a href="#roots">Roots</a>' in html
    # born in Sweden with no parents on record: nothing to say, so nothing is printed
    assert 'id="roots"' not in page("person/I9001/index.html") and 'id="roots"' not in page(f"person/{ebba}/index.html")
    # a living adult: the roots are printed on their own page too, read from ancestors who have died and never from
    # their own record. The page says so, and gives no date, no town and nothing of where the living person was born.
    def roots_block(html):
        cut = html[html.index('<section class="roots" id="roots">'):]
        return cut[:cut.index("</section>")]

    def living_note(html):
        at = html.index('<p class="living-note">')
        return words(html[at:html.index("</p>", at)])

    side_link = re.compile(r'class="linetag[^"]*" href="/roots/#')
    living = page(f"person/{erik}/index.html")
    block = roots_block(living)
    said = words(block)
    assert said.index("100% Scandinavian") < said.index("75% Sweden through") < said.index("25% Norway through Solveig Dahl") and "Not traced yet" not in said, said
    assert f'href="/person/{ebba}/"' in block and 'href="/person/I9001/"' in block and 'href="/person/I9002/"' in block
    assert "Nothing here is read from Erik’s own record" in said and "by birth" not in said and "their own birth" not in said, said
    assert "Lillby" not in living and "Bergen" not in living and not re.search(r"\b(1[5-9]|20)\d\d\b", said), "no town, no date"
    assert "and Roots, which is worked out from ancestors who have died" in living_note(living), living_note(living)
    assert not side_link.search(living) and 'name="robots" content="noindex' in living, "the block stands in for the link"
    assert living.index('id="family"') < living.index('id="roots"') and 'id="life"' not in living
    # Saga, living, is Erik and Maja's daughter by birth. Maja's parents are not on record and Maja is living, so that
    # half is not traced, and the page names Maja as where the line stops without a word of where she was born.
    block = roots_block(page(f"person/{saga}/index.html"))
    said = words(block)
    assert said.index("50% Scandinavian") < said.index("37.5% Sweden through") < said.index("12.5% Norway through Solveig Dahl") < said.index("50% Not traced yet"), said
    assert "Where the line stops" in said and "living, with a parent not on record" in said and f'href="/person/{maja}/"' in block, said
    # no parent on record: nothing to print and nothing to link to, and the note at the top stays as it was
    lone = page(f"person/{maja}/index.html")
    assert 'id="roots"' not in lone and '/roots/#' not in lone and "Roots" not in living_note(lone)
    # Ruth is living and nothing of hers is traced: no block; the page links to the Roots page, which says where her lines stop
    ruth = page("person/I9006/index.html")
    assert 'id="roots"' not in ruth and "rbar" not in ruth and "Not traced yet" not in ruth and "Roots" not in living_note(ruth)
    assert side_link.search(ruth) and 'href="/roots/#I9006"' in ruth
    # everybody: the block is on a page exactly when a line reaches a land, the living and the dead alike; a living
    # page has the block or the link, never both; and no block anywhere names a child
    everyone = roots.Roots(B).everyone()
    with_block = set()
    for pid, q in B["people"].items():
        if q.get("minor"):
            assert not os.path.exists(os.path.join(site, "person", pid, "index.html")), "a child under 18 has no page"
            continue
        html = page(f"person/{pid}/index.html")
        has = 'id="roots"' in html
        assert has == bool(roots.for_page(everyone.get(pid))), pid
        assert not (has and side_link.search(html)), pid
        if has:
            with_block.add(pid)
            assert not any(f"/person/{child}/" in roots_block(html) for child in children) and "Living child" not in roots_block(html), pid
    assert with_block == {anton, erik, saga, "I9009", "I9010", "I9011"}, with_block
    # lands that are said together: Vera is all Czech, and the page says so with Bohemia and Moravia inside
    block = roots_block(page("person/I9009/index.html"))
    said = words(block)
    assert "100% Czech 50% Bohemia through Karel Novak 50% Moravia through Marta Kralova" in said, said
    assert block.count('class="rgroup"') == 1 and block.count('<ul class="rsub">') == 1 and block.count('<i class="rl-') == 2, "one group, its two lands inside, a swatch in both colours"
    assert block.index('class="rgroup"') < block.index('<ul class="rsub">') < block.index("Bohemia") < block.index("Moravia") < block.index("</ul></li>")
    assert block.count('style="width:50.0%"') == 2 and "Not traced yet" not in said, "the bar still draws each land"
    # Olga has one land of the group: one row, which says both
    block = roots_block(page("person/I9010/index.html"))
    said = words(block)
    assert "50% Czech (Bohemia) through Karel Novak" in said and "50% Norway through Solveig Dahl" in said, said
    assert 'class="rgroup"' not in block and 'class="rsub"' not in block and said.index("Czech (Bohemia)") < said.index("Norway")
    # Nora is half Czech and half Swedish: the group stands where its half puts it, and the bar keeps its two lands side by side
    block = roots_block(page("person/I9011/index.html"))
    said = words(block)
    assert "50% Czech 25% Bohemia through Karel Novak 25% Moravia through Marta Kralova 50% Sweden through Gustav Lindqvist" in said, said
    assert re.findall(r'<span class="rl-(\w+)" style="width:([\d.]+)%"', block) == [("bohemia", "25.0"), ("moravia", "25.0"), ("x1", "50.0")], "the bar, in the order of the rows"
    # the Roots page and its data: lands and names, the living by name, no child, no date
    assert os.path.exists(os.path.join(site, "roots", "index.html")) and "/roots/</loc>" in page("sitemap.xml")
    rp = page("roots/index.html")
    assert f'data-root="{erik}"' in rp and "Lindqvist" not in rp and "Dahl" not in rp and not re.search(r"\d% (Sweden|Norway|Scandinavian)", words(rp)), \
        "the page itself prints nobody's roots"
    assert "not DNA" in words(rp) and "Birth parents only" in words(rp) and 'src="/static/roots.js?v=' in rp
    assert "Czech is Bohemia and Moravia" in words(rp) and "together as Scandinavian" in words(rp) and "as British" in words(rp), "the page says what the groups are"
    data = json.loads(page("data/roots.json"))
    assert set(data["people"]) == {anton, erik, saga, "I9004", "I9006", "I9009", "I9010", "I9011"} and not children & (set(data["people"]) | set(data["names"]))
    assert [x["n"] if isinstance(x, dict) else x[0] for x in data["people"]["I9011"]["p"]] == ["Czech", "Sweden"]
    assert data["people"]["I9009"]["p"] == [{"n": "Czech", "s": 1.0, "p": [["Bohemia", "bohemia", 0.5, [["I9007", 0.5, "born"]], 0],
                                                                            ["Moravia", "moravia", 0.5, [["I9008", 0.5, "born"]], 0]]}]
    assert data["people"]["I9010"]["p"][0] == {"n": "Czech", "s": 0.5, "p": [["Bohemia", "bohemia", 0.5, [["I9007", 0.5, "born"]], 0]]}
    # nothing traced: the person's own page says nothing; the Roots page has the lines and where they stop
    assert 'id="roots"' not in page("person/I9004/index.html") and "Not traced yet" not in page("person/I9004/index.html")
    assert data["people"]["I9004"] == {"p": [], "g": 1, "u": [1.0, [["I9004", 0.5, "na"], ["I9005", 0.5, "noplace"]], 0]}, data["people"]["I9004"]
    # Ingrid was adopted by Erik and Maja: this follows birth, her birth parents are not on record, so it says nothing of her
    assert ingrid not in data["people"] and '/roots/#' not in page(f"person/{ingrid}/index.html") and 'id="roots"' not in page(f"person/{ingrid}/index.html")
    assert data["people"]["I9006"]["p"] == [] and data["people"]["I9006"]["u"][0] == 1.0 and data["people"]["I9006"]["u"][1][0] == ["I9006", 0.5, "living"]
    assert [(x["n"], x["s"], [y[:3] for y in x["p"]]) for x in data["people"][saga]["p"]] == [("Scandinavian", 0.5, [["Sweden", "x1", 0.375], ["Norway", "x2", 0.125]])]
    assert data["people"][saga]["u"][0] == 0.5
    assert data["people"][erik]["p"] == [{"n": "Scandinavian", "s": 1.0, "p": [["Sweden", "x1", 0.75, [[ebba, 0.5, "born"], ["I9001", 0.25, "born"]], 0],
                                                                                 ["Norway", "x2", 0.25, [["I9002", 0.25, "born"]], 0]]}], data["people"][erik]
    assert "u" not in data["people"][erik] and data["names"][erik] == ["Erik Lindqvist", 1] and data["names"][ebba][1] == 0
    fam = next(fid for fid, f in B["families"].items() if f.get("father") == erik and f.get("mother") == maja)
    couple = data["couples"][fam]
    assert [(x["n"], x["s"], [y[:3] for y in x["p"]]) for x in couple["p"]] == [("Scandinavian", 0.5, [["Sweden", "x1", 0.375], ["Norway", "x2", 0.125]])]
    assert couple["u"][0] == 0.5
    assert couple["u"][1] == [[maja, 0.5, "living"]], "her half is not traced: no parent on record, and her own birthplace is never read"
    text = json.dumps(data)
    assert not re.search(r"\b(18|19|20)\d\d\b", text) and "Lillby" not in text and "Bergen" not in text and "Plzeň" not in text and "Brumov" not in text, "no date and no town in the data file"
    for child in children:
        assert child not in text
    fam_page = page(f"family/{fam}/index.html")
    assert f'href="/roots/#{fam}"' in fam_page and "Sweden" not in fam_page
    assert 'href="/roots/"' in page("index.html") and "Roots: where we come from" in open(ROOT / "site" / "static" / "search.js", encoding="utf-8").read()
    # what the site says it shows for the living stays true: the About text and the Czech page name Roots
    assert "kořeny" in page("cs/index.html") and "nikdy z údajů o žijící osobě" in page("cs/index.html")
    about = open(ROOT / "content" / "about.md", encoding="utf-8").read()
    assert "A living adult’s page also shows [Roots](/roots/)" in about and "never from the living person’s own record" in about
    # the script puts names in as text, and says the shares in the same words as the build
    js = open(ROOT / "site" / "static" / "roots.js", encoding="utf-8").read()
    assert "innerHTML" not in js and "'under 1%'" in js and "'over 99%'" in js and "localStorage.getItem('tx-me')" in js
    assert "pct(row.s)" in js and "row.n + ' (' + row.p[0][0] + ')'" in js, "a group's share comes from the build, and one land alone says both names"


# ---------------------------------------------------------------- why a source needs a look (flags.py)
def _checker(nid, when, verdict, rest="The record is readable.\nFlags: something"):
    return {"id": nid, "type": "Research", "text": f"Validator (claude-sonnet-5-5, {when}): {verdict}, confidence 2/4, tier record.\n{rest}"}


def _cit(cid, flagged_=True, review="unreviewed"):
    return {"id": cid, "flags": ["needs-human"] if flagged_ else [], "review": review, "notes": []}


def test_a_reading_of_a_flag_is_checked_and_counts_only_for_the_note_it_read(work):
    ok = {"id": "C1", "note": "2026-10-28", "kind": "ok", "why": ["m", "a"]}
    opened = {"id": "C2", "note": "2026-10-28", "kind": "open", "settle": "The census says Quebec; the tree says Vermont. A baptism would decide."}
    assert flags.problem(ok) is None and flags.problem(opened) is None
    for bad, word in (({**ok, "why": []}, "why"), ({**ok, "why": ["m", "m"]}, "each once"), ({**ok, "why": ["z"]}, "why"),
                      ({**ok, "settle": "Also this, which is quite long enough."}, "no settle"),
                      ({**opened, "settle": "Too short."}, "settle"), ({**opened, "why": ["m"]}, "why belongs"),
                      ({**opened, "kind": "unsorted"}, "kind"), ({**opened, "kind": "bad"}, "kind"),
                      ({**opened, "note": "28 October"}, "note"), ({**opened, "id": ""}, "citation"), ("C2", "citation")):
        assert word in (flags.problem(bad) or ""), (bad, flags.problem(bad))
    # the file: what cannot be used is dropped and said; so is a reading that names the living, or a child
    os.makedirs(work)
    path = os.path.join(work, "flags.json")
    json.dump({"read": "2026-12-26", "by": "claude", "items": [
        ok, opened, {**opened}, {**opened, "id": "C3", "kind": "bad"},
        {**opened, "id": "C4", "settle": "Maja Holm says the census is wrong, and she would know it."},
        {**opened, "id": "C5", "settle": "A long enough sentence that the export marked for a child's name."}]}, open(path, "w"))
    warned = []
    R = flags.load(path, warn=warned.append, names_living=lambda t: "maja holm" in t.lower(), names_child=lambda cid: cid == "C5")
    assert sorted(R["items"]) == ["C1", "C2"] and (R["read"], R["by"]) == ("2026-12-26", "claude")
    assert [w.split(":")[0] for w in warned] == ["flags C2", "flags C3", "flags C4", "flags C5"], warned
    assert "second reading" in warned[0] and "living person" in warned[2] and "child under 18" in warned[3]
    assert "Maja" not in json.dumps(R) and "Holm" not in " ".join(warned), "the warning says where, never who"
    assert flags.load(os.path.join(work, "none.json"))["items"] == {}
    open(path, "w").write("{not json")
    assert flags.load(path, warn=warned.append)["items"] == {} and "cannot be read" in warned[-1]
    json.dump({"items": {"C1": ok}}, open(path, "w"))
    assert flags.load(path, warn=warned.append)["items"] == {} and "no list of items" in warned[-1]
    R = {"read": "2026-12-26", "by": "claude", "items": {"C1": {"note": "2026-10-28", "kind": "ok", "why": ["m", "a"], "settle": ""},
                                                           "C2": {"note": "2026-10-28", "kind": "open", "why": [], "settle": opened["settle"]}}}

    # not stamped: nothing to say. Stamped, and reviewed by a person since: nothing either
    note = [_checker("N1", "2026-10-28", "consistent")]
    assert flags.reading(_cit("C1", flagged_=False), note, R) is None
    assert flags.reading(_cit("C1", review="human"), note, R) is None
    assert flags.reading(_cit("C1", review="ai"), note, R)["kind"] == "ok", "AI-checked and flagged is still stamped needs a look"
    # a reading counts while the note it read is the checker's latest
    look = flags.reading(_cit("C1"), note, R)
    assert (look["kind"], look["label"], look["sorted"], look["why"]) == ("ok", "Nothing more to find", True, ["m", "a"])
    assert look["text"] == ("The record uses a married name that the tree already has, and gives an age or a year of birth within "
                            "three years of the tree’s, as census ages often are. It stays marked until Chris has passed it.")
    assert flags._sentence(["a", "m"]) == ("The record gives an age or a year of birth within three years of the tree’s, as census ages "
                                           "often are; and it uses a married name that the tree already has. It stays marked until Chris has passed it.")
    look = flags.reading(_cit("C2"), [_checker("N2", "2026-10-28", "contradicts")], R)
    assert (look["kind"], look["text"], look["sorted"], look["verdict"]) == ("open", opened["settle"], True, "contradicts")
    newer = note + [_checker("N3", "2026-12-22", "contradicts")]
    look = flags.reading(_cit("C1"), newer, R)
    assert (look["kind"], look["sorted"], look["when"]) == ("open", False, "2026-12-22") and "Nobody has yet sorted" in look["text"]
    assert flags.reading(_cit("C1"), list(reversed(newer)), R)["when"] == "2026-12-22", "the latest note, wherever it stands in the list"
    # no reading: only what the verdict allows
    for verdict, kind in (("supports", "unsorted"), ("consistent", "unsorted"), ("partial", "part"), ("contradicts", "open"),
                          ("irrelevant", "wrong"), ("unreadable", "wrong"), ("something-new", "unsorted")):
        look = flags.reading(_cit("C9"), [_checker("N9", "2026-12-22", verdict)], R)
        assert (look["kind"], look["sorted"]) == (kind, False), verdict
        assert "married name" not in look["text"] or kind == "unsorted", "no reason is given that nobody has read"
    look = flags.reading(_cit("C9"), [{"id": "N8", "type": "Research", "text": "2026-12-01 (karel): read the page."}], R)
    assert look["kind"] == "unsorted" and "its note is not on the page" in look["text"] and look["when"] is None
    assert flags.reading(_cit("C9"), [], None)["kind"] == "unsorted"
    assert flags.checker_note([{"id": "N", "text": "A note that quotes it: Validator (x, 2026-10-28): supports"}]) is None

    # validator 0.6.0: the checker's own account. Its note says what kind the flag is and what would settle it ...
    own = _checker("N5", "2026-12-27", "contradicts", "Read.\nFlags: born 1901 in the register; 1900 in the tree\nLimits: none\n"
                   "Kind: fix\nTo settle: The register gives 2 April 1901.  Correct the year in the tree.")
    assert {k: flags.checker_note([own])[k] for k in ("kind", "settle", "clean")} == {
        "kind": "fix", "settle": "The register gives 2 April 1901. Correct the year in the tree.", "clean": False}
    look = flags.reading(_cit("C9"), [own], R)
    assert (look["kind"], look["text"], look["sorted"], look["by"]) == ("fix", "The register gives 2 April 1901. Correct the year in the tree.", True, "checker")
    # ... a reading made by hand from that same note comes first; one made from an older note does not count
    mine = {"read": "x", "by": "y", "items": {"C9": {"note": "2026-12-27", "kind": "open", "why": [], "settle": "A reading by hand of the December note."}}}
    look = flags.reading(_cit("C9"), [own], mine)
    assert (look["kind"], look["by"], look["text"]) == ("open", "reading", "A reading by hand of the December note.")
    look = flags.reading(_cit("C1"), note + [own], R)
    assert (look["kind"], look["by"]) == ("fix", "checker"), "the older reading says ok; the checker has looked again and says otherwise"
    # ... an account that names a living person is not printed; nor is a kind the site does not know, or half an account
    look = flags.reading(_cit("C9"), [own], R, names_living=lambda t: "register" in t)
    assert (look["kind"], look["by"], look["sorted"]) == ("open", None, False) and "register gives" not in look["text"]
    for rest in ("Flags: x\nKind: ok\nTo settle: Nothing.", "Flags: x\nKind: sideways\nTo settle: Something.", "Flags: x\nKind: fix",
                 "Flags: x\nTo settle: Something with no kind.", "Flags: x\nIn the text: Kind: fix. To settle: nothing, mid-line."):
        look = flags.reading(_cit("C9"), [_checker("N6", "2026-12-27", "contradicts", rest)], R)
        assert (look["kind"], look["by"]) == ("open", None), rest
    # ... and a flagged source that it has read again and found in order says so, and waits for Chris
    again = note + [_checker("N7", "2026-12-27", "consistent", "Read again.\nOrdinary: her married name\nLimits: an age, not a date")]
    look = flags.reading(_cit("C8"), again, R)
    assert (look["kind"], look["by"], look["sorted"], look["why"]) == ("ok", "checker", True, [])
    assert look["text"] == "The checker read this record again on 27 December 2026 and has no remark left. It stays marked until Chris has passed it."
    assert flags.reading(_cit("C8"), [_checker("N7", "2026-12-27", "partial", "No flags line, and not a clean verdict.")], R)["kind"] == "part"
    assert flags._day("2026-01-05") == "5 January 2026" and flags._day("soon") == "soon"

    # --review: the flags with nothing left to settle, as review proposals for the applier. Only a reading of kind
    # "ok" made from the checker's latest note counts; not the checker's own account, not a flag that is gone
    B = {"notes": {"N1": note[0], "N5": own, "N7": again[1]}, "citations": {
        "C1": dict(_cit("C1"), notes=["N1"]), "C2": dict(_cit("C2"), notes=["N1"]),                      # ok; open
        "C3": dict(_cit("C3"), notes=["N1"]), "C4": dict(_cit("C4", flagged_=False), notes=["N1"]),       # ok; ok, and no longer flagged
        "C5": dict(_cit("C5"), notes=["N1", "N5"]), "C6": dict(_cit("C6"), notes=["N1", "N7"]),            # ok of an older note; read again, clean
        "C7": dict(_cit("C7"), notes=["N1"]),                                                              # no reading
        "C8": dict(_cit("C8"), notes=["N8"]), "C9": dict(_cit("C9"), notes=["N9"])}}                       # ok, but the checker doubted the record
    B["notes"]["N8"] = _checker("N8", "2026-10-28", "irrelevant", "No Lindqvist on the page.\nFlags: the wife is Maria Berg")
    B["notes"]["N9"] = {"id": "N9", "type": "Research", "text": "Validator (m, 2026-10-28): consistent, confidence 1/4, tier record.\nFlags: surname Berg"}
    R2 = {"read": "2026-12-26", "by": "claude", "items": {
        "C1": {"note": "2026-10-28", "kind": "ok", "why": ["m"], "settle": ""}, "C2": R["items"]["C2"],
        "C3": {"note": "2026-10-28", "kind": "ok", "why": ["a", "s"], "settle": ""},
        "C4": {"note": "2026-10-28", "kind": "ok", "why": ["m"], "settle": ""},
        "C5": {"note": "2026-10-28", "kind": "ok", "why": ["m"], "settle": ""},
        "C6": {"note": "2026-10-28", "kind": "ok", "why": ["m"], "settle": ""},
        "C8": {"note": "2026-10-28", "kind": "ok", "why": ["m"], "settle": ""},
        "C9": {"note": "2026-10-28", "kind": "ok", "why": ["m"], "settle": ""}}}
    assert flags.reading(B["citations"]["C8"], [B["notes"]["N8"]], R2)["kind"] == "ok", "the page still says what the reading says"
    assert (flags.checker_note([B["notes"]["N9"]])["confidence"], flags.checker_note([note[0]])["confidence"]) == (1, 2)
    assert flags.checker_note([{"id": "N", "text": "Validator (m, 2026-10-28): consistent.\nIt speaks of confidence 4/4 further down."}])["confidence"] is None
    made = flags.review_proposals(B, R2)
    assert len(made) == 1 and {k: made[0][k] for k in ("proposal_version", "agent", "action")} == {
        "proposal_version": 1, "agent": "claude", "action": "review"} and sorted(made[0]) == ["action", "agent", "proposal_version", "reasoning", "reviews"]
    assert made[0]["reviews"] == [
        {"citation": "C3", "why": "The record gives an age or a year of birth within three years of the tree’s, as census ages often are; "
                                  "and it gives another spelling, initial or familiar form of the name."},
        {"citation": "C1", "why": "The record uses a married name that the tree already has."}], made[0]["reviews"]
    assert "made on 26 December 2026 by claude from the checker’s own notes; the records themselves were not opened again" in made[0]["reasoning"]
    assert [len(p["reviews"]) for p in flags.review_proposals(B, R2, per_file=1)] == [1, 1]
    assert flags.review_proposals({"citations": {}, "notes": {}}, R2) == []
    for by in (None, "somebody", "validator"):
        try:
            flags.review_proposals(B, dict(R2, by=by))
            raise AssertionError(f"readings signed {by!r} must not become a review")
        except ValueError as e:
            assert "must say who made the readings" in str(e)
    root = os.path.join(work, "proposals")
    try:
        flags.write_reviews(made, root, "2026-12-27")
        raise AssertionError("no inbox: nothing is written anywhere else")
    except OSError:
        pass
    for d in ("inbox", "applied"):
        os.makedirs(os.path.join(root, d))
    open(os.path.join(root, "applied", "2026-12-27-readings-review-01.json"), "w").write("{}")
    paths = flags.write_reviews(made * 2, root, "2026-12-27")
    assert [os.path.basename(p) for p in paths] == ["2026-12-27-readings-review-02.json", "2026-12-27-readings-review-03.json"], paths
    assert json.load(open(paths[0], encoding="utf-8")) == made[0] and not [f for f in os.listdir(os.path.join(root, "inbox")) if f.endswith(".tmp")]

    # the sentences for the ordinary reasons
    assert flags._sentence(["m"]) == "The record uses a married name that the tree already has. It stays marked until Chris has passed it."
    assert flags._sentence(["m", "s"]).startswith("The record uses a married name that the tree already has, and gives another spelling")
    assert flags._sentence(["m", "s", "t"]).count(", ") >= 2 and "; " not in flags._sentence(["m", "s"])
    assert set(flags.WHY) == set("maslpt") and all(not v.endswith(".") and v[0].islower() for v in flags.WHY.values())
    assert list(flags.KINDS)[0] == "open" and list(flags.KINDS)[-1] == "ok", "what needs someone comes first, what needs nobody last"

    # under a fact: the same thing said once, the open question first; a flagged fact with no flagged source says so
    rows = [{"citation": _cit("C1"), "look": flags.reading(_cit("C1"), note, R)},
            {"citation": _cit("C2"), "look": flags.reading(_cit("C2"), [_checker("N2", "2026-10-28", "contradicts")], R)},
            {"citation": _cit("C6"), "look": flags.reading(_cit("C2"), [_checker("N2", "2026-10-28", "contradicts")], R)},
            {"citation": _cit("C7", flagged_=False), "look": None}]
    groups = flags.of_fact({"flags": ["needs-human"], "review": "unreviewed"}, rows)
    assert [(g["kind"], [r["citation"]["id"] for r in g["rows"]]) for g in groups] == [("open", ["C2", "C6"]), ("ok", ["C1"])]
    assert flags.of_fact({"flags": [], "review": "ai"}, rows[3:]) == []
    lone = flags.of_fact({"flags": ["needs-human"], "review": "unreviewed"}, rows[3:])
    assert [(g["kind"], g["rows"]) for g in lone] == [("unsorted", [])] and "none of the sources now attached" in lone[0]["text"]
    assert flags.of_fact({"flags": ["needs-human"], "review": "human"}, rows[3:]) == [], "reviewed by a person: no longer stamped"


def test_the_list_of_flagged_sources_names_only_people_shown_in_full(_work):
    """Belt and braces: the export never ties a published citation to a living person or a child, and if it ever
    did, the list would still not name them."""
    def person(pid, name, status="full", minor=False):
        return {"id": pid, "status": status, "minor": minor, "name": {"display": name, "sort": name}}
    note = _checker("N1", "2026-10-28", "contradicts")
    cits = {"C1": {**_cit("C1"), "cited_by": [{"type": "event", "id": "E1"}, {"type": "person", "id": "I2"}, {"type": "person", "id": "I3"},
                                              {"type": "family", "id": "F1"}]},
            "C2": {**_cit("C2", flagged_=False), "cited_by": [{"type": "person", "id": "I1"}]}}
    site = types.SimpleNamespace(
        citations=cits, people={"I1": person("I1", "Anton Lindqvist"), "I2": person("I2", "Erik Lindqvist", status="living"),
                                "I3": person("I3", "Tove Lindqvist", minor=True), "I4": person("I4", "Ebba Berg"),
                                "I5": person("I5", "Maja Holm", status="living")},
        events={"E1": {"id": "E1", "type": "Birth", "date": {"text": "2 April 1900"}, "participants": [{"person": "I1"}, {"person": "I2"}],
                       "families": [{"family": "F1"}]}},
        families={"F1": {"id": "F1", "father": "I4", "mother": "I5"}})
    site.ladder = lambda ids: [{"citation": cits[i], "source": None, "look": flags.reading(cits[i], [note], None)} for i in ids]
    work_ = flags.worklist(site, {"Birth": "Born"})
    assert (work_["total"], work_["sorted"], work_["people"]) == (1, 0, 2)
    (kind,) = work_["kinds"]
    row = kind["lines"][0]["rows"][0]
    assert kind["kind"] == "open" and [p["id"] for p in row["people"]] == ["I1", "I4"], "the living and the child are not named"
    assert row["what"] == ["Born 2 April 1900", "Name or identity", "Family"] and [r["person"]["id"] for r in kind["people"]] == ["I1", "I4"]
    assert kind["lines"][0]["direct"] is None
    # what is about a direct ancestor of the starting person comes first, the nearest generation first
    site.people.update({"I6": person("I6", "Zelda Young"), "I7": person("I7", "Yngve Young"), "I8": person("I8", "Abel Other"), "I9": person("I9", "Me")})
    site.people["I9"]["parents"] = ["F2"]
    site.people["I6"]["parents"] = ["F3"]
    site.families.update({"F2": {"id": "F2", "father": "I6", "mother": None}, "F3": {"id": "F3", "father": "I7", "mother": None}})
    for cid, who_, verdict in (("C3", "I7", "irrelevant"), ("C4", "I6", "irrelevant"), ("C5", "I8", "irrelevant")):
        cits[cid] = {**_cit(cid), "cited_by": [{"type": "person", "id": who_}]}
    notes_of = {"C1": note, "C3": _checker("N3", "2026-10-28", "irrelevant"), "C4": _checker("N4", "2026-10-28", "unreadable"),
                "C5": _checker("N5", "2026-10-28", "irrelevant")}
    site.ladder = lambda ids: [{"citation": cits[i], "source": None, "look": flags.reading(cits[i], [notes_of.get(i, note)], None)} for i in ids]
    wrong = next(k for k in flags.worklist(site, {"Birth": "Born"}, root="I9")["kinds"] if k["kind"] == "wrong")
    order = [(sorted(p["id"] for r in l["rows"] for p in r["people"]), l["direct"]) for l in wrong["lines"]]
    assert order == [(["I6"], 1), (["I7", "I8"], 2)], order      # her father before her grandfather, whose line a stranger shares
    assert flags.worklist(site, {"Birth": "Born"})["kinds"][0]["lines"][0]["direct"] is None, "with no starting person nothing is marked"


def test_why_a_source_needs_a_look_on_the_pages(work):
    """Site update 25l, on the export test's invented tree: Anton's birth has four flagged sources and one that is
    not; his wife's name has one; and the readings file holds a good reading, a stale one, one that names a living
    relative and one that names a child."""
    try:
        import jinja2, markdown  # noqa: F401
    except ImportError:
        print("    (skipped: jinja2/markdown not installed)")
        return
    SETTLE = "The parish register says Lillby; the tree says Storvik. A second register, or the family, would decide."
    try:
        x = _export_helpers()
        t, h = x.lindqvist()
        person = lambda handle: next(p for p in t.t["people"] if p["handle"] == handle)      # noqa: E731
        obj = lambda table, handle: next(o for o in t.t[table] if o["handle"] == handle)      # noqa: E731
        a_birth = person(h["anton"])["event_ref_list"][0]["ref"]
        a_death = person(h["anton"])["event_ref_list"][1]["ref"]

        def cited(title, page_, when, verdict, on, flag=True, **kw):
            note = t.note(f"Validator (claude-sonnet-5-5, {when}): {verdict}, confidence 2/4, tier record.\nThe page is readable.\nFlags: a remark")
            c = t.citation(t.source(title), page_, notes=[note], on=on, **kw)
            if flag:
                obj("citations", c)["tag_list"].append(t.tag("needs-human"))
            return c
        c_ok = cited("Census of 1930", "sheet 4", "2026-10-28", "consistent", [a_birth], tier="record", confidence=3)
        c_open = cited("Lillby parish registers", "births 1900, no. 12", "2026-10-28", "contradicts", [a_birth], tier="record", confidence=4)
        c_open2 = cited("Lillby parish registers, copy", "births 1900", "2026-10-28", "contradicts", [a_birth], tier="index")
        c_bare = cited("County death index", "1970", "2026-12-22", "partial", [a_birth], tier="index")
        c_stale = cited("Passenger list", "line 9", "2026-12-22", "supports", [a_birth], tier="record")
        c_living = cited("Farm ledger", "p. 3", "2026-10-28", "irrelevant", [a_birth], tier="record")
        c_child = cited("School roll", "p. 8", "2026-10-28", "unreadable", [a_birth], tier="record")
        c_fine = cited("Lake survey", "p. 1", "2026-10-28", "supports", [a_birth, a_death], flag=False, tier="record")
        c_name = cited("Marriage register", "1925, no. 3", "2026-10-28", "consistent", [h["ebba"]], tier="record")
        c_nm = cited("Census of 1940", "sheet 2", "2026-10-28", "consistent", [], tier="record")       # on her name itself
        person(h["ebba"])["primary_name"]["citation_list"].append(c_nm)
        obj("events", a_birth)["tag_list"].append(t.tag("needs-human"))
        # a research note the import left as an event: its source is stamped, the note itself is not
        note_ev = t.event("Research Note", desc="Anton b. 2 Apr 1900 at Lillby; farmed by the lake from 1931")
        person(h["anton"])["event_ref_list"].append({"ref": note_ev, "role": "Primary", "private": False})
        c_rn = cited("Parish book", "p. 40", "2026-10-28", "partial", [note_ev], tier="record")
        ids = {k: None for k in ("ok", "open", "open2", "bare", "stale", "living", "child", "fine", "name")}
        raw = {"ok": c_ok, "open": c_open, "open2": c_open2, "bare": c_bare, "stale": c_stale, "living": c_living, "child": c_child,
               "fine": c_fine, "name": c_name, "nm": c_nm, "rn": c_rn}
        ids = {k: t.gid(v) for k, v in raw.items()}
        readings = {"read": "2026-12-26", "by": "claude", "items": [
            {"id": ids["ok"], "note": "2026-10-28", "kind": "ok", "why": ["m"]},
            {"id": ids["open"], "note": "2026-10-28", "kind": "open", "settle": SETTLE},
            {"id": ids["open2"], "note": "2026-10-28", "kind": "open", "settle": SETTLE},
            {"id": ids["stale"], "note": "2026-10-28", "kind": "fix", "settle": "An older reading, made before the checker looked again in December."},
            {"id": ids["living"], "note": "2026-10-28", "kind": "detail", "settle": "Maja Holm keeps the ledger and says page 3 is the wrong page."},
            {"id": ids["child"], "note": "2026-10-28", "kind": "detail", "settle": "The roll names Nils Lindqvist, so it is the wrong roll for Anton."},
            {"id": ids["fine"], "note": "2026-10-28", "kind": "detail", "settle": "A reading of a source that carries no stamp, which is not shown."},
            {"id": ids["name"], "note": "2026-10-28", "kind": "fix", "settle": "The register calls her Ebba Berg; the tree has the birth name right. Add the date."},
            {"id": ids["nm"], "note": "2026-10-28", "kind": "ok", "why": ["s", "a"]},
            {"id": ids["rn"], "note": "2026-10-28", "kind": "part", "settle": "The book shows the birth only. The farm needs a source of its own, such as the deed."}]}
        rc, B, _text, report, err, out = x.run_export(t, work, extra={"research/flags.json": readings})
    except (AttributeError, TypeError, ValueError, StopIteration, KeyError, IndexError) as e:
        print(f"    (skipped: the export test's helpers have changed: {e!r})")
        return
    assert rc == 0, report[-2000:] + err
    assert {"file": "content/research/flags.json", "id": ids["child"]} in B["meta"]["minor_text"], "the export marks the one reading, by citation"
    anton, ebba, erik, maja = (t.gid(h[k]) for k in ("anton", "ebba", "erik", "maja"))
    cfg = json.load(open(ROOT / "site" / "config.json", encoding="utf-8"))
    cfg.update({"lines": [], "root_person": erik})
    cfg_path = os.path.join(work, "config.json")
    json.dump(cfg, open(cfg_path, "w", encoding="utf-8"))
    site = os.path.join(work, "_site")
    r = subprocess.run([sys.executable, str(ROOT / "site" / "build.py"), "--bundle", os.path.join(out, "data", "bundle.json"),
                        "--media", os.path.join(out, "media"), "--config", cfg_path, "--content", os.path.join(out, "content"),
                        "--out", site, "--today", "2026-12-27"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    log = r.stdout + r.stderr
    assert f"flags {ids['living']}: dropped — names a living person" in log and f"flags {ids['child']}: dropped — names a child under 18" in log

    def page(rel):
        return open(os.path.join(site, rel), encoding="utf-8").read()

    def words(html):
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()

    # under the fact: what needs someone first, the same thing said once with both its sources, the rest by verdict
    ap = page(f"person/{anton}/index.html")
    fact = next(li for li in ap.split('<li class="fact">')[1:] if "Born" in words(li)[:60])
    block = fact[fact.index('<div class="look">'):fact.index("</div>", fact.index('<div class="look">'))]
    said = [(m.group(1), words(m.group(2))) for m in re.finditer(r'<p class="lk k-([a-z]+)">(.*?)</p>', block, re.S)]
    assert [k for k, _ in said] == ["open", "wrong", "wrong", "part", "unsorted", "ok"], said
    assert "Why it needs a look" in words(block)
    assert said[0][1].startswith("An open question. " + SETTLE) and said[0][1].endswith("Sources: Lillby parish registers Lillby parish registers, copy"), said[0]
    assert block.count(f'href="/citation/{ids["open"]}/#look"') == 1 and block.count(f'href="/citation/{ids["open2"]}/#look"') == 1
    assert "The wrong record is attached. The record attached does not seem to show this person" in said[1][1] and "Farm ledger" in said[1][1]
    assert "The image could not be read" in said[2][1] and "School roll" in said[2][1]
    assert "The source covers only part. The record supports part of this fact." in said[3][1]
    assert said[4][1].startswith("Not sorted yet. The record agrees with the fact") and "Passenger list" in said[4][1], "a newer note retires the reading"
    assert said[5][1].startswith("Nothing more to find. The record uses a married name that the tree already has. It stays marked")
    assert "Lake survey" not in words(block), "a source with no stamp is not in the block"
    # the evidence ladder inside the fact does not say it all again; a ladder that stands alone does
    ladder_part = fact[fact.index('<details class="ev">'):fact.index("</details>")]
    assert block.count('<p class="lk ') == 6 and 'class="lk ' not in ladder_part and "Census of 1930" in ladder_part and "An older reading" not in ap
    # a research note with a stamped source: the reason under the note, once, and not as if the note were stamped
    rn = next(d for d in ap.split('<div class="note">')[1:] if "farmed by the lake from 1931" in d)
    rn = rn[:rn.index("</details>")]
    assert "A source here needs a look" in words(rn) and "Why it needs a look" not in words(rn)
    assert "The source covers only part. The book shows the birth only. The farm needs a source of its own, such as the deed. Source: Parish book" in words(rn)
    assert ap.count("The book shows the birth only.") == 1 and f'href="/citation/{ids["rn"]}/#look"' in rn
    ep = page(f"person/{ebba}/index.html")
    other = next(li for li in ep.split('<li class="fact">')[1:] if "Born" in words(li)[:60])
    assert 'class="look"' not in other and 'class="lk ' not in other, "a fact with nothing stamped says nothing"
    assert "This person · 1 source · 1 needs a look" in words(ep) and "Name · 1 source · 1 needs a look" in words(ep)
    assert "The record gives another spelling, initial or familiar form of the name; and it gives an age" in words(ep)
    assert re.search(r'<p class="lk k-fix"><b class="lkk">The tree needs correcting\.</b> The register calls her Ebba Berg', ep)
    # nothing a dropped reading said is anywhere on the site, and no child's name
    whole = ""
    for dirpath, _dirs, files in os.walk(site):
        for fn in files:
            if fn.endswith((".html", ".json", ".xml", ".txt", ".js")):
                whole += open(os.path.join(dirpath, fn), encoding="utf-8").read()
    for gone in ("keeps the ledger", "wrong roll for Anton", "Nils Lindqvist", "carries no stamp", "An older reading"):
        assert gone not in whole, gone
    # the living: no block, on any of their pages
    for k in ("erik", "maja", "ingrid", "sara", "saga"):
        lp = page(f"person/{t.gid(h[k])}/index.html")
        assert 'class="look"' not in lp and 'class="lk ' not in lp and "needs a look" not in words(lp), k

    # the source's own page
    cp = page(f"citation/{ids['open']}/index.html")
    sec = cp[cp.index('<section class="lookcard" id="look">'):].split("</section>")[0]
    assert "Why it needs a look" in sec and SETTLE in words(sec) and "This sorts what the checker wrote on 28 October 2026" in words(sec)
    assert 'href="#reasoning"' in sec and 'id="reasoning"' in cp
    assert "The stamp comes off when Chris approves a note that says why it can, and that note then stays with the source." in words(sec)
    sp = page(f"citation/{ids['stale']}/index.html")
    assert "Nobody has sorted the checker’s remark yet" in words(sp) and "An older reading" not in sp
    assert 'id="look"' not in page(f"citation/{ids['fine']}/index.html")

    # the list on the health page: every stamped source once, by what would settle it
    hp = page("research/health/index.html")
    sec = hp[hp.index('id="flagged"'):hp.index('id="coverage"')]
    assert "10 sources carry a needs a look stamp, and they are about 2 people." in words(sec) and "6 of them have been read and sorted" in words(sec)
    assert "most recently on 26 December 2026" in words(sec) and "Sorting clears nothing" in words(sec)
    got = [(m.group(1), int(m.group(2)), m.group(3)) for m in re.finditer(r'<details class="chk wk k-([a-z]+)" id="look-[a-z]+">\s*<summary><span class="chkn">(\d+)</span> <span class="chkt">([^<]+)</span>', sec)]
    assert got == [("open", 2, "An open question"), ("fix", 1, "The tree needs correcting"), ("wrong", 2, "The wrong record is attached"),
                   ("part", 2, "The source covers only part"), ("unsorted", 1, "Not sorted yet"), ("ok", 2, "Nothing more to find")], got
    opened = sec[sec.index('id="look-open"'):].split("</details>")[0]
    assert opened.count("<li>") == 1 and SETTLE in words(opened), "two sources with the same thing to settle are one line"
    assert f'href="/citation/{ids["open"]}/#look"' in opened and f'href="/citation/{ids["open2"]}/#look"' in opened
    assert f'href="/person/{anton}/"' in opened and f'href="/person/{erik}/"' not in sec and f'href="/person/{maja}/"' not in sec
    assert '<span class="chkl">direct line</span>' in opened and "come first, the nearest generation first" in words(opened), "Anton is the starting person's father"
    fixed = sec[sec.index('id="look-fix"'):].split("</details>")[0]
    assert f'href="/person/{ebba}/"' in fixed and "Ebba Berg" in words(fixed)
    passed = sec[sec.index('id="look-ok"'):].split("</details>")[0]
    assert f'href="/person/{anton}/"' in passed and f'href="/person/{ebba}/"' in passed and words(passed).count("1 source") == 2
    assert "married name" not in words(passed).replace("a married name, a census age", ""), "who they are about, not line by line"
    assert 'id="look-people"' in sec


def test_the_checkers_own_account_and_a_closed_flag_on_the_pages(work):
    """Site update 25m, on the export test's invented tree. Anton's birth has two flagged sources: for one the
    checker's note says what kind the flag is and what would settle it; the other it has read again and found in
    order. A third had its flag closed with a reason, which stays on its page as a note."""
    try:
        import jinja2, markdown  # noqa: F401
    except ImportError:
        print("    (skipped: jinja2/markdown not installed)")
        return
    SETTLE = "The register gives 2 April 1901. Correct the year of birth in the tree."
    CLOSED = "Flag closed (2026-12-27, approved by Chris): The index lists him under a shortened first name. Proposed by karel in 2026-12-27-review-01."
    try:
        x = _export_helpers()
        t, h = x.lindqvist()
        person = lambda handle: next(p for p in t.t["people"] if p["handle"] == handle)      # noqa: E731
        obj = lambda table, handle: next(o for o in t.t[table] if o["handle"] == handle)      # noqa: E731
        a_birth = person(h["anton"])["event_ref_list"][0]["ref"]
        head = lambda when, verdict: f"Validator (claude-sonnet-5-6, {when}): {verdict}, confidence 3/4, tier record.\nThe page is readable."  # noqa: E731
        old = t.note(head("2026-10-28", "consistent") + "\nFlags: a remark")
        c_own = t.citation(t.source("Storvik birth register"), "1900, no. 4", tier="record", confidence=4, on=[a_birth], notes=[
            t.note(head("2026-12-27", "contradicts") + "\nFlags: born 1901 in the register; 1900 in the tree\nKind: fix\nTo settle: " + SETTLE)])
        c_again = t.citation(t.source("Gravestone survey"), "row 3", tier="record", confidence=3, on=[a_birth], notes=[
            old, t.note(head("2026-12-27", "supports") + "\nOrdinary: the stone gives the year only\nLimits: a year, not a day")])
        c_closed = t.citation(t.source("Birth index"), "1900", tier="index", confidence=2, on=[a_birth], notes=[
            t.note(head("2026-10-28", "consistent") + "\nFlags: first name shortened"), t.note(CLOSED)])
        for c in (c_own, c_again):
            obj("citations", c)["tag_list"].append(t.tag("needs-human"))
        obj("citations", c_closed)["tag_list"].append(t.tag("ai-validated"))
        obj("events", a_birth)["tag_list"].append(t.tag("needs-human"))
        ids = {"own": t.gid(c_own), "again": t.gid(c_again), "closed": t.gid(c_closed)}
        readings = {"read": "2026-12-26", "by": "claude", "items": [
            {"id": ids["again"], "note": "2026-10-28", "kind": "open", "settle": "A reading of the October note, which the December note retires."}]}
        rc, B, _text, report, err, out = x.run_export(t, work, extra={"research/flags.json": readings})
    except (AttributeError, TypeError, ValueError, StopIteration, KeyError, IndexError) as e:
        print(f"    (skipped: the export test's helpers have changed: {e!r})")
        return
    assert rc == 0, report[-2000:] + err
    anton, erik = t.gid(h["anton"]), t.gid(h["erik"])
    cfg = json.load(open(ROOT / "site" / "config.json", encoding="utf-8"))
    cfg.update({"lines": [], "root_person": erik})
    cfg_path = os.path.join(work, "config.json")
    json.dump(cfg, open(cfg_path, "w", encoding="utf-8"))
    site = os.path.join(work, "_site")
    r = subprocess.run([sys.executable, str(ROOT / "site" / "build.py"), "--bundle", os.path.join(out, "data", "bundle.json"),
                        "--media", os.path.join(out, "media"), "--config", cfg_path, "--content", os.path.join(out, "content"),
                        "--out", site, "--today", "2026-12-28"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr

    def page(rel):
        return open(os.path.join(site, rel), encoding="utf-8").read()

    def words(html):
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()

    ap = page(f"person/{anton}/index.html")
    fact = next(li for li in ap.split('<li class="fact">')[1:] if "Born" in words(li)[:60])
    block = fact[fact.index('<div class="look">'):fact.index("</div>", fact.index('<div class="look">'))]
    said = [(m.group(1), words(m.group(2))) for m in re.finditer(r'<p class="lk k-([a-z]+)">(.*?)</p>', block, re.S)]
    assert [k for k, _ in said] == ["fix", "ok"], said
    assert said[0][1] == "The tree needs correcting. " + SETTLE + " Source: Storvik birth register", said[0]
    assert said[1][1] == ("Nothing more to find. The checker read this record again on 27 December 2026 and has no remark left. "
                          "It stays marked until Chris has passed it. Source: Gravestone survey"), said[1]
    assert "A reading of the October note" not in ap and "Birth index" not in words(block), "a retired reading and a closed flag say nothing here"
    # the source's own page: whose account it is, and how the stamp comes off
    cp = page(f"citation/{ids['own']}/index.html")
    sec = cp[cp.index('<section class="lookcard" id="look">'):].split("</section>")[0]
    assert SETTLE in words(sec) and "This is the checker’s own account, from its note of 27 December 2026" in words(sec) and 'href="#reasoning"' in sec
    assert "The stamp comes off when Chris approves a note that says why it can" in words(sec) and "Nobody has sorted" not in words(sec)
    # a closed flag: no card, the stamp of a checked source, and the reason among its notes for anyone to read
    dp = page(f"citation/{ids['closed']}/index.html")
    assert 'id="look"' not in dp and re.search(r'class="stamp ai"[^>]*>AI-checked<', dp) and "needs a look" not in words(dp)
    assert "Flag closed (2026-12-27, approved by Chris): The index lists him under a shortened first name." in words(dp)
    # the list on the checks page: both counted as sorted, the closed one not listed at all
    hp = page("research/health/index.html")
    sec = hp[hp.index('id="flagged"'):hp.index('id="coverage"')]
    assert "2 sources carry a needs a look stamp, and they are about 1 person." in words(sec) and "Each has been read and sorted" in words(sec)
    assert "A stamp comes off when Chris approves a note that says why it can, and that note then stays with the source." in words(sec)
    assert f'/citation/{ids["closed"]}/' not in sec and f'href="/citation/{ids["own"]}/#look"' in sec
    # a closing note is not research done on a day: it does not make a question look worked on
    assert sitedata.research_note({"type": "Research", "text": CLOSED}) is None
    assert sitedata.research_note({"type": "Research", "text": "2026-12-27 (karel): Read the register."}) is not None


def _tour(third="Then open People."):
    """A tour of two parts in invented words, the way site/tour.json holds the real one."""
    return {"title": "Site overview", "made": "2026-01-02", "seconds": 20.0, "width": 780, "height": 1688, "parts": [
        {"title": "Find someone", "links": [["/people/", "People, A to Z"], ["/line/nowhere/", "A line this site does not have"]],
         "lines": [{"t": 0.5, "en": "Start with a name.", "cs": "Začněte jménem."}, {"t": 4.0, "en": "Type it --> then tap.", "cs": "Napište je."}]},
        {"title": "A person's page", "links": [["/about/", "How this site works"]],
         "lines": [{"t": 9.25, "en": third, "cs": "Pak otevřete People."}]}]}


def test_about_counts_the_words_and_each_image_once(work):
    """About's counts of what has been written down and filed: a transcription's words; a researcher's dated note
    without its date and name; never the checker's notes or a rating; and an image file once, however many times
    the research database has it attached."""
    assert sitedata.note_words({"text": " one  two\nthree "}) == 3 and sitedata.note_words(None) == 0
    assert sitedata.note_words({"text": "2026-12-01 (karel): six seven eight"}, dated=True) == 3
    assert sitedata.note_words({"text": "2026-12-01 six seven"}, dated=True) == 2 and sitedata.note_words({"text": "no date here"}, dated=True) == 3
    try:
        import jinja2, markdown  # noqa: F401
    except ImportError:
        print("    (skipped: jinja2/markdown not installed)")
        return
    try:
        x = _export_helpers()
        t, h = x.lindqvist()
        rc, B, _text, report, err, out = x.run_export(t, work)
    except (AttributeError, TypeError, ValueError) as e:
        print(f"    (skipped: the export test's helpers have changed: {e})")
        return
    assert rc == 0, report[-2000:] + err
    cfg = json.load(open(ROOT / "site" / "config.json", encoding="utf-8"))
    cfg.update({"lines": [], "root_person": t.gid(h["erik"]), "researchers": ["karel"]})
    cfg_path = os.path.join(work, "config.json")
    json.dump(cfg, open(cfg_path, "w", encoding="utf-8"))

    def about(bundle, name):
        path = os.path.join(work, name + ".json")
        json.dump(bundle, open(path, "w", encoding="utf-8"))
        site = os.path.join(work, name)
        r = subprocess.run([sys.executable, str(ROOT / "site" / "build.py"), "--bundle", path, "--media", os.path.join(out, "media"),
                            "--config", cfg_path, "--content", os.path.join(out, "content"), "--out", site], capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
        rows = {}
        for rel in ("about/index.html", "records/index.html"):
            page = open(os.path.join(site, rel), encoding="utf-8").read()
            rows[rel] = {k: re.sub(r"\s+", " ", v).strip() for k, v in re.findall(r"<div><dt>([^<]+)</dt><dd>(.*?)</dd></div>", page, re.S)}
        assert rows["about/index.html"].get("Images") == rows["records/index.html"].get("Images"), rows
        return rows["about/index.html"]

    def number(row, what=r"([\d,]+)"):
        return int(re.search(what, row).group(1).replace(",", "")) if row else 0

    B = json.load(open(os.path.join(out, "data", "bundle.json"), encoding="utf-8"))
    before = about(B, "before")
    was = {"t": number(before.get("Transcriptions")), "tw": number(before.get("Transcriptions"), r"— ([\d,]+) words"),
           "r": number(before.get("Research notes")), "rw": number(before.get("Research notes"), r"— ([\d,]+) words"), "i": number(before.get("Images"))}

    def note(nid, kind, text):
        return {"id": nid, "handle": "h" + nid, "type": kind, "text": text, "html": "", "preformatted": False, "attached_to": [], "tags": [], "flags": [],
                "review": None, "provenance": None, "change": 0}

    def image(mid, checksum):
        return {"id": mid, "handle": "h" + mid, "access": "login", "checksum": checksum, "mime": "image/jpeg", "desc": "", "date": None, "attached_to": [],
                "citations": [], "notes": [], "attributes": [], "flags": [], "provenance": None, "private_url": ""}

    B["notes"].update({
        "N9001": note("N9001", "Transcript", "one two three four five six seven"),                                   # 7 words
        "N9002": note("N9002", "Research", "2026-12-01 (karel): read the register, page by page"),               # 6 of its own
        "N9003": note("N9003", "Research", "Validator (some model, 2026-12-01): supports the claim in full"),     # the checker: not counted
        "N9004": note("N9004", "Research", "2026-12-02 (karel): rated record, 3 (high). Fits the register."),     # a rating: not counted
        "N9005": note("N9005", "Research", "2026-12-03 (someone): signed by nobody on the list"),                 # not a researcher here
        "N9006": note("N9006", "Person Note", "2026-12-04 (karel): a person note is not a research note"),
    })
    B["media"].update({"O9001": image("O9001", "same-file"), "O9002": image("O9002", "same-file"), "O9003": image("O9003", "other-file")})
    after = about(B, "after")
    assert number(after["Transcriptions"]) == was["t"] + 1 and number(after["Transcriptions"], r"— ([\d,]+) words") == was["tw"] + 7, (before, after)
    assert number(after["Research notes"]) == was["r"] + 1 and number(after["Research notes"], r"— ([\d,]+) words") == was["rw"] + 6, (before, after)
    assert number(after["Images"]) == was["i"] + 2, (before, after)                    # three records in the database, two files
    public = number(before.get("Images"), r"— (\d+) public")
    assert after["Images"] == f"{was['i'] + 2} — {public} public, {was['i'] + 2 - public} behind the family login", (before, after)
    big = dict(B, notes=dict(B["notes"], N9007=note("N9007", "Transcript", " ".join(["word"] * 1500))))
    assert re.search(r"— \d,\d{3} words", about(big, "big")["Transcriptions"]), "a large count is printed with a comma"


def test_how_to_use_this_site(work):
    """The video overview ("Start here"): its words and its captions, nothing about a living relative, a video only
    when there is one, and the page, the button and the Menu entry there together or not at all. The button has two
    names, "Start here" for a newcomer and "Site overview" once the browser has opened the page; both are in the
    link, and the word "film" is nowhere a visitor reads."""
    said = []
    view = sitedata.tour_view(_tour(), True, names_living=lambda t: "maja lindqvist" in t.lower(), warn=said.append)
    assert view and view["film"] and not said, said
    assert [(p["n"], p["title"], p["clock"]) for p in view["parts"]] == [(1, "Find someone", "0:00"), (2, "A person's page", "0:09")]
    assert view["parts"][0]["text"] == "Start with a name. Type it --> then tap." and view["has_cs"] and view["length"] == "a minute"
    assert sitedata.tour_view(dict(_tour(), seconds=324.5), True)["length"] == "five minutes"
    # the words under the button's two names: a newcomer's "Start here", and "Site overview" afterwards
    assert (view["blurb"], view["blurb_seen"]) == ("a one-minute video overview", "about a minute")
    five = sitedata.tour_view(dict(_tour(), seconds=311.3), True)
    assert (five["blurb"], five["blurb_seen"]) == ("a five-minute video overview", "about 5 minutes")
    assert sitedata.tour_view(dict(_tour(), seconds=480), True)["blurb"] == "an eight-minute video overview"
    vtt = sitedata.tour_vtt(view, "en").split("\n")
    assert vtt[0] == "WEBVTT" and vtt[2:5] == ["1", "00:00:00.500 --> 00:00:03.950", "Start with a name."], vtt[:6]
    assert "Type it → then tap." in vtt and "00:00:09.250 --> 00:00:18.250" in vtt, "an arrow would end the caption; no caption stays past nine seconds"
    assert "Začněte jménem." in sitedata.tour_vtt(view, "cs")
    # no film without a file, and none when the times do not run forward: the words are still a guide
    no_file = sitedata.tour_view(_tour(), False, warn=said.append)
    assert no_file and not no_file["film"] and no_file["parts"][0]["clock"] == "" and not said
    assert (no_file["blurb"], no_file["blurb_seen"]) == ("a short guide", "a short guide"), "no video is promised where there is none"
    back = _tour()
    back["parts"][1]["lines"][0]["t"] = 3.0
    assert not sitedata.tour_view(back, True, warn=said.append)["film"] and "no usable times" in said.pop()
    untimed = _tour()
    for part in untimed["parts"]:
        for ln in part["lines"]:
            del ln["t"]
    assert not sitedata.tour_view(untimed, True, warn=said.append)["film"] and said.pop()
    # a line that names a living relative, in either language: the whole tour is left out
    for lang in ("en", "cs"):
        named = _tour()
        named["parts"][1]["lines"][0][lang] = "Then open Maja Lindqvist."
        assert sitedata.tour_view(named, True, names_living=lambda t: "maja lindqvist" in t.lower(), warn=said.append) is None
        assert "names a living relative" in said.pop()
    assert sitedata.tour_view({"parts": []}, True) is None and sitedata.tour_view({"parts": [{"title": "", "lines": []}]}, True, warn=said.append) is None

    # the pages
    try:
        import jinja2, markdown  # noqa: F401
    except ImportError:
        print("    (skipped: jinja2/markdown not installed)")
        return
    try:
        x = _export_helpers()
        t, h = x.lindqvist()
        rc, B, _text, report, err, out = x.run_export(t, work)
    except (AttributeError, TypeError, ValueError) as e:
        print(f"    (skipped: the export test's helpers have changed: {e})")
        return
    assert rc == 0, report[-2000:] + err
    cfg = json.load(open(ROOT / "site" / "config.json", encoding="utf-8"))
    cfg.update({"lines": [], "root_person": t.gid(h["erik"])})
    cfg_path = os.path.join(work, "config.json")
    json.dump(cfg, open(cfg_path, "w", encoding="utf-8"))
    living = next(p["name"]["display"] for p in B["people"].values() if p["status"] == "living" and not p.get("minor"))
    film_there = os.path.exists(ROOT / "site" / "static" / "video" / "tour.mp4")

    def built(name, tour):
        site, tour_path = os.path.join(work, name), os.path.join(work, name + ".json")
        json.dump(tour, open(tour_path, "w", encoding="utf-8"))
        r = subprocess.run([sys.executable, str(ROOT / "site" / "build.py"), "--bundle", os.path.join(out, "data", "bundle.json"),
                            "--media", os.path.join(out, "media"), "--config", cfg_path, "--content", os.path.join(out, "content"),
                            "--out", site, "--tour", tour_path], capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
        return site, r.stdout + r.stderr

    def words(html):
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()

    site, _said = built("with", _tour())
    page = open(os.path.join(site, "how-to", "index.html"), encoding="utf-8").read()
    body = page[page.index("<main"):page.index("</main>")]
    assert re.findall(r'<li id="part-(\d+)"', body) == ["1", "2"] and "Start with a name. Type it --&gt; then tap." in body
    assert 'href="/people/">People, A to Z</a>' in body and "/line/nowhere/" not in body, "a part links only to pages this build made"
    home = open(os.path.join(site, "index.html"), encoding="utf-8").read()
    assert home.count('class="btn-how" href="/how-to/"') == 1, "the button on the home page"
    btn = home[home.index('class="btn-how"'):home.index("</a>", home.index('class="btn-how"'))]
    assert btn.count("<b>Start here</b>") == 1 and btn.count("<b>Site overview</b>") == 1, "both names are in the one link"
    assert btn.index('class="how-new"') < btn.index("Start here") < btn.index('class="how-seen"') < btn.index("Site overview")
    css = (ROOT / "site" / "static" / "pages.css").read_text(encoding="utf-8")
    assert '.how-seen, :root[data-tour="seen"] .how-new' in css and "{ display: none; }" in css[css.index('.how-seen, :root[data-tour="seen"] .how-new'):][:160], \
        "one name is shown: “Start here” until the page's head finds the device has opened the overview"
    js = (ROOT / "site" / "static" / "site.js").read_text(encoding="utf-8")
    assert "if (document.querySelector('article.howto')) { try { localStorage.setItem('fk-tour', '1'); }" in js, "opening the page is what is remembered"
    assert "window.addEventListener('pageshow', seenTour)" in js, "a page brought back by the Back button is told too"
    for rel in ("index.html", "people/index.html", "about/index.html", "how-to/index.html"):
        html = open(os.path.join(site, rel), encoding="utf-8").read()
        head = html[html.index('<header class="top">'):html.index("</header>")]
        assert head.count('class="menu-how" href="/how-to/"') == 1 and head.index('class="menu-how"') < head.index('<nav class="menu-list"'), \
            f"{rel}: the Menu opens with the way in, above its list"
        assert ('class="menu-how" href="/how-to/" aria-current="page"' in head) == (rel == "how-to/index.html"), rel
        entry = head[head.index('class="menu-how"'):head.index('<nav class="menu-list"')]
        assert entry.count(">Start here<") == 1 and entry.count(">Site overview<") == 1, f"{rel}: the Menu entry has both names"
        first = html[:html.index("<body")]
        assert "localStorage.getItem('fk-tour')" in first and "setAttribute('data-tour','seen')" in first, f"{rel}: the name is chosen before the page is drawn"
        assert "film" not in words(html[html.index("<body"):]).lower() and "How to use this site" not in html, f"{rel}: the old name and the word “film” are gone"
    assert "<loc>https://family.konecny.net/how-to/</loc>" in open(os.path.join(site, "sitemap.xml"), encoding="utf-8").read()
    if film_there:
        assert body.count('<video id="tour"') == 1 and 'src="/how-to/tour.en.vtt" default' in body and 'srclang="cs"' in body
        assert re.findall(r'data-seek="([\d.]+)"', body) == ["0.50", "9.25"], "each part starts the film where its words start"
        for lang, first in (("en", "Start with a name."), ("cs", "Začněte jménem.")):
            vtt = open(os.path.join(site, "how-to", f"tour.{lang}.vtt"), encoding="utf-8").read()
            assert vtt.startswith("WEBVTT\n") and first in vtt and vtt.count(" --> ") == 3
        assert "Start here a one-minute video overview" in words(home) and "Site overview about a minute" in words(home)
        assert "<h1>Site overview</h1>" in body and "About the video" in body and '/static/video/tour.mp4?v=' in body and "/static/film/" not in page
        assert '<p class="resume" id="tour-resume" hidden>' in body, "the offer to carry on is there, and hidden until the script has a place to offer"
        # one tap opens the video and starts it. A phone plays sound only for a tap on the page that holds the video, so every
        # page carries what the player needs, and the script asks it to play in the tap itself, waiting for nothing first.
        for rel in ("index.html", "people/index.html", "about/index.html", "how-to/index.html", "cs/index.html"):
            html = open(os.path.join(site, rel), encoding="utf-8").read()
            entry = re.search(r'<a class="menu-how"[^>]*>', html).group(0)
            assert re.search(r' data-film="/static/video/tour\.mp4\?v=\w+" data-poster="/static/video/tour\.jpg\?v=\w+" data-size="\d+x\d+" data-len="[^"]+" data-cs>', entry), f"{rel}: {entry}"
        player = js[js.index("var openPlayer = function (address, waits) {"):js.index("window.fkTour = function (address) {")]
        assert player.index("d.showModal();") < player.index("v.src = way.getAttribute('data-film');") < player.index("if (!waits) { play(v); once(); }")
        assert not re.search(r"\bfetch\(|\bthen\(|await ", player), "nothing is waited for between the tap and the sound"
        assert "if (!d.showModal) return false;" in player and "e.metaKey || e.ctrlKey" in js[js.index("window.fkTour = function"):], \
            "an old browser, or a new tab asked for: the link is a link"
        search = (ROOT / "site" / "static" / "search.js").read_text(encoding="utf-8")
        assert "window.fkTour && window.fkTour(a.getAttribute('href'))" in search, "from the search box too"
        # the page's own address is the link people are sent: it opens the player too, under one button, because nobody has
        # tapped yet and a browser gives no sound until somebody does. The way to the words does not; nor does the Back button.
        waits = player[player.index("if (waits) {"):player.index("document.body.appendChild(d);")]
        assert "'Play the video'" in waits and "'Přehrát video'" in waits and "start.addEventListener('click', function () { play(v);" in waits, "the tap itself plays it"
        assert "v.addEventListener('play', function () { start.remove(); v.controls = true; });" in waits and "muted" not in player, "never started without its sound"
        assert "if (here && /^(#cs)?$/.test(location.hash) && !(came && came.type === 'back_forward')) openPlayer(" in js
        assert body.count('id="words"') == 1 and body.index('id="words"') < body.index('id="part-1"') and "'/how-to/#words'" in player and "'/how-to/?cs#words'" in player
        assert "captions(v, isCzech(address) ? 'cs' : 'en');" in player, "captions are turned on by name: “default” alone does not show them in every browser"
    else:
        assert "data-film" not in home, "no player where there is no video"
        assert "<video" not in body and "video" not in words(body).lower() and not os.path.exists(os.path.join(site, "how-to", "tour.en.vtt"))
        assert "video" not in words(home[home.index('class="how-cta"'):home.index('class="how-cta"') + 600]).lower(), "no video is promised where there is none"

    site, said2 = built("named", _tour(f"Then open {living}."))
    assert "names a living relative" in said2, said2[-600:]
    assert not os.path.exists(os.path.join(site, "how-to")), "the page is not made"
    for rel in ("index.html", "people/index.html", "about/index.html"):
        html = open(os.path.join(site, rel), encoding="utf-8").read()
        assert "/how-to/" not in html and living not in words(html[html.index('<header class="top">'):html.index("</header>")]), f"{rel}: nor the button, nor the Menu entry"
    assert "/how-to/" not in open(os.path.join(site, "sitemap.xml"), encoding="utf-8").read()
    # the real words: thirteen parts, each caption in both languages, and the script and the file say the same
    real = json.load(open(ROOT / "site" / "tour.json", encoding="utf-8"))
    assert len(real["parts"]) == 13 and all(ln.get("en") and ln.get("cs") for part in real["parts"] for ln in part["lines"])
    sys.path.insert(0, str(ROOT / "tools" / "film"))
    try:
        import script as tour_script
    finally:
        sys.path.pop(0)
    assert [(part["title"], [ln["en"] for ln in part["lines"]]) for part in real["parts"]] == [(ttl, [en for en, _cs in lines]) for ttl, _links, lines in tour_script.PARTS], \
        "site/tour.json is written from tools/film/script.py (make_tour.py): change the script, not the file"



def _built_site(work, name, cfg_over=None, tour=None):
    """The invented tree's site, built with the real config changed by cfg_over: (folder, what the build said)."""
    x = _export_helpers()
    t, h = x.lindqvist()
    rc, _B, _text, report, err, out = x.run_export(t, os.path.join(work, name + "-export"))
    assert rc == 0, report[-2000:] + err
    cfg = json.load(open(ROOT / "site" / "config.json", encoding="utf-8"))
    cfg.update({"lines": [], "root_person": t.gid(h["erik"])})
    cfg.update(cfg_over or {})
    cfg_path, site = os.path.join(work, name + ".config.json"), os.path.join(work, name)
    json.dump(cfg, open(cfg_path, "w", encoding="utf-8"))
    cmd = [sys.executable, str(ROOT / "site" / "build.py"), "--bundle", os.path.join(out, "data", "bundle.json"), "--media", os.path.join(out, "media"),
           "--config", cfg_path, "--content", os.path.join(out, "content"), "--out", site]
    if tour is not None:
        tour_path = os.path.join(work, name + ".tour.json")
        json.dump(tour, open(tour_path, "w", encoding="utf-8"))
        cmd += ["--tour", tour_path]
    r = subprocess.run(cmd, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    return site, r.stdout + r.stderr


def test_visits_are_counted_once_and_can_be_switched_off(work):
    """The visit counter (site update 25y): Cloudflare's script, last in every page but those that only forward, with
    "spa": false; the only thing any page loads from another host; About and the Czech welcome say so; and all of it
    hangs on one line of the config."""
    try:
        import jinja2, markdown  # noqa: F401
    except ImportError:
        print("    (skipped: jinja2/markdown not installed)")
        return
    try:
        site, _out = _built_site(work, "counted", {"cloudflare_analytics": "0123abcd"})
        quiet, _out = _built_site(work, "uncounted", {"cloudflare_analytics": ""})
    except (AttributeError, TypeError, ValueError) as e:
        print(f"    (skipped: the export test's helpers have changed: {e})")
        return
    snippet = """<script type="module" src="https://static.cloudflareinsights.com/beacon.min.js" data-cf-beacon='{"token": "0123abcd", "spa": false}'></script>"""
    seen = forwards = 0
    for base, _dirs, names in os.walk(site):
        for n in (n for n in names if n.endswith(".html")):
            path = os.path.join(base, n)
            html = open(path, encoding="utf-8").read()
            rel = os.path.relpath(path, site)
            outside = re.findall(r'<(?:script|img|iframe|source|video|audio)\b[^>]*?\bsrc="(?:https?:)?//([^/"]+)', html) + \
                re.findall(r'<link\b[^>]*?\brel="(?:stylesheet|preload|icon|preconnect|apple-touch-icon)"[^>]*?\bhref="(?:https?:)?//([^/"]+)', html)
            if 'http-equiv="refresh"' in html:
                assert not outside, f"{rel}: a page that only forwards is not a visit"
                forwards += 1
                continue
            assert html.count(snippet) == 1 and outside == ["static.cloudflareinsights.com"], f"{rel}: {outside}"
            assert re.fullmatch(r"<!-- End Cloudflare Web Analytics -->\s*</body>\s*</html>\s*", html[html.index(snippet) + len(snippet):]), f"{rel}: the counter comes last"
            seen += 1
    assert seen > 20 and forwards >= 1, (seen, forwards)
    about, cs = (open(os.path.join(site, rel, "index.html"), encoding="utf-8").read() for rel in ("about", "cs"))
    assert '<h2 id="visits">How visits are counted</h2>' in about and "It sets no cookies, and what you type in a search box is not sent." in about and "Návštěvy počítá služba Cloudflare Web Analytics" in cs
    for base, _dirs, names in os.walk(quiet):
        for n in (n for n in names if n.endswith(".html")):
            html = open(os.path.join(base, n), encoding="utf-8").read()
            assert "cloudflare" not in html.lower() and 'id="visits"' not in html, f"{n}: switched off, nothing of it is left"
    real = json.load(open(ROOT / "site" / "config.json", encoding="utf-8")).get("cloudflare_analytics", "")
    assert real == "" or re.fullmatch(r"[0-9a-f]{32}", real), "the site's own token"


def test_the_type_is_konec_or_classic(work):
    """The type (site update 25s): "type" in site/config.json sets the pages in Konec, Chris Konecny's own typefaces,
    or in the classic pair, and nothing else has to change. The font files are the ones their record describes; the
    stylesheet's rules are written from that record; figures are proportional in text and stand in columns only
    where a rule asks; and the build says when a page prints a character the type has no drawing for."""
    static = str(ROOT / "site" / "static")
    said = []
    konec = sitedata.type_view({"type": "konec"}, static, warn=said.append)
    assert konec["key"] == "konec" and not said, said
    man = json.load(open(ROOT / "site" / "static" / "fonts" / "konec" / "konec.json", encoding="utf-8"))
    assert konec["preload"] == man["preload"] and len(man["preload"]) == 3 and all(re.fullmatch(r"/static/fonts/konec/[\w-]+\.woff2\?v=[0-9a-f]{8}", u) for u in man["preload"])
    assert {ord(c) for c in "Konečný Štěpán ďťň „“ ‚‘ † ½ → 1893"} <= konec["chars"]
    absent = [c for c in "☃☂♞Жα" if ord(c) not in konec["chars"]]              # three signs the type has no drawing for, whichever version it is
    assert len(absent) >= 3, "the test needs three characters Konec lacks; it has gained these"
    a, b, c = absent[:3]
    assert konec["credit"]["copyright"].startswith("Copyright ") and "All rights reserved" in konec["credit"]["copyright"] and konec["credit"]["designer"]
    assert sitedata.type_view({}, static)["key"] == "classic" and sitedata.type_view({"type": "classic"}, static)["chars"] is None
    assert sitedata.type_view({"type": "konec"}, os.path.join(work, "nowhere"), warn=said.append)["key"] == "classic" and "cannot be read" in said.pop(), \
        "Konec without its files: the classic type, and the build says why"
    # what a page prints, as against what is in its markup, its scripts and its data
    page = f'<p title="{c}">Dvořák {a} &#x{ord(b):X};</p><script>var x = "{c}";</script><!-- {c} --><style>a::before {{ content: "{c}"; }}</style>'
    assert sitedata.page_chars(page, konec["chars"]) == {a, b}
    assert sitedata.page_chars("<p>Konečný, 1893 → 1913</p>", konec["chars"]) == set()
    # the files, their record and the stylesheet agree (the tool that installs a version of the type checks the same)
    spec = importlib.util.spec_from_file_location("type_update", ROOT / "tools" / "type_update.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    assert tool.check(str(ROOT)) == [], tool.check(str(ROOT))
    assert [s["file"][:-6] for s in man["styles"]] == [s[0] for s in tool.STYLES] and not any(s["file"][:-6] in tool.LEFT_OUT for s in man["styles"])
    for family in ("Konec", "Konec Text"):                                  # every weight a page can ask for has one file, and only one
        for style in ("normal", "italic"):
            spans = [[int(x) for x in s["weight"].split()] for s in man["styles"] if (s["family"], s["style"]) == (family, style)]
            for w in range(400, 901, 100):
                assert sum(r[0] <= w <= r[-1] for r in spans) == 1, f"{family} {style} {w}: {spans}"
    stands = {(f["family"], f["weight"]) for f in man["fallback"]}
    assert stands == {(s["family"] + " fallback", s["weight"]) for s in man["styles"] if s["style"] == "normal"}, "a stand-in, to its width, for each upright style"
    heavy = next(s["file"] for s in man["styles"] if s["family"] == "Konec" and s["style"] == "normal" and s["weight"].split()[0] == "800")
    share = (ROOT / "design" / "share" / "share.html").read_text(encoding="utf-8")
    assert f"font-weight: 800; src: url(../../site/static/fonts/konec/{heavy})" in share, "the link picture's name is set in the weight the masthead has"
    if man["credit"]["written_by"].startswith("the release"):               # a release that carries its own copyright line is served as it came
        assert all(s["sha256"] == s["release_sha256"] for s in man["styles"]), "a copy differs from the release's own file"
    assert tool.unranges(tool.ranges([0x20, 0x21, 0x22, 0x41, 0x159])) == {0x20, 0x21, 0x22, 0x41, 0x159}
    # a column's figures stay in line under either type: wherever a rule asks for tabular figures it sets --nums too
    sheets = {n: (ROOT / "site" / "static" / n).read_text(encoding="utf-8") for n in ("site.css", "pages.css", "tree.css", "archive.css")}
    for name, css in sheets.items():
        for m in re.finditer(r"font-variant-numeric:\s*tabular-nums;", css):
            assert css[m.end():m.end() + 30].strip().startswith("--nums: tabular-nums;"), f"{name}: a rule sets tabular figures without --nums, so Konec would not keep them: …{css[m.start() - 60:m.end()]}"
    assert ':root[data-type="konec"] * { font-variant-numeric: var(--nums, proportional-nums); }' in sheets["site.css"]
    assert sheets["site.css"].count('--display: "Konec", "Konec fallback",') == 1 and sheets["site.css"].count('--text: "Konec Text", "Konec Text fallback",') == 1
    arrows = ':root[data-type="konec"] .wm .arr, :root[data-type="konec"] .wordmark .arr, :root[data-type="konec"] .station .place { font-feature-settings: "case"; }'
    assert arrows in sheets["site.css"], "the masthead's arrow and the routes in capitals ask for Konec's arrows for capitals"
    assert ':root[data-type="konec"] :is(h1, h2, h3, .ac-title,' in sheets["site.css"] and '{ font-feature-settings: "liga"; }' in sheets["site.css"], \
        "headings are set a little tight, and a browser drops the joined bars of two t's there unless they are asked for"
    for name in ("tree.js", "map.js"):                      # the pictures drawn by script take the family from the stylesheet
        js = (ROOT / "site" / "static" / name).read_text(encoding="utf-8")
        assert "getPropertyValue('--display')" in js and js.count('"Bricolage Grotesque"') == 1, f"{name} names a display font of its own"

    try:
        import jinja2, markdown  # noqa: F401
    except ImportError:
        print("    (skipped: jinja2/markdown not installed)")
        return
    try:
        site, out = _built_site(work, "konec", {"type": "konec"})
        classic, out_classic = _built_site(work, "classic", {"type": "classic"})
        odd, out_odd = _built_site(work, "odd", {"type": "konec", "type_missing_ok": b}, tour=_tour(f"Then open People {a} {b}."))
    except (AttributeError, TypeError, ValueError) as e:
        print(f"    (skipped: the export test's helpers have changed: {e})")
        return
    for rel in ("index.html", "people/index.html", "about/index.html"):
        html = open(os.path.join(site, rel), encoding="utf-8").read()
        assert '<html lang="en" data-type="konec">' in html and re.findall(r'<link rel="preload" href="([^"]+)" as="font"', html) == man["preload"], rel
        old = open(os.path.join(classic, rel), encoding="utf-8").read()
        assert '<html lang="en" data-type="classic">' in old and re.findall(r'<link rel="preload" href="([^"]+)" as="font"', old) == sitedata.CLASSIC_TYPE["preload"], rel
    about, about_old = open(os.path.join(site, "about", "index.html"), encoding="utf-8").read(), open(os.path.join(classic, "about", "index.html"), encoding="utf-8").read()
    assert f"The type is Konec and Konec Text, version {man['version']}, designed by {man['credit']['designer']}. {man['credit']['copyright']}" in about
    assert "The type is Bricolage Grotesque, Source Serif 4 and IBM Plex Mono" in about_old and "Konec Text" not in about_old
    for u in man["preload"]:
        assert os.path.exists(os.path.join(site, u.split("?")[0].lstrip("/"))), f"{u}: the file the page asks for is in the built site"
    assert "warning: type:" not in out and "warning: type:" not in out_classic, out[-500:]
    line = next((ln for ln in out_odd.splitlines() if ln.startswith("warning: type:")), "")
    assert f"has no character for {a} (U+{ord(a):04X}, 1 page)" in line and b not in line, f"the build names the character the type lacks, and not one the config allows: {line or out_odd[-400:]}"
    home = open(os.path.join(site, "index.html"), encoding="utf-8").read()
    assert '<span class="arr">→</span>' in home[home.index('class="wordmark"'):][:200] and home.count('<span class="arr">→</span>') == 2, "the arrow of the masthead and of the home page's name is marked, so that it can take its capital form"


def test_the_site_says_it_is_public_and_how_to_ask_for_a_login(work):
    """Site update 25s: About opens by saying that the site is public and the research database behind it is
    private, where that is and how to ask for a login; and the foot of every page says so in a line."""
    try:
        import jinja2, markdown  # noqa: F401
    except ImportError:
        print("    (skipped: jinja2/markdown not installed)")
        return
    try:
        site, _out = _built_site(work, "public")
    except (AttributeError, TypeError, ValueError) as e:
        print(f"    (skipped: the export test's helpers have changed: {e})")
        return
    cfg = json.load(open(ROOT / "site" / "config.json", encoding="utf-8"))
    words = lambda html: re.sub(r"\s+([.,;:])", r"\1", re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))).strip()        # noqa: E731
    about = open(os.path.join(site, "about", "index.html"), encoding="utf-8").read()
    note = about[about.index('<section class="pubnote" id="public">'):]
    note = note[:note.index("</section>")]
    assert about.index("<h2") == about.index("<h2>A public site, with a private database behind it</h2>"), "it comes first on the page, before anything else has a heading"
    said = words(note)
    assert "This site is public. Anyone can read it, without a login" in said and "The research database is private." in said
    assert f'<a href="{cfg["private_site"]}" rel="noopener">{cfg["private_site"].replace("https://", "")}</a>' in note
    assert "Anyone in the family can have a login. Write to Chris first and he will add your email address." in said
    assert "It says it has sent one even to an address that is not on the list" in said, "the login page cannot say no, so About does"
    user, domain = cfg["contact_email"].split("@")
    assert f'class="mail" data-u="{user}" data-d="{domain}"' in note and cfg["contact_email"] not in about, "the address is put together by the script, not printed for harvesters"
    assert "contact_note" not in cfg, "the one line this replaces is gone from the config"
    for rel in ("index.html", "people/index.html", "about/index.html", "404.html"):
        html = open(os.path.join(site, rel), encoding="utf-8").read()
        foot = words(html[html.index('<footer class="foot">'):html.index("</footer>")])
        assert "This site is public: anyone can read it. The research database behind it is private, and anyone in the family can ask for a login." in foot, rel
        assert '<a href="/about/#public">anyone in the family can ask for a login</a>' in html, rel
        assert "Something wrong, or something to add? Write to Chris." in foot and f'data-u="{user}" data-d="{domain}"' in html[html.index('<footer class="foot">'):], rel
    cs = open(os.path.join(site, "cs", "index.html"), encoding="utf-8").read()
    assert "Tento web je veřejný" in cs and cfg["private_site"] in cs


def test_a_shared_link_reaching_chris_and_who_karel_is(work):
    """Site update 25u, before the site is shared. A link sent in a message shows the page's name, a line and the
    site's picture, and a living relative's page shows the site and no name; every page says how to reach Chris, and a
    living relative's page says it at the top; a couple is "Married" only where the tree has them so; and a page that
    shows an assistant's note says that it is one."""
    build = _build()
    if build is None:
        print("    (skipped: jinja2/markdown not installed)")
        return
    # what the tree has as a marriage
    m = build.Site.married
    assert m({"status": "full", "type": "Married"}) and m({"status": "full", "type": "Unknown", "marriage": {"year": 1919}})
    assert not m({"status": "full", "type": "Unknown"}) and not m({"status": "full", "type": "Unmarried"})
    assert not m({"status": "living"}), "nothing is said of a couple when one of the two is living"
    # an assistant's notes, by how they begin
    said = lambda t: build.by_assistants([{"text": t}])        # noqa: E731
    assert said("2026-12-13 (karel): the register names Anton.") and said("Validator (claude-sonnet-5-6, 2026-12-22): supports.") and said("Caveat (karel, 2026-12-13): it may be 1901.")
    assert not said("2026-12-13 (chris): my grandfather told me.") and not said("Karel Lindqvist was baptized here.") and not build.by_assistants([])
    # words that came through an import with their HTML still in them
    assert build.plain("COL U.S. ARMY WWI &amp; II") == "COL U.S. ARMY WWI & II" and build.plain("Holbrook Institute..") == "Holbrook Institute." and build.plain("and so on...") == "and so on..."
    assert build.clean_title(", <I>Waugh &amp; Wood, Caldwell Manor (N.p.: n.p., n.d.).") == "Waugh & Wood, Caldwell Manor"
    # [write to Chris](#write) in content/*.md
    assert build.mail_links('<p><a href="#write">write to Chris</a>.</p>', "a@b.example") == \
        '<p><a class="mail" data-u="a" data-d="b.example" data-s="family.konecny.net" href="/about/#public">write to Chris</a>.</p>'
    assert build.mail_links('<p><a href="#write">write to Chris</a>.</p>', "") == "<p>write to Chris.</p>"
    # the picture and the phone icon are the size the pages say
    for name, size in (("share.png", (1200, 630)), ("touch-icon.png", (180, 180))):
        head = open(ROOT / "site" / "static" / name, "rb").read(24)
        assert head[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", head[16:24]) == size, name
    about = open(ROOT / "content" / "about.md", encoding="utf-8").read()
    assert '<h2 id="who">' in about and "Neither is a person." in about and "[write to Chris](#write)" in about
    assert "reunion book" not in next(ln for ln in about.splitlines() if ln.startswith("| tree |")), "it is a compiled source; the citations drawn from it say so"
    x = _export_helpers()
    t, h = x.lindqvist()
    anton = next(p for p in t.t["people"] if p["handle"] == h["anton"])
    note = t.note("2026-12-13 (karel): the register names Anton and his father.")
    anton["note_list"].append(note)
    odd = t.person("Olof", "Lindqvist", events=[t.event("Birth", 1880, 1, 1), t.event("Death", 1950, 1, 1)])       # two couples of the dead
    una = t.person("Una", "Sjöberg", gender=0, events=[t.event("Birth", 1882, 1, 1), t.event("Death", 1951, 1, 1)])
    fam = t.family(odd, una, [h["anton"]])
    next(f for f in t.t["families"] if f["handle"] == fam)["type"] = "Unknown"
    rc, B, _text, report, err, out = x.run_export(t, os.path.join(work, "x"))
    assert rc == 0, report[-2000:] + err
    cfg = json.load(open(ROOT / "site" / "config.json", encoding="utf-8"))
    cfg.update({"lines": [], "root_person": t.gid(h["erik"])})
    cfg_path, site = os.path.join(work, "config.json"), os.path.join(work, "site")
    json.dump(cfg, open(cfg_path, "w", encoding="utf-8"))
    shutil.copy(ROOT / "content" / "about.md", os.path.join(out, "content", "about.md"))
    r = subprocess.run([sys.executable, str(ROOT / "site" / "build.py"), "--bundle", os.path.join(out, "data", "bundle.json"), "--media", os.path.join(out, "media"),
                        "--config", cfg_path, "--content", os.path.join(out, "content"), "--out", site], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    page = lambda rel: open(os.path.join(site, rel), encoding="utf-8").read()        # noqa: E731
    meta = lambda html, k: re.search(rf'<meta (?:property|name)="{re.escape(k)}" content="([^"]*)">', html)        # noqa: E731
    val = lambda html, k: meta(html, k).group(1) if meta(html, k) else None        # noqa: E731
    apage, mpage, home = page(f"person/{t.gid(h['anton'])}/index.html"), page(f"person/{t.gid(h['maja'])}/index.html"), page("index.html")
    for html in (apage, mpage, home):
        assert re.fullmatch(re.escape(cfg["site_url"]) + r"/static/share\.png\?v=[0-9a-f]{8}", val(html, "og:image")), val(html, "og:image")
        assert val(html, "twitter:card") == "summary_large_image" and val(html, "og:site_name") == cfg["site_name"]
        assert re.search(r'<link rel="apple-touch-icon" href="/static/touch-icon\.png\?v=[0-9a-f]{8}">', html)
        assert cfg["contact_email"] not in html, "the address is put together by the script"
    assert val(home, "og:title") == cfg["site_name"] and val(home, "og:url") == cfg["site_url"] + "/"
    assert val(apage, "og:title") == "Anton Lindqvist" and "1900" in val(apage, "og:description")
    assert val(apage, "og:url") == f"{cfg['site_url']}/person/{t.gid(h['anton'])}/"
    assert val(mpage, "og:title") == cfg["site_name"] and val(mpage, "og:description") == val(home, "og:description") and val(mpage, "og:url") is None
    assert not any("Maja" in x for x in re.findall(r'<meta property="og:[^>]*>', mpage)), "a living relative's page is shared as the site"
    lpage = page(f"family/{B['people'][t.gid(h['maja'])]['families'][0]}/index.html")
    assert val(lpage, "og:title") == cfg["site_name"], "and so is the page of a family with a living partner"
    # reaching Chris: at the foot of every page with a foot, and at the top of a living relative's own
    assert re.search(r'<p class="living-note">.*?you would rather not be listed.*?class="mail"[^>]*data-s="[^"]*' + t.gid(h["maja"]) + '"', mpage, re.S), mpage[:3000]
    assert "living-note" not in apage and '<a href="/about/#public">how to get one</a>' in apage and '<a href="/about/#public">how to get one</a>' in mpage
    # couples
    dt = lambda html: re.findall(r"<dt>(Married|Spouse or partner)</dt>", html)        # noqa: E731
    assert dt(apage) == ["Married"], "two of the dead, on record as married"
    assert dt(page(f"person/{t.gid(odd)}/index.html")) == ["Spouse or partner"] and dt(mpage) == ["Spouse or partner"]
    assert "no marriage on record yet" in page(f"family/{t.gid(fam)}/index.html") and "on record yet" not in lpage
    # who wrote the notes, said where there is one
    sign = "are written by AI assistants"
    assert sign in apage and sign not in page(f"person/{t.gid(h['ebba'])}/index.html") and sign not in mpage
    ab = page("about/index.html")
    assert '<h2 id="who">Who does the research</h2>' in ab and 'href="#write"' not in ab and ab.count('class="mail"') >= 3
    assert "umělou inteligencí" in page("cs/index.html")


TESTS = [v for k, v in sorted(globals().items()) if k.startswith("test_")]

if __name__ == "__main__":
    want = sys.argv[1:]
    failed = 0
    with tempfile.TemporaryDirectory() as tmp:
        for i, fn in enumerate(TESTS):
            if want and not any(w in fn.__name__ for w in want):
                continue
            try:
                fn(os.path.join(tmp, f"t{i}"))
                print(f"ok    {fn.__name__}")
            except Exception:
                failed += 1
                print(f"FAIL  {fn.__name__}")
                traceback.print_exc()
    print(f"{failed} failed" if want else f"{len(TESTS) - failed} passed, {failed} failed")
    sys.exit(1 if failed else 0)
