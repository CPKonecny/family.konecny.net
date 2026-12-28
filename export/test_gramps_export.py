#!/usr/bin/env python3
"""Tests for export/gramps_export.py and what site/build.py makes of its bundle.

    python3 export/test_gramps_export.py

Builds a small invented tree as a raw cache (the form --raw-dir writes), runs the export on it with
--from-raw, then builds the site from the bundle. Every name here is invented. Covers:

  * children under 18 become the "Living child" placeholder: tagged by the applier, or with a visible birth;
    no name, gender or page; text naming them is held back (notes, event descriptions, media descriptions),
    and so are the parts of content/ that name them, which the build then leaves out;
  * adopted, step and foster children are labelled, in living families too, but never a child under 18;
  * the leak audit passes on all that, and fails when a child's name gets into the bundle another way;
  * the tree explorer's data (data/tree.json) carries a name and family links for a living person and the
    placeholder for a child, and nothing else about either;
  * no Social Security number leaves the export, or gets on a page from a bundle written before it was taken out;
  * a text that names a grandchild out of a recent obituary is held back, for a child the tree does not know.

Needs only the standard library for the export; the site build needs jinja2 and markdown
(site/requirements.txt), and that part is skipped when they are missing.
"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import traceback
import re
import unicodedata
import importlib.util
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
spec = importlib.util.spec_from_file_location("gramps_export", HERE / "gramps_export.py")
gx = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gx)

TODAY = "2026-11-23"


def fold(t):
    return "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c)).lower()


# ---------------------------------------------------------------- an invented tree
class Tree:
    def __init__(self):
        self.t = {k: [] for k in gx.TABLES}
        self.n = {k: 0 for k in gx.TABLES}
        self.tag_h = {}

    def _h(self, table):
        self.n[table] += 1
        return f"{table[:3]}{self.n[table]:04d}handle"

    def tag(self, name):
        if name not in self.tag_h:
            h = self._h("tags")
            self.tag_h[name] = h
            self.t["tags"].append({"handle": h, "name": name})
        return self.tag_h[name]

    def event(self, etype, y=0, m=0, d=0, desc="", private=False, modifier=0, quality=0):
        h = self._h("events")
        date = {"dateval": [d, m, y, False], "modifier": modifier, "quality": quality, "calendar": 0,
                "sortval": (y * 400 + m * 31 + d) if y else 0, "text": ""} if y else None
        self.t["events"].append({"handle": h, "gramps_id": f"E{self.n['events']:04d}", "type": etype, "date": date,
                                 "place": "", "description": desc, "private": private, "citation_list": [],
                                 "note_list": [], "media_list": [], "attribute_list": [], "tag_list": [], "change": 1})
        return h

    def person(self, first, surname, gender=1, events=(), tags=(), private=False, notes=(), media=(), alt=()):
        """alt: (surname, type) or (surname, type, year) for each alternate name, e.g. ("Lindqvist", "Married Name")"""
        h = self._h("people")
        alternates = []
        for a in alt:
            sur, typ, yr = (tuple(a) + (0,))[:3]
            alternates.append({"first_name": first, "surname_list": [{"surname": sur, "primary": True, "prefix": ""}],
                               "title": "", "suffix": "", "call": "", "nick": "", "type": typ, "private": False,
                               "date": {"dateval": [0, 0, yr, False], "modifier": 0, "quality": 0, "calendar": 0,
                                        "sortval": yr * 400, "text": ""} if yr else None,
                               "citation_list": [], "note_list": []})
        self.t["people"].append({
            "handle": h, "gramps_id": f"I{self.n['people']:04d}", "gender": gender, "private": private,
            "primary_name": {"first_name": first, "surname_list": [{"surname": surname, "primary": True, "prefix": ""}],
                             "title": "", "suffix": "", "call": "", "nick": "", "type": "Birth Name",
                             "citation_list": [], "note_list": [], "private": False},
            "alternate_names": alternates, "event_ref_list": [{"ref": e, "role": "Primary", "private": False} for e in events],
            "family_list": [], "parent_family_list": [], "tag_list": [self.tag(t) for t in tags],
            "media_list": [{"ref": m, "private": False} for m in media], "citation_list": [],
            "note_list": list(notes), "attribute_list": [], "urls": [], "change": 1})
        return h

    def family(self, father, mother, children=(), events=()):
        """children: handle, or (handle, frel, mrel)"""
        h = self._h("families")
        refs = []
        for c in children:
            c, fr, mr = (c, "Birth", "Birth") if isinstance(c, str) else c
            refs.append({"ref": c, "frel": fr, "mrel": mr, "private": False, "citation_list": [], "note_list": []})
        self.t["families"].append({
            "handle": h, "gramps_id": f"F{self.n['families']:04d}", "father_handle": father or "", "mother_handle": mother or "",
            "child_ref_list": refs, "event_ref_list": [{"ref": e, "role": "Family", "private": False} for e in events],
            "type": "Married", "private": False, "tag_list": [], "media_list": [], "citation_list": [], "note_list": [],
            "attribute_list": [], "change": 1})
        for p in self.t["people"]:
            if p["handle"] in (father, mother):
                p["family_list"].append(h)
            if p["handle"] in [r["ref"] for r in refs]:
                p["parent_family_list"].append(h)
        return h

    def note(self, text, private=False):
        h = self._h("notes")
        self.t["notes"].append({"handle": h, "gramps_id": f"N{self.n['notes']:04d}", "type": "General",
                                "text": {"string": text, "tags": []}, "private": private, "tag_list": [], "change": 1})
        return h

    def source(self, title):
        h = self._h("sources")
        self.t["sources"].append({"handle": h, "gramps_id": f"S{self.n['sources']:04d}", "title": title, "author": "", "pubinfo": "",
                                  "abbrev": "", "reporef_list": [], "note_list": [], "media_list": [], "attribute_list": [],
                                  "tag_list": [], "private": False, "change": 1})
        return h

    def citation(self, source, page, confidence=2, tier=None, notes=(), on=()):
        """A citation of source; tier None is how an imported one comes. on: the handles of what it is attached to."""
        h = self._h("citations")
        self.t["citations"].append({"handle": h, "gramps_id": f"C{self.n['citations']:04d}", "source_handle": source, "page": page,
                                    "confidence": confidence, "date": None, "note_list": list(notes), "media_list": [],
                                    "attribute_list": [{"type": "Tier", "value": tier, "private": False}] if tier else [],
                                    "tag_list": [], "private": False, "change": 1})
        for table in ("people", "families", "events"):
            for o in self.t[table]:
                if o["handle"] in on:
                    o["citation_list"].append(h)
        return h

    def medium(self, desc):
        h = self._h("media")
        self.t["media"].append({"handle": h, "gramps_id": f"O{self.n['media']:04d}", "path": "photos/x.jpg",
                                "mime": "image/jpeg", "desc": desc, "private": False, "tag_list": [],
                                "citation_list": [], "note_list": [], "attribute_list": [], "date": None, "change": 1})
        return h

    def gid(self, h):
        for table in ("people", "families", "events", "notes", "media", "citations"):
            for o in self.t[table]:
                if o["handle"] == h:
                    return o["gramps_id"]

    def write(self, raw_dir):
        os.makedirs(raw_dir, exist_ok=True)
        for k, v in self.t.items():
            with open(os.path.join(raw_dir, f"{k}.json"), "w", encoding="utf-8") as f:
                json.dump(v, f)
        for k in ("metadata", "living", "living_dates"):
            with open(os.path.join(raw_dir, f"{k}.json"), "w", encoding="utf-8") as f:
                json.dump({}, f)


def lindqvist():
    """Grandfather Anton (dead); his son Erik and Erik's wife Maja (living adults); their children:
    Tove (tagged minor, her birth private so the export can't see it), Nils (born 2015, adopted, not tagged yet),
    Ingrid (an adult, adopted), and young Anton, who has his dead grandfather's name."""
    t = Tree()
    obit = t.note("Anton Lindqvist farmed by the lake. He is survived by his grandchildren Nils Lindqvist and Lindqvist, Tove.")
    plain = t.note("Anton Lindqvist farmed by the lake for forty years.")
    released = t.note("Anton taught his granddaughter Tove Lindqvist to sail.")      # in overrides.public_text: still held
    photo = t.medium("Tove Lindqvist at the farm")
    farm = t.medium("The Lindqvist farm, 1950")
    anton = t.person("Anton", "Lindqvist", events=[t.event("Birth", 1900, 4, 2),
                                                   t.event("Death", 1970, 1, 9, desc="Mourned by Tove Lindqvist and the parish")],
                     notes=[obit, plain, released], media=[photo, farm])
    erik = t.person("Erik", "Lindqvist", events=[t.event("Birth", 1975, 6, 1)])
    maja = t.person("Maja", "Holm", gender=0, alt=[("Lindqvist", "Married Name", 1999)])   # living adult, married name
    # deceased, married twice: the heading takes the last married name, the also-line the earlier one
    ebba = t.person("Ebba", "Berg", gender=0, alt=[("Nyström", "Married Name"), ("Lindqvist", "Married Name")],
                    events=[t.event("Birth", 1905, 2, 2), t.event("Death", 1980, 3, 3)])
    # living, filed with the married surname as the main one: shown as filed until the birth name is known
    sara = t.person("Sara", "Lindqvist", gender=0, alt=[("Lindqvist", "Married Name")])
    tove = t.person("Tove", "Lindqvist", gender=0, tags=["minor"])
    nils = t.person("Nils", "Lindqvist", events=[t.event("Birth", 2015, 3, 2)])
    ingrid = t.person("Ingrid", "Lindqvist", gender=0, events=[t.event("Birth", 1990, 8, 8)])
    young_anton = t.person("Anton", "Lindqvist", events=[t.event("Birth", 2016, 5, 5)])
    almost = t.person("Saga", "Lindqvist", gender=0, events=[t.event("Birth", 2008, 11, 23)])   # 18 today
    t.family(anton, ebba, [erik])
    t.family("", sara, [])
    t.family(erik, maja, [tove, (nils, "Adopted", "Adopted"), (ingrid, "Adopted", "Adopted"), young_anton, almost])
    return t, {"anton": anton, "erik": erik, "maja": maja, "tove": tove, "nils": nils, "ingrid": ingrid,
               "young_anton": young_anton, "saga": almost, "ebba": ebba, "sara": sara, "obit": obit, "plain": plain, "released": released,
               "photo": photo, "farm": farm}


STORIES = {"title": "Stories", "summary": "Stories of the family.", "further": [],
           "sections": [{"status": "proven", "id": "farm", "heading": "The farm", "kind": "entries", "after": [],
                         "entries": [{"title": "The boat", "detail": "Anton farmed by the lake; Tove Lindqvist still has his boat."}]},
                        {"status": "proven", "id": "lake", "heading": "The lake", "kind": "entries", "after": [],
                         "entries": [{"title": "The farm", "detail": "Anton farmed by the lake for forty years."}]}]}
BOARD = {"_readme": "Nils Lindqvist is not published from here", "reviewed": "2026-11-20", "items": [
    {"id": "R1", "status": "open", "line": "konecny", "title": "Find the school records", "summary": "Where Nils Lindqvist went to school",
     "detail": "", "owner": "Karel", "people": [], "since": "2026-11-01"},
    {"id": "R2", "status": "open", "line": "konecny", "title": "Anton's farm deed", "summary": "The 1931 deed",
     "detail": "", "owner": "Karel", "people": [], "since": "2026-11-01"}]}


def run_export(t, work, overrides=None, content=True, extra=None):
    raw, out, home = (os.path.join(work, x) for x in ("raw", "out", "home"))
    shutil.rmtree(work, ignore_errors=True)
    t.write(raw)
    os.makedirs(os.path.join(home, "gramps-tools"))
    os.makedirs(out)
    if content:
        os.makedirs(os.path.join(out, "content", "stories"))
        os.makedirs(os.path.join(out, "content", "research"))
        with open(os.path.join(out, "content", "stories", "stories.json"), "w", encoding="utf-8") as f:
            json.dump(STORIES, f)
        with open(os.path.join(out, "content", "research", "board.json"), "w", encoding="utf-8") as f:
            json.dump(BOARD, f)
        with open(os.path.join(out, "content", "about.md"), "w", encoding="utf-8") as f:
            f.write("About the Lindqvists.\n")
        with open(os.path.join(out, "content", "research", "README.md"), "w", encoding="utf-8") as f:
            f.write("Researchers: Tove Lindqvist is under 18, never name her.\n")     # not published: not scanned
        for rel, data in (extra or {}).items():                                      # more of content/: {path under it: text or JSON}
            path = os.path.join(out, "content", rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False))
    ov = os.path.join(work, "overrides.json")
    with open(ov, "w", encoding="utf-8") as f:
        json.dump(overrides or {}, f)
    old_home = os.environ.get("HOME")
    os.environ["HOME"] = home
    buf_out, buf_err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(buf_out), contextlib.redirect_stderr(buf_err):
            rc = gx.main(["--from-raw", raw, "--out", out, "--overrides", ov, "--today", TODAY, "--no-living-api"])
    finally:
        if old_home is not None:
            os.environ["HOME"] = old_home
    bundle_path = os.path.join(out, "data", "bundle.json")
    bundle = json.load(open(bundle_path, encoding="utf-8")) if os.path.exists(bundle_path) else None
    text = open(bundle_path, encoding="utf-8").read() if bundle else ""
    report = buf_out.getvalue()
    return rc, bundle, text, report, buf_err.getvalue(), out


