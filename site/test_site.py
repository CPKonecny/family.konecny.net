#!/usr/bin/env python3
"""Tests for site/checks.py and site/sitedata.py, and for the pages build.py makes with them.

    python3 site/test_site.py

Every name here is invented. Covers:

  * the consistency checks find what they say they find (dates in the wrong order, a parent too young, a person
    shown as living who cannot be, a title in a name, a town recorded many ways) and never make a living person
    or a child under 18 the subject of a finding;
  * the text helpers keep initials and abbreviations whole ("Mrs. G. A. Lund") and lose no words;
  * built from the export test's invented tree: the search index holds the living by name only and no child at all,
    "On this day" holds only people shown in full, a living relative's page is marked noindex, has no life summary
    and is not in the sitemap, and every research card has its own page.

The first two parts need only the standard library; the last needs jinja2 and markdown (site/requirements.txt)
and is skipped when they, or the export test's helpers, are missing.
"""
import datetime as dt
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import traceback
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import checks        # noqa: E402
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
                       (" Karel read (the) book", "Karel read (the) book")):
        assert sitedata._NOTE_WHO.sub("", note, count=1) == body, "only the author tag after a note's date is taken off"


def test_the_country_a_place_is_counted_under(_work):
    for name, country in (("Two Rivers, Manitowoc, Wisconsin, USA", "United States"), ("Brattleboro, VT", "United States"),
                          ("Mostiště, Rokycany, Bohemia", "Bohemia and Moravia"), ("Granby, Québec, Canada", "Canada"),
                          ("Henlow, Bedfordshire, England", "England"), ("Somewhere", "")):
        assert sitedata.country_of(name) == country, (name, sitedata.country_of(name))
    assert sitedata.slug("Štítná nad Vláří") == "stitna-nad-vlari"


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
