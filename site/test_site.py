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

The first two parts need only the standard library; the last needs jinja2 and markdown (site/requirements.txt)
and is skipped when they, or the export test's helpers, are missing. The parts that read git history make a small
repository of their own in a temporary folder, and are skipped where there is no git.
"""
import datetime as dt
import importlib.util
import json
import os
import re
import shutil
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
import checks        # noqa: E402
import gitlog        # noqa: E402
import sitedata      # noqa: E402


def fold(t):
    return "".join(c for c in unicodedata.normalize("NFD", t) if not unicodedata.combining(c)).lower()


# ---------------------------------------------------------------- a small invented bundle
class Tree:
    """Just the parts of the bundle the checks read."""

    def __init__(self):
        self.B = {"people": {}, "families": {}, "events": {}, "places": {}, "citations": {}, "meta": {"today": "2026-12-01"}}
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

    def event(self, kind, y=None, m=None, d=None, place=None, cited=False, **kw):
        eid = self._id("E")
        cits = []
        if cited:
            cid = self._id("C")
            self.B["citations"][cid] = {"id": cid}
            cits = [cid]
        self.B["events"][eid] = {"id": eid, "type": kind, "date": self.date(y, m, d, **kw) if y else kw.get("raw"),
                                 "place": place, "citations": cits, "description": ""}
        return eid

    def person(self, name, gender="M", status="full", events=(), minor=False, suffix=""):
        pid = self._id("I")
        first, _, surname = name.rpartition(" ")
        p = {"id": pid, "name": {"display": " ".join(x for x in (name, suffix) if x), "first": first, "surname": surname,
                                 "suffix": suffix, "sort": name},
             "status": status, "gender": gender, "events": [{"ref": e, "role": "Primary"} for e in events],
             "parents": [], "families": []}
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

    def family(self, father, mother, children=(), marriage=None, status="full"):
        fid = self._id("F")
        f = {"id": fid, "father": father or "", "mother": mother or "", "children": [{"ref": c} for c in children],
             "status": status, "events": [{"ref": marriage}] if marriage else []}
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