# ---------------------------------------------------------------- tests
def test_children_under_18_are_a_placeholder(work):
    t, h = lindqvist()
    rc, B, text, report, err, _out = run_export(t, work)
    assert rc == 0, report[-3000:] + err
    P = B["people"]
    for key in ("tove", "nils", "young_anton"):
        p = P[t.gid(h[key])]
        assert p.get("minor") is True and p["name"] == gx.MINOR_NAME and p["gender"] == "U", p
        assert set(p) == {"id", "handle", "status", "name", "gender", "parents", "families", "minor"}, sorted(p)
    assert P[t.gid(h["saga"])]["name"]["display"] == "Saga Lindqvist", "18 today: shown by name"
    assert P[t.gid(h["ingrid"])]["name"]["display"] == "Ingrid Lindqvist"
    assert P[t.gid(h["erik"])]["name"]["display"] == "Erik Lindqvist"
    low = fold(text)
    for name in ("tove", "nils"):
        assert name not in low, f"{name} appears in the bundle"
    # young Anton has his grandfather's name, which the site shows for the grandfather: that is allowed
    assert "anton lindqvist" in low
    assert "Living child" in report and "Tove Lindqvist" in report, "the private report lists the children by name"
    assert "tagged minor" in report and "born by 2015-03-02" in report


def test_text_that_names_a_child_is_held_back(work):
    t, h = lindqvist()
    rc, B, _text, report, err, _out = run_export(t, work, overrides={"public_text": {t.gid(h["released"]): "fine"}})
    assert rc == 0, report[-3000:] + err
    notes = {n["id"] for n in B["notes"].values()}
    assert t.gid(h["plain"]) in notes
    assert t.gid(h["obit"]) not in notes and t.gid(h["released"]) not in notes, "public_text does not release a child's name"
    assert all("Mourned" not in (e.get("description") or "") for e in B["events"].values()), "the death event names Tove"
    media = {m["id"] for m in B["media"].values()}
    assert t.gid(h["farm"]) in media and t.gid(h["photo"]) not in media
    assert "public_text does not release these" in report and "description names a child under 18" in report


def test_content_that_names_a_child_is_marked_by_place(work):
    t, h = lindqvist()
    rc, B, _text, report, err, _out = run_export(t, work)
    assert rc == 0, report[-3000:] + err
    got = sorted((e["file"], e["id"]) for e in B["meta"]["minor_text"])
    assert got == [("content/research/board.json", "R1"), ("content/stories/stories.json", "farm")], got
    assert "README" not in json.dumps(B["meta"]["minor_text"])
    assert "names a child under 18" in err and "stories.json (farm)" in report


def test_a_reading_or_a_timeline_card_that_names_a_child_is_marked_too(work):
    """The archive's readings (content/artifacts/<id>.json) and the timeline's cards (content/timeline/cards.json) are
    published by the site build like the stories and the board, and are read here the same way: a reading by its
    file (the build leaves the whole reading out), a card by its id."""
    t, h = lindqvist()
    extra = {
        "artifacts/A-letter.json": {"schema": "artifact-1", "id": "A-letter", "lines": [{"orig": "Greetings to Nils Lindqvist and his sister"}]},
        "artifacts/A-deed.json": {"schema": "artifact-1", "id": "A-deed", "lines": [{"orig": "Sold to Anton Lindqvist, farmer"}]},   # the grandfather
        "artifacts/README.md": "Never name Tove Lindqvist in a reading.\n",
        "artifacts/living-ok.txt": "I0001  # Tove Lindqvist's grandfather\n",
        "timeline/cards.json": {"items": [{"id": "T1", "year": 1931, "title": "The deed to the lake field"},
                                          {"id": "T2", "year": 2015, "title": "Lindqvist, Nils is born"}]},
        # site update 25f: what a research card says was searched, the record that would settle it, and the notes kept
        # beside the open ends of the tree are published too. A card is marked by its id, the open ends by their file
        "research/board.json": {"items": [
            {"id": "R5", "status": "open", "title": "The deed", "negatives": [{"date": "2026-11-09", "source": "Asked Nils Lindqvist"}]},
            {"id": "R6", "status": "open", "title": "The boat", "deciding_record": "A letter that Lindqvist, Tove holds"},
            {"id": "R7", "status": "open", "title": "The farm", "deciding_record": "The 1931 deed",
             "negatives": [{"date": "2026-11-09", "source": "The county deed index", "query": "Anton Lindqvist"}]}]},
        "research/frontier.json": {"items": [{"person": "I0001", "father": "open", "note": "Nils Lindqvist asked who they were"}]},
    }
    rc, B, _text, report, err, _out = run_export(t, work, extra=extra)
    assert rc == 0, report[-3000:] + err
    got = sorted((e["file"], e["id"]) for e in B["meta"]["minor_text"])
    assert ("content/artifacts/A-letter.json", None) in got, got
    assert ("content/timeline/cards.json", "T2") in got and ("content/timeline/cards.json", "T1") not in got, got
    assert ("content/research/board.json", "R5") in got and ("content/research/board.json", "R6") in got, got
    assert ("content/research/board.json", "R7") not in got and ("content/research/frontier.json", None) in got, got
    assert not any("A-deed" in f or "README" in f or "living-ok" in f for f, _ in got), "the dead grandfather's name, and files that are not published"
    assert "artifacts/A-letter.json (the whole file)" in report and "cards.json (T2)" in report


def test_a_living_adult_carries_her_married_name_and_nothing_more(work):
    t, h = lindqvist()
    rc, B, _text, report, err, _out = run_export(t, work)
    assert rc == 0, report[-3000:] + err
    maja = B["people"][t.gid(h["maja"])]
    assert maja["status"] == "living" and maja["name"]["display"] == "Maja Holm"
    assert [(a["surname"], a["type"]) for a in maja["alt_names"]] == [("Lindqvist", "Married Name")], maja
    assert "date" not in maja["alt_names"][0] and "citations" not in maja["alt_names"][0]
    ebba = B["people"][t.gid(h["ebba"])]
    assert ebba["status"] == "full" and [a["surname"] for a in ebba["alt_names"]] == ["Nyström", "Lindqvist"]
    for key in ("tove", "nils", "young_anton"):
        assert "alt_names" not in B["people"][t.gid(h[key])]


def test_chriss_own_mark_on_a_person_never_reaches_the_bundle(work):
    """Applier 0.7.0: Chris tags a person "ask-chris" to see whatever is filed about them. Whom he keeps an eye on
    stays in the research database: the tag is in no record of the bundle, for the living or the dead."""
    t, h = lindqvist()
    ask = t.tag("ask-chris")
    person = lambda key: next(p for p in t.t["people"] if p["handle"] == h[key])      # noqa: E731
    for key in ("anton", "maja"):                         # one who has died and is shown in full, one living
        person(key)["tag_list"].append(ask)
    birth = next(e for e in t.t["events"] if e["handle"] == person("anton")["event_ref_list"][0]["ref"])
    birth["tag_list"].append(ask)
    rc, B, text, report, err, _out = run_export(t, work)
    assert rc == 0, report[-3000:] + err
    assert "ask-chris" not in text, "not in the bundle, anywhere"
    anton = B["people"][t.gid(h["anton"])]
    assert anton["status"] == "full" and "tags" in anton and "ask-chris" not in anton["tags"]
    assert "tags not in the operating model" not in report or "ask-chris" not in report.split("tags not in the operating model")[1].split("\n")[0]
    assert gx.WORKING_TAGS == {"ask-chris"}


def test_a_local_id_is_a_cross_reference_not_a_detail(work):
    """Someone filed without the Ancestry tree carries the attribute "Local ID" (applier 0.6.0). For a person shown in
    full it goes with the other cross-references, not among their details; for the living it goes nowhere."""
    t, h = lindqvist()
    for key, value in (("anton", "LQ-0001"), ("erik", "LQ-0002")):
        person = next(p for p in t.t["people"] if p["handle"] == h[key])
        person["attribute_list"] = person.get("attribute_list", []) + [{"type": "Local ID", "value": value, "private": False},
                                                                      {"type": "Occupation", "value": "farmer", "private": False}]
    rc, B, text, report, err, _out = run_export(t, work)
    assert rc == 0, report[-3000:] + err
    anton, erik = B["people"][t.gid(h["anton"])], B["people"][t.gid(h["erik"])]
    assert anton["xref"] == {"local": "LQ-0001"}, anton["xref"]
    assert [(a["type"], a["value"]) for a in anton["attributes"]] == [("Occupation", "farmer")], anton["attributes"]
    assert erik["status"] == "living" and not erik.get("xref") and not erik.get("attributes") and "LQ-0002" not in text


def test_adopted_is_a_relationship_but_not_for_a_child(work):
    t, h = lindqvist()
    rc, B, _text, report, err, _out = run_export(t, work)
    assert rc == 0, report[-3000:] + err
    fam = next(f for f in B["families"].values() if f["father"] == t.gid(h["erik"]))
    assert fam["status"] == "living"
    kids = {c["ref"]: c for c in fam["children"]}
    assert kids[t.gid(h["ingrid"])] == {"ref": t.gid(h["ingrid"]), "frel": "Adopted", "mrel": "Adopted"}
    assert kids[t.gid(h["nils"])] == {"ref": t.gid(h["nils"])}, "a child under 18 carries nothing but the link"


def test_a_tagged_child_is_never_published_in_full(work):
    t, h = lindqvist()
    # even if someone lists her as deceased: without a death event the tag wins
    rc, B, _text, report, err, _out = run_export(t, work, overrides={"deceased": {t.gid(h["tove"]): "mistake"}})
    assert rc == 0, report[-3000:] + err
    assert B["people"][t.gid(h["tove"])].get("minor") is True
    assert "overrides.deceased but tagged minor" in report


def test_an_override_shows_someone_the_tree_cannot_date_as_deceased(work):
    """overrides.deceased, for someone the tree has no dates for and the family says has died (used 27 Dec 2026):
    she is published in full; her living daughter stays a name and nothing more; a note on her that names the
    daughter is still held back."""
    t = Tree()
    note = t.note("Vera Dahl lived with her daughter Maja Dahl in her last years.")
    vera = t.person("Vera", "Dahl", gender=0, notes=[note])
    maja = t.person("Maja", "Dahl", gender=0, events=[t.event("Birth", 1960, 5, 2)])
    t.family(None, vera, [maja])
    rc, B, _text, report, err, _out = run_export(t, work)
    assert rc == 0, report[-3000:] + err
    assert B["people"][t.gid(vera)]["status"] == "living", "nothing dates her, so she counts as living"
    rc, B, text, report, err, _out = run_export(t, work, overrides={"deceased": {t.gid(vera): "has died (the family)"}})
    assert rc == 0, report[-3000:] + err
    v, m = B["people"][t.gid(vera)], B["people"][t.gid(maja)]
    assert v["status"] == "full" and m["status"] == "living", (v["status"], m["status"])
    assert "birth" not in m and "1960" not in json.dumps(m), m
    assert "lived with her daughter" not in text, "the note names a living person, so it stays back"
    assert "held back because they name a living/excluded person" in report, report[-1500:]


def test_the_audit_fails_if_a_childs_name_gets_in_another_way(work):
    t, h = lindqvist()
    # a place name carrying the child's name: nothing holds places back, so the audit must catch it
    t.t["places"].append({"handle": "pla0001handle", "gramps_id": "P0001", "name": {"value": "Tove Lindqvist Farm"},
                          "title": "", "place_type": "Farm", "placeref_list": [], "alt_names": [], "lat": "", "long": "",
                          "private": False, "citation_list": [], "note_list": [], "media_list": [], "urls": [],
                          "tag_list": [], "change": 1})
    anton = next(p for p in t.t["people"] if p["handle"] == h["anton"])
    birth = next(e for e in t.t["events"] if e["handle"] == anton["event_ref_list"][0]["ref"])
    birth["place"] = "pla0001handle"
    rc, B, _text, report, err, _out = run_export(t, work)
    assert rc == 3 and B is None, (rc, report[-2000:])
    assert "names child under 18" in report and "minor_ok" in report
    # Chris decides the name is someone else's: overrides.minor_ok
    rc, B, _text, report, err, _out = run_export(t, work, overrides={"minor_ok": {t.gid(h["tove"]): "the farm is older than she is"}})
    assert rc == 0, report[-2000:] + err
    assert B["people"][t.gid(h["tove"])]["name"] == gx.MINOR_NAME, "minor_ok does not show her name"


# 987-65-4320 to -4329 are kept for advertisements: no such number was ever anybody's
SSN, SSN_RUN = "987-65-4321", "987654322"


def test_no_social_security_number_leaves_the_export(work):
    t, h = lindqvist()
    src = t.source("Death index")
    anton = next(p for p in t.t["people"] if p["handle"] == h["anton"])
    death = next(e for e in t.t["events"] if e["handle"] == anton["event_ref_list"][1]["ref"])
    death["description"] = f"SSDI: b. 2 Apr 1900; SSN {SSN} IL; record 987654323"
    note = t.note(f"Both entries carry the same Social Security number, {SSN}, which ties them to one person.")
    dashed = t.citation(src, f"Anton Lindqvist, SSN {SSN}, issued before 1951", notes=[note], on=[death["handle"]])
    run = t.citation(src, f"Place: Lakeside; Date: 9 Jan 1970; Social Security: {SSN_RUN}", on=[death["handle"]])
    series = t.citation(src, "NARA St. Louis, RG 147, Series 987-65-4324, Box 91; image 987654325", on=[death["handle"]])
    photo = t.medium(f"Death index — Anton Lindqvist, SSN {SSN}")
    anton["media_list"].append({"ref": photo, "rect": None, "private": False, "citation_list": [], "note_list": [], "attribute_list": []})
    rc, B, text, report, err, out = run_export(t, work)
    assert rc == 0, report[-3000:] + err
    assert SSN not in text and SSN_RUN not in text, "a number is in the bundle"
    assert SSN not in report and SSN_RUN not in report, "the report says where it stood, not what it was"
    C, w = B["citations"], gx.NUMBER_WITHHELD
    assert C[t.gid(dashed)]["page"] == f"Anton Lindqvist, SSN {w}, issued before 1951"
    assert C[t.gid(run)]["page"] == f"Place: Lakeside; Date: 9 Jan 1970; Social Security: {w}"
    assert C[t.gid(series)]["page"] == "NARA St. Louis, RG 147, Series 987-65-4324, Box 91; image 987654325", "an archive's series and image numbers stay"
    n = B["notes"][t.gid(note)]
    assert n["text"] == f"Both entries carry the same Social Security number, {w}, which ties them to one person." and w in n["html"]
    ev = next(e for e in B["events"].values() if e["type"] == "Death")
    assert ev["description"] == f"SSDI: b. 2 Apr 1900; SSN {w} IL; record 987654323", ev["description"]
    assert B["media"][t.gid(photo)]["desc"].endswith(f"SSN {w}")
    assert "Social Security numbers replaced" in report and f"citations {t.gid(run)}" in report and f"notes {t.gid(note)}" in report, report[-2500:]
    # the audit is the second lock: with the mask taken away nothing is written
    keep, gx.without_numbers = gx.without_numbers, lambda x, *_a: x
    try:
        rc, B2, _text, report, _err, _out = run_export(t, os.path.join(work, "unmasked"))
    finally:
        gx.without_numbers = keep
    assert rc == 3 and B2 is None and "carries a Social Security number" in report, (rc, report[-1500:])
    # a bundle written before the export did this: the build takes the numbers out itself, of the pages and of the copy it publishes
    try:
        import jinja2, markdown  # noqa: F401
    except ImportError:
        print("    (site part skipped: jinja2/markdown not installed)")
        return
    B["citations"][t.gid(dashed)]["page"] = f"Anton Lindqvist, SSN {SSN}"
    B["citations"][t.gid(run)]["page"] = f"Social Security: {SSN_RUN}"
    B["notes"][t.gid(note)].update(text=f"Social Security number {SSN}", html=f"<p>Social Security number {SSN}</p>")
    old, cfg_path, site = (os.path.join(work, x) for x in ("old.json", "config.json", "_site"))
    json.dump(B, open(old, "w", encoding="utf-8"))
    cfg = json.load(open(ROOT / "site" / "config.json", encoding="utf-8"))
    cfg.update({"lines": [], "root_person": t.gid(h["erik"])})
    json.dump(cfg, open(cfg_path, "w", encoding="utf-8"))
    r = subprocess.run([sys.executable, str(ROOT / "site" / "build.py"), "--bundle", old, "--media", os.path.join(out, "media"),
                        "--config", cfg_path, "--content", os.path.join(out, "content"), "--out", site], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "identification numbers withheld in 3 objects" in r.stdout and SSN not in r.stdout + r.stderr, r.stdout
    seen = 0
    for dirpath, _d, files in os.walk(site):
        for fn in files:
            if fn.endswith((".html", ".json", ".xml", ".txt")):
                page = open(os.path.join(dirpath, fn), encoding="utf-8").read()
                assert SSN not in page and SSN_RUN not in page, os.path.join(dirpath, fn)
                seen += w in page
    assert seen >= 4, "the pages and the published bundle say that a number was withheld"


def test_a_grandchild_out_of_a_recent_obituary_is_held_back(work):
    t, h = lindqvist()
    anton = next(p for p in t.t["people"] if p["handle"] == h["anton"])
    texts = {
        "recent": "Obituary, 21 Mar 2024: survived by two children; four grandchildren, Vilma, Emil and the twins.",
        "years ago": "Per the Lakeside Herald obituary, 2011: grandson Emil and great-granddaughter Vilma (parent not stated).",
        "grown": "Per the Lakeside Herald obituary, 1990: grandchildren Vilma and Emil. (Review pack K9, 9 Oct 2026)",
        "unnamed": "Obituary, 2024: survived by four grandchildren and two great-grandsons; Emil Berg spoke at the funeral.",
        "register": "Added 13 Aug 2026 from the 1893 baptism of his grandson Emil Lindqvist.",
        "stamp": "2026-12-10 (karel): the 1970 obituary names a granddaughter, Vilma.",
        "released": "Deceased per grandson Viktor, who read the obituary of 2015."}
    notes = {k: t.note(v) for k, v in texts.items()}
    anton["note_list"] += list(notes.values())
    ev = t.event("Research Note", desc="TO CONFIRM: obituary, 2019: grandchildren Vilma and Emil")
    anton["event_ref_list"].append({"ref": ev, "role": "Primary", "private": False, "citation_list": [], "note_list": [], "attribute_list": []})
    photo = t.medium("Funeral card, 2020, with his granddaughter Vilma")
    anton["media_list"].append({"ref": photo, "rect": None, "private": False, "citation_list": [], "note_list": [], "attribute_list": []})
    rc, B, text, report, err, _out = run_export(t, work, overrides={"public_text": {t.gid(notes["released"]): "he is grown, and gave the information"}})
    assert rc == 0, report[-3000:] + err
    shown = {k for k, n in notes.items() if t.gid(n) in B["notes"]}
    assert shown == {"grown", "unnamed", "register", "stamp", "released"}, shown
    assert t.gid(ev) not in B["events"] and t.gid(photo) not in B["media"]
    line = next(ln for ln in report.splitlines() if "held back because the text names a grandchild" in ln)
    assert all(t.gid(x) in line for x in (notes["recent"], notes["years ago"], ev, photo)) and "Vilma" not in line and "Emil" not in line, line


def test_the_nightly_run_uses_its_own_account(work):
    """publish.sh pairs the export's account with its password file, whatever the shell has in GRAMPS_USER."""
    home, here = os.path.join(work, "home"), os.path.join(work, "repo")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(os.path.join(here, "export")); os.makedirs(home)
    shutil.copy(ROOT / "export" / "publish.sh", os.path.join(here, "export"))
    seen = os.path.join(work, "seen.txt")
    for name, body in (("git", "exit 0"), ("python3", f'echo "$GRAMPS_USER $*" >> "{seen}"')):       # stand-ins on the PATH
        path = os.path.join(work, "bin", name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write("#!/bin/sh\n" + body + "\n")
        os.chmod(path, 0o755)
    env = {**os.environ, "HOME": home, "PATH": os.path.join(work, "bin") + os.pathsep + os.environ["PATH"], "GRAMPS_USER": "somebody-else"}
    r = subprocess.run(["bash", os.path.join(here, "export", "publish.sh")], env=env, capture_output=True, text=True)
    assert r.returncode == 0 and "export unchanged" in r.stdout, r.stdout + r.stderr
    line = open(seen).read()
    assert line.startswith("site-export export/gramps_export.py --password-file ") and "somebody-else" not in line, line


def test_the_date_rule_leans_late(work):
    D = lambda y, m=0, d=0, mod=0, q=0, end=None: {"dateval": [d, m, y, False] + (list(end) + [False] if end else []),
                                                  "modifier": mod, "quality": q}
    import datetime as dt
    assert gx.latest_birth_of(D(2008)) == dt.date(2008, 12, 31)
    assert gx.latest_birth_of(D(2008, 2)) == dt.date(2008, 2, 29)
    assert gx.latest_birth_of(D(2008, 11, 23)) == dt.date(2008, 11, 23)
    assert gx.latest_birth_of(D(2005, mod=3)) == dt.date(2007, 12, 31), "about: two years later"
    assert gx.latest_birth_of(D(2005, q=1)) == dt.date(2007, 12, 31), "estimated: two years later"
    assert gx.latest_birth_of(D(2000, mod=2)) == dt.date(2010, 12, 31), "after: ten years later"
    assert gx.latest_birth_of(D(2010, mod=1)) == dt.date(2010, 12, 30), "before"
    assert gx.latest_birth_of(D(2001, mod=4, end=(0, 0, 2009))) == dt.date(2009, 12, 31), "between: the end"
    assert gx.latest_birth_of({"dateval": [0, 0, 0, False], "modifier": 6, "text": "young"}) is None
    assert gx.adult_on(dt.date(2008, 2, 29)) == dt.date(2026, 3, 1)
    # the applier's rule is the same one
    spec2 = importlib.util.spec_from_file_location("apply_proposals", ROOT / "tools" / "apply_proposals.py")
    try:
        ap = importlib.util.module_from_spec(spec2)
        spec2.loader.exec_module(ap)
    except ImportError:        # the applier needs requests; without it, skip the comparison
        return
    for d in (D(2008), D(2008, 2), D(2008, 11, 23), D(2005, mod=3), D(2005, q=2), D(2000, mod=2), D(2010, mod=1),
              D(2010, 3, 1, mod=8), D(2001, mod=4, end=(0, 0, 2009)), D(2001, mod=5, end=(1, 6, 2009)), D(2012, 7, mod=7)):
        assert gx.latest_birth_of(d) == ap.latest_birth_of(d), d


def test_ratings_and_caveats_are_shown_beside_the_facts(work):
    """Caveat notes (applier 0.4.0) are marked in the bundle and shown beside the fact, the family's own sources show
    on its page, an imported citation with no tier says "not rated yet", and a caveat naming a living person stays off."""
    t, h = lindqvist()
    src = t.source("Parish register of the lake parish")
    anton = next(p for p in t.t["people"] if p["handle"] == h["anton"])
    ebba = next(p for p in t.t["people"] if p["handle"] == h["ebba"])
    birth, ebba_birth = anton["event_ref_list"][0]["ref"], ebba["event_ref_list"][0]["ref"]
    why = t.note("2026-12-13 (karel): the register names Anton and his father.")
    cav = t.note("Caveat (karel, 2026-12-13): The year is written over; it may be 1901.")
    live = t.note("Caveat (karel, 2026-12-13): Erik Lindqvist remembers it differently.")
    fam_cav = t.note("Caveat (karel, 2026-12-13): Only the parish book links Erik to this couple.")
    nothing = t.note("Caveat (karel, 2026-12-26): No conflict recorded in the harvest sidecar.")
    working = t.note("Caveat (karel, 2026-12-24): The census age gives 1901. Flag only, not fixed.")
    rated = t.citation(src, "p. 12", 3, tier="record", notes=[why, cav, live, nothing, working], on=[birth])
    unrated = t.citation(src, "p. 40", 2, on=[ebba_birth])
    fam = next(f for f in t.t["families"] if f["father_handle"] == h["anton"])
    linked = t.citation(src, "p. 77", 2, tier="index", notes=[fam_cav], on=[fam["handle"]])
    rc, B, _text, report, err, out = run_export(t, work)
    assert rc == 0, report[-3000:] + err
    N = B["notes"]
    assert N[t.gid(cav)].get("caveat") is True and N[t.gid(fam_cav)].get("caveat") is True
    assert "caveat" not in N[t.gid(why)]
    assert t.gid(live) not in N, "a caveat that names a living person is held back like any note"
    assert B["citations"][t.gid(unrated)]["tier"] is None and B["citations"][t.gid(rated)]["tier"] == "record"
    try:
        import jinja2, markdown  # noqa: F401
    except ImportError:
        print("    (site part skipped: jinja2/markdown not installed)")
        return
    cfg = json.load(open(ROOT / "site" / "config.json", encoding="utf-8"))
    cfg.update({"lines": [], "root_person": t.gid(h["erik"])})
    cfg_path = os.path.join(work, "config.json")
    json.dump(cfg, open(cfg_path, "w", encoding="utf-8"))
    site = os.path.join(work, "_site")
    r = subprocess.run([sys.executable, str(ROOT / "site" / "build.py"), "--bundle", os.path.join(out, "data", "bundle.json"),
                        "--media", os.path.join(out, "media"), "--config", cfg_path, "--content", os.path.join(out, "content"),
                        "--out", site], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    page = open(os.path.join(site, "person", t.gid(h["anton"]), "index.html"), encoding="utf-8").read()
    assert '<span class="cvlabel">Caveat</span> The year is written over; it may be 1901. <span class="cvwho">— <a href="/about/#who">Karel</a>, 2026-12-13</span>' in page, page
    assert "The census age gives 1901. <span" in page and "Flag only" not in page, "a working remark at the end of a caveat is left off"
    assert "very high" not in page and '<span class="conflabel">high</span>' in page
    assert "not rated yet" not in page and "remembers it differently" not in page
    assert "not rated yet" in open(os.path.join(site, "person", t.gid(h["ebba"]), "index.html"), encoding="utf-8").read(), \
        "an imported citation with no tier has no rating"
    fpage = open(os.path.join(site, "family", B["people"][t.gid(h["anton"])]["families"][0], "index.html"), encoding="utf-8").read()
    assert "Evidence for this family" in fpage and "Only the parish book links Erik to this couple." in fpage, fpage
    cpage = open(os.path.join(site, "citation", t.gid(rated), "index.html"), encoding="utf-8").read()
    assert "<h2>Caveats</h2>" in cpage and "The year is written over" in cpage
    assert cpage.count("The year is written over") == 1, "the caveat is not repeated among the notes"
    assert "No conflict recorded" not in page + cpage, "a caveat that says there is none is not shown"
    upage = open(os.path.join(site, "citation", t.gid(unrated), "index.html"), encoding="utf-8").read()
    assert "not rated yet" in upage


def test_the_site_shows_the_placeholder_and_the_labels(work):
    try:
        import jinja2, markdown  # noqa: F401
    except ImportError:
        print("    (skipped: jinja2/markdown not installed)")
        return
    t, h = lindqvist()
    rc, B, _text, report, err, out = run_export(t, work)
    assert rc == 0, report[-3000:] + err
    cfg = json.load(open(ROOT / "site" / "config.json", encoding="utf-8"))
    cfg.update({"lines": [], "root_person": t.gid(h["erik"])})
    cfg_path = os.path.join(work, "config.json")
    json.dump(cfg, open(cfg_path, "w", encoding="utf-8"))
    site = os.path.join(work, "_site")
    r = subprocess.run([sys.executable, str(ROOT / "site" / "build.py"), "--bundle", os.path.join(out, "data", "bundle.json"),
                        "--media", os.path.join(out, "media"), "--config", cfg_path, "--content", os.path.join(out, "content"),
                        "--out", site], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "story farm: dropped — names a child under 18" in r.stdout, r.stdout
    assert "board R1: dropped — names a child under 18" in r.stdout, r.stdout
    pages = {}
    for dirpath, _d, files in os.walk(site):
        for fn in files:
            if fn.endswith((".html", ".json")):
                p = os.path.join(dirpath, fn)
                pages[os.path.relpath(p, site)] = open(p, encoding="utf-8").read()
    everything = fold("\n".join(pages.values()))
    for name in ("tove", "nils"):
        assert name not in everything, f"{name} is on the site: " + ", ".join(k for k, v in pages.items() if name in fold(v))
    for key in ("tove", "nils", "young_anton"):
        assert f"person/{t.gid(h[key])}/index.html" not in pages, "a child under 18 has no page"
    fam = next(f for f in B["families"].values() if f["father"] == t.gid(h["erik"]))
    fpage = pages[f"family/{fam['id']}/index.html"]
    assert fpage.count('class="p minor"') == 3 and "Living child" in fpage
    for key in ("tove", "nils", "young_anton"):          # each opens in the research database, behind the family login
        assert f'<a class="p minor" href="{cfg["private_site"]}/person/{t.gid(h[key])}"' in fpage, fpage
    assert f'{cfg["private_site"]}/family/{fam["id"]}' in fpage, "a living family links to the research database too"
    assert 'Ingrid Lindqvist</a> <span class="yrs">living</span> <span class="rel">adopted</span>' in fpage, fpage
    assert "<span class=\"rel\">adopted</span>" not in fpage.split("Ingrid")[0], "no label on the children under 18"
    assert "Children under 18 are shown as" in fpage
    ingrid = pages[f"person/{t.gid(h['ingrid'])}/index.html"]
    assert "<dt>Adoptive parents</dt>" in ingrid, ingrid
    assert f'{cfg["private_site"]}/person/{t.gid(h["ingrid"])}' in ingrid, "a living person's page links to the research database"
    mpage = pages[f"person/{t.gid(h['maja'])}/index.html"]
    assert "<h1>Maja (Holm) Lindqvist</h1>" in mpage, re.search(r"<h1>.*?</h1>", mpage).group(0)
    assert "Erik Lindqvist <span class=\"amp\">&amp;</span> Maja (Holm) Lindqvist" in fpage
    epage = pages[f"person/{t.gid(h['ebba'])}/index.html"]
    assert "<h1>Ebba (Berg) Lindqvist</h1>" in epage and "also Ebba Nyström <small>(married name)</small>" in epage, \
        re.search(r'<p class="aka">.*?</p>', epage, re.S)
    spage = pages[f"person/{t.gid(h['sara'])}/index.html"]
    assert "<h1>Sara Lindqvist</h1>" in spage, "a primary that is already the married surname is shown as filed"
    people_index = pages["people/index.html"]
    assert re.search(r'data-k="maja holm [^"]*maja \(holm\) lindqvist"', people_index), "Lindqvist finds Maja"
    assert "Living child" not in people_index and "Saga Lindqvist" in people_index
    assert "Anton farmed by the lake for forty years." in pages["stories/lake/index.html"]
    assert "stories/farm/index.html" not in pages
    research = pages["research/index.html"]
    assert "last changed on <b>20 November 2026</b>" in research, "outside git, the board's own date"
    assert "deed" in research and "school records" not in research
    # the tree explorer draws from data/tree.json: a living person is a name and family links, a child the placeholder
    tree = json.loads(pages["data/tree.json"])
    assert "tree/index.html" in pages and tree["root"] == t.gid(h["erik"]), tree["root"]
    assert set(tree["P"]) == set(B["people"]) and set(tree["F"]) == set(B["families"])
    for pid, o in tree["P"].items():
        if o["st"] != "f":
            assert set(o) <= {"n", "f", "s", "m", "g", "pf", "fs", "st", "c"}, f"{pid} is not shown in full but carries {sorted(o)}"
        assert (o["st"] == "f") == (B["people"][pid]["status"] == "full"), pid
    for fid, f in tree["F"].items():                 # husband and wife are said only of two people both shown in full
        both = all(f[k] and tree["P"][f[k]]["st"] == "f" for k in ("a", "b"))
        assert set(f) <= {"a", "b", "k", "w"} and bool(f.get("w")) == both, f"{fid}: {f}"
    assert any(f.get("w") for f in tree["F"].values()) and any(not f.get("w") for f in tree["F"].values())
    for key in ("tove", "nils", "young_anton"):
        o = tree["P"][t.gid(h[key])]
        assert (o["st"], o["n"], o["f"], o["s"], o["g"]) == ("m", "Living child", "", "", "U"), o
    maja_t = tree["P"][t.gid(h["maja"])]             # names are the ones the rest of the site shows
    assert (maja_t["st"], maja_t["n"], maja_t["s"], maja_t["m"]) == ("l", "Maja (Holm) Lindqvist", "Holm", "Lindqvist"), maja_t
    kid = [c for c in tree["F"][fam["id"]]["k"] if isinstance(c, list)]
    assert kid == [[t.gid(h["ingrid"]), "Adopted", "Adopted"]], "adopted is carried for the adult, never for a child under 18"
    assert '<a href="/tree/"' in pages["index.html"] and f'/tree/#long-{t.gid(h["ingrid"])}"' in ingrid
    # the map and the lifelines draw from data/lives.json: dates and places, so only people shown in full are in it at all
    lives = json.loads(pages["data/lives.json"])
    assert lives["people"], "someone has a date"
    for o in lives["people"]:
        assert B["people"][o["id"]]["status"] == "full" and tree["P"][o["id"]]["st"] == "f", f"{o['id']} is on the map but not shown in full"
        assert set(o) <= {"id", "n", "c", "b", "d", "e"} and all(pl in lives["places"] for _, pl, _ in o["e"]), o
    assert ("map/index.html" in pages) == any(o["e"] for o in lives["people"])
    import importlib.util
    spec = importlib.util.spec_from_file_location("site_build", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "site", "build.py"))
    sb = importlib.util.module_from_spec(spec); spec.loader.exec_module(sb)
    for name, town in (("Chicago Ward 7, Cook, Illinois, USA", "Chicago"), ("house 35 Svatý Štěpán, parish Brumov na Vláře", "Svatý Štěpán"),
                       ("722 14th St, Milwaukee, Milwaukee, Wisconsin, USA", "Milwaukee"), ("Štítná nad Vláří 37, Štítná nad Vláří, Moravia", "Štítná nad Vláří"),
                       ("Milwaukee (Districts 1-250), Milwaukee, Wisconsin", "Milwaukee"), ("Plymouth, Plymouth, Massachusetts", "Plymouth")):
        assert sb.map_town(name) == town, (name, sb.map_town(name))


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
    print(f"{len(TESTS) - failed if not want else ''} passed, {failed} failed" if not want else f"{failed} failed")
    sys.exit(1 if failed else 0)
