#!/usr/bin/env python3
"""Tests for tools/apply_proposals.py.

    python3 tools/test_apply_proposals.py              # against a built-in imitation of the Gramps Web API
    python3 tools/test_apply_proposals.py NAME ...     # only the tests whose names contain one of these words

The same tests can be run against a real Gramps Web API. Use a scratch tree, never the family's: the
tests add and delete people.

    APPLIER_TEST_API=http://127.0.0.1:5056/api APPLIER_TEST_USER=editor APPLIER_TEST_PASS=... \\
        python3 tools/test_apply_proposals.py

The imitation follows gramps-web-api 3.17 (the version on the server) in what the applier depends on:
an empty parent is "" on the way out; adding, changing or deleting a family rewrites the family lists
of its people; changing a person recomputes which birth and death are the main ones; the merge calls
behave as Gramps's own merges do. Where the imitation and the real thing could differ, the real run is
the judge; both were green on 16 Nov 2026 (applier 0.3.1).
"""
import contextlib
import copy
import importlib.util
import io
import json
import os
import random
import re
import sys
import tempfile
import time
import traceback
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
LIVE = os.environ.get("APPLIER_TEST_API")
USER = os.environ.get("APPLIER_TEST_USER", "tester")
PASSWORD = os.environ.get("APPLIER_TEST_PASS", "tester")
BASE = LIVE or "http://mock.invalid/api"

spec = importlib.util.spec_from_file_location("apply_proposals", os.environ.get("APPLIER_UNDER_TEST", HERE / "apply_proposals.py"))
ap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ap)

PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000001"
                    "e221bc330000000049454e44ae426082")


# ---------------------------------------------------------------- the imitation API
class Resp:
    def __init__(self, status, body=None):
        self.status_code, self._body = status, body if body is not None else {}
        self.text = body if isinstance(body, str) else json.dumps(self._body)

    def json(self):
        return self._body


def strip_class(x):
    if isinstance(x, dict):
        return {k: strip_class(v) for k, v in x.items() if k != "_class"}
    if isinstance(x, list):
        return [strip_class(v) for v in x]
    return x


class MockGramps:
    PREFIX = {"people": "I", "families": "F", "events": "E", "notes": "N", "citations": "C", "sources": "S",
              "places": "P", "repositories": "R", "media": "O", "tags": "T"}
    CLASS = {"people": "Person", "families": "Family", "events": "Event", "notes": "Note", "citations": "Citation",
             "sources": "Source", "places": "Place", "repositories": "Repository", "media": "Media", "tags": "Tag"}
    DATE = {"calendar": 0, "dateval": [0, 0, 0, False], "format": None, "modifier": 0, "newyear": 0, "quality": 0,
            "sortval": 0, "text": "", "year": 0}
    DEFAULTS = {
        "people": {"gender": 2, "private": False, "tag_list": [], "alternate_names": [], "attribute_list": [],
                   "citation_list": [], "event_ref_list": [], "family_list": [], "parent_family_list": [],
                   "note_list": [], "media_list": [], "birth_ref_index": -1, "death_ref_index": -1},
        "families": {"father_handle": None, "mother_handle": None, "type": "Unknown", "child_ref_list": [],
                     "event_ref_list": [], "citation_list": [], "note_list": [], "media_list": [], "attribute_list": [],
                     "tag_list": [], "private": False},
        "events": {"type": "Unknown", "description": "", "place": "", "citation_list": [], "note_list": [],
                   "media_list": [], "attribute_list": [], "tag_list": [], "private": False},
    }

    def __init__(self):
        self.db = {ep: {} for ep in self.PREFIX}
        self.count = {ep: 0 for ep in self.PREFIX}
        self.calls = []

    # ----- storage
    def canon(self, ep, obj):
        o = strip_class(copy.deepcopy(obj))
        for k, v in self.DEFAULTS.get(ep, {}).items():
            o.setdefault(k, copy.deepcopy(v))
        if ep == "families":
            for k in ("father_handle", "mother_handle"):
                o[k] = o.get(k) or None
        if ep == "events":
            o["date"] = {**self.DATE, **(o.get("date") or {})}
        if ep == "people":
            pn = o.setdefault("primary_name", {})
            for k, v in (("first_name", ""), ("surname_list", []), ("suffix", ""), ("call", ""), ("nick", ""), ("type", "Birth Name"), ("private", False)):
                pn.setdefault(k, v)
        return o

    def out(self, ep, o, backlinks=False):
        o = copy.deepcopy(o)
        if ep == "families":
            for k in ("father_handle", "mother_handle"):
                o[k] = o[k] or ""
        if backlinks:
            links = {}
            for kind, e2 in (("person", "people"), ("family", "families"), ("event", "events"), ("citation", "citations"),
                             ("source", "sources"), ("place", "places"), ("media", "media"), ("repository", "repositories")):
                hs = [x["handle"] for x in self.db[e2].values()
                      if any(r.get("ref") == o["handle"] for r in x.get("event_ref_list", [])) or o["handle"] in x.get("note_list", [])]
                if hs:
                    links[kind] = hs
            o["backlinks"] = links
        return o

    def birth_death(self, p):
        b = d = -1
        for i, r in enumerate(p.get("event_ref_list", [])):
            ev = self.db["events"].get(r["ref"])
            if ev and r.get("role", "Primary") == "Primary":
                if ev["type"] == "Birth" and b == -1: b = i
                elif ev["type"] == "Death" and d == -1: d = i
        p["birth_ref_index"], p["death_ref_index"] = b, d

    def txn(self, kind, ep, old, new):
        return {"type": kind, "_class": self.CLASS[ep], "handle": (new or old)["handle"], "old": old, "new": new}

    # ----- the calls
    def request(self, method, url, headers=None, params=None, json=None, data=None, **kw):
        assert url.startswith(BASE + "/"), url
        path = url[len(BASE) + 1:]
        self.calls.append((method, path))
        if not (headers or {}).get("Authorization"):
            return Resp(401, {"message": "no token"})
        parts = [x for x in path.split("/") if x]
        ep = parts[0]
        if ep not in self.db:
            return Resp(404)
        store = self.db[ep]
        params = params or {}
        if len(parts) == 4 and parts[2] == "merge" and method == "POST":
            return self.merge(ep, parts[1], parts[3], json or {})
        if len(parts) == 1 and method == "GET":
            if "gramps_id" in params:
                hits = [o for o in store.values() if o.get("gramps_id") == params["gramps_id"]]
                wanted = str(params.get("backlinks", "")).lower() in ("1", "true")
                return Resp(200, [self.out(ep, hits[0], backlinks=wanted)]) if hits else Resp(404)
            objs = [self.out(ep, o) for o in store.values()]
            page, size = int(params.get("page", 0)), int(params.get("pagesize", 20))
            return Resp(200, objs[(page - 1) * size: page * size] if page else objs)
        if len(parts) == 1 and method == "POST":
            if data is not None:
                json = {"desc": "", "path": "upload", "mime": (headers or {}).get("Content-Type"), "attribute_list": [], "tag_list": []}
            o = self.canon(ep, json)
            o["handle"] = o.get("handle") or ap.new_handle()
            if o["handle"] in store:
                return Resp(400, {"error": {"code": 400, "message": "Error while adding object"}})
            if not o.get("gramps_id"):
                while True:
                    gid = f"{self.PREFIX[ep]}{self.count[ep]:04d}"
                    self.count[ep] += 1
                    if not any(x.get("gramps_id") == gid for x in store.values()):
                        break
                o["gramps_id"] = gid
            elif any(x.get("gramps_id") == o["gramps_id"] for x in store.values()):
                return Resp(400, {"error": {"code": 400, "message": "Error while adding object"}})
            out = []
            if ep == "families":
                for h in (o["father_handle"], o["mother_handle"]):
                    if h:
                        per = self.db["people"][h]
                        if o["handle"] not in per["family_list"]: per["family_list"].append(o["handle"])
                        out.append(self.txn("update", "people", None, self.out("people", per)))
                for c in o["child_ref_list"]:
                    per = self.db["people"][c["ref"]]
                    if o["handle"] not in per["parent_family_list"]: per["parent_family_list"].append(o["handle"])
            store[o["handle"]] = o
            out.append(self.txn("add", ep, None, self.out(ep, o)))
            return Resp(201, out)
        if len(parts) != 2:
            return Resp(404)
        handle = parts[1]
        if handle not in store:
            return Resp(404, {"code": 404, "status": "Not Found"})
        if method == "GET":
            return Resp(200, self.out(ep, store[handle], backlinks=str(params.get("backlinks", "")).lower() in ("1", "true")))
        if method == "PUT":
            old, new = store[handle], self.canon(ep, json)
            new["handle"], new["gramps_id"] = handle, new.get("gramps_id") or old["gramps_id"]
            if ep == "families":
                for side in ("father_handle", "mother_handle"):
                    if old[side] != new[side]:
                        if old[side]:
                            lst = self.db["people"][old[side]]["family_list"]
                            if handle not in lst:
                                return Resp(400, {"error": {"code": 400, "message": "Error while updating object"}})
                            lst.remove(handle)
                        if new[side]:
                            self.db["people"][new[side]]["family_list"].append(handle)
                was, now = {c["ref"] for c in old["child_ref_list"]}, {c["ref"] for c in new["child_ref_list"]}
                for h in was - now:
                    lst = self.db["people"][h]["parent_family_list"]
                    if handle in lst: lst.remove(handle)
                for h in now - was:
                    lst = self.db["people"][h]["parent_family_list"]
                    if handle not in lst: lst.append(handle)
            if ep == "people":
                self.birth_death(new)
            store[handle] = new
            return Resp(200, [self.txn("update", ep, self.out(ep, old), self.out(ep, new))])
        if method == "DELETE":
            old = store.pop(handle)
            if ep == "families":
                for h in (old["father_handle"], old["mother_handle"]):
                    if h and handle in self.db["people"][h]["family_list"]:
                        self.db["people"][h]["family_list"].remove(handle)
                for c in old["child_ref_list"]:
                    lst = self.db["people"][c["ref"]]["parent_family_list"]
                    if handle in lst: lst.remove(handle)
            if ep == "events":
                for e2 in ("people", "families"):
                    for x in self.db[e2].values():
                        x["event_ref_list"] = [r for r in x.get("event_ref_list", []) if r["ref"] != handle]
                        if e2 == "people": self.birth_death(x)
            if ep == "notes":
                for e2 in ("people", "families", "events", "citations"):
                    for x in self.db[e2].values():
                        x["note_list"] = [h for h in x.get("note_list", []) if h != handle]
            return Resp(200, [self.txn("delete", ep, self.out(ep, old), None)])
        return Resp(405)

    def merge(self, ep, keep_h, drop_h, body):
        store = self.db[ep]
        if keep_h not in store or drop_h not in store:
            return Resp(404, {"error": {"code": 404, "message": "handle not found"}})
        keep, drop = store[keep_h], store[drop_h]

        def union(field, key=lambda x: json.dumps(x, sort_keys=True)):
            have = {key(x) for x in keep.get(field, [])}
            keep.setdefault(field, []).extend(x for x in drop.get(field, []) if key(x) not in have)

        if ep == "families":
            for side in ("father", "mother"):
                k, d, given = keep[f"{side}_handle"], drop[f"{side}_handle"], body.get(f"phoenix_{side}_handle")
                if k and d and k != d:
                    # the real API would merge the two people here; the applier must never ask for that
                    raise AssertionError(f"merge of families with different {side}s was sent to the API")
                if d and not k:
                    if given != d:
                        return Resp(409, {"error": {"code": 409, "message": "When merging people where one person doesn't exist, "
                                                    "that \"person\" must be the person that will be deleted from the database."}})
                    keep[f"{side}_handle"] = d
                    self.db["people"][d]["family_list"].append(keep_h)
            union("child_ref_list", key=lambda c: c["ref"])
            union("event_ref_list", key=lambda r: r["ref"])
            if keep["type"] == "Unknown":
                keep["type"] = drop["type"]
            for c in drop["child_ref_list"]:
                lst = self.db["people"][c["ref"]]["parent_family_list"]
                lst[:] = [keep_h if h == drop_h else h for h in lst]
                lst[:] = [h for i, h in enumerate(lst) if h not in lst[:i]]
            for h in (drop["father_handle"], drop["mother_handle"]):
                if h:
                    lst = self.db["people"][h]["family_list"]
                    lst[:] = [x for x in lst if x != drop_h]
        elif ep == "events":
            for e2 in ("people", "families"):
                for x in self.db[e2].values():
                    refs = x.get("event_ref_list", [])
                    if any(r["ref"] == drop_h for r in refs):
                        has_keep = any(r["ref"] == keep_h for r in refs)
                        x["event_ref_list"] = [dict(r, ref=keep_h) if r["ref"] == drop_h else r for r in refs
                                               if not (r["ref"] == drop_h and has_keep)]
                        if e2 == "people": self.birth_death(x)
        else:
            return Resp(404)
        for field in ("citation_list", "note_list", "tag_list"):
            union(field, key=lambda x: x)
        union("media_list", key=lambda m: m["ref"])
        union("attribute_list")
        keep["private"] = bool(keep.get("private") or drop.get("private"))
        del store[drop_h]
        if ep == "events":
            for x in self.db["people"].values():
                self.birth_death(x)
        return Resp(200, {})


# ---------------------------------------------------------------- plumbing shared by both ways of running
REAL_REQUEST, REAL_POST = requests.request, requests.post
MOCK = None
FAULTS = []          # (method, text the path must contain, status, body, how many requests to let through first)


def request(method, url, **kw):
    path = url[len(BASE) + 1:]
    for i, (m, part, status, body, skip) in enumerate(FAULTS):
        if m == method and part in path:
            if skip:
                FAULTS[i] = (m, part, status, body, skip - 1)
                continue
            FAULTS.pop(i)
            return Resp(status, body)
    if LIVE:
        return REAL_REQUEST(method, url, **kw)
    return MOCK.request(method, url, **kw)


def post(url, **kw):
    if url.endswith("/token/"):
        if LIVE:
            for _ in range(8):
                r = REAL_POST(url, **kw)
                if r.status_code != 429:
                    return r
                time.sleep(1.1)
            return r
        return Resp(200, {"access_token": "mock"})
    return request("POST", url, **kw)


requests.request, requests.post = request, post


class World:
    """Makes the people, families and events a test starts from, through the API itself."""

    def __init__(self):
        r = requests.post(f"{BASE}/token/", json={"username": USER, "password": PASSWORD})
        assert r.status_code == 200, r.text
        self.h = {"Authorization": f"Bearer {r.json()['access_token']}"}

    def send(self, method, path, **kw):
        r = requests.request(method, f"{BASE}/{path}", headers=self.h, **kw)
        assert r.status_code < 300, f"{method} {path}: {r.status_code} {r.text[:300]}"
        return r.json()

    def get(self, endpoint, handle, **params):
        r = requests.request("GET", f"{BASE}/{endpoint}/{handle}", headers=self.h, params=params)
        return r.json() if r.status_code == 200 else None

    def make(self, endpoint, obj):
        h = ap.new_handle()
        self.send("POST", f"{endpoint}/", json={**obj, "handle": h})
        return h

    def event(self, etype, ymd=None, place=None, modifier=0, **kw):
        e = {"_class": "Event", "type": etype, "description": "", "private": False, "citation_list": [], "tag_list": [], "note_list": []}
        if ymd:
            y, m, d = (list(ymd) + [0, 0])[:3]
            e["date"] = {"_class": "Date", "calendar": 0, "modifier": modifier, "quality": 0, "dateval": [d, m, y, False],
                         "text": "", "sortval": 0, "newyear": 0}
        if place:
            e["place"] = place
        e.update(kw)
        return self.make("events", e)

    def place(self, name):
        return self.make("places", {"_class": "Place", "title": name, "name": {"_class": "PlaceName", "value": name, "lang": ""},
                                    "place_type": "Unknown", "private": False, "tag_list": []})

    def person(self, first, surname, gender="M", born=1850, died=None, private=False, events=()):
        """Returns (handle, Ancestry ID). born/died: a year, a (y, m, d), or None for no such event."""
        anc = "9" + "".join(random.choice("0123456789") for _ in range(11))
        refs = []
        for etype, when in (("Birth", born), ("Death", died)):
            if when:
                refs.append({"_class": "EventRef", "ref": self.event(etype, (when,) if isinstance(when, int) else when),
                             "role": "Primary", "private": False})
        refs += [{"_class": "EventRef", "ref": h, "role": "Primary", "private": False} for h in events]
        p = {"_class": "Person", "gender": ap.GENDER[gender], "private": private, "tag_list": [],
             "primary_name": ap.name_obj(first, surname, "Birth Name"), "alternate_names": [],
             "attribute_list": [ap.attr("Ancestry ID", anc)], "citation_list": [], "event_ref_list": refs,
             "birth_ref_index": 0 if born else -1, "death_ref_index": (1 if born else 0) if died else -1}
        h = self.make("people", p)
        if events:                                      # let the API settle which birth and death are the main ones
            self.send("PUT", f"people/{h}", json=self.get("people", h))
        return h, anc

    def family(self, father=None, mother=None, children=(), **kw):
        f = {"_class": "Family", "father_handle": father, "mother_handle": mother, "type": "Unknown",
             "child_ref_list": [{"_class": "ChildRef", "ref": c, "frel": "Birth", "mrel": "Birth", "private": False} for c in children],
             "event_ref_list": [], "private": False, "tag_list": []}
        f.update(kw)
        return self.make("families", f)

    def note(self, text, on=None, private=False):
        """A note, attached to a person if one is given."""
        h = self.make("notes", {"_class": "Note", "text": {"_class": "StyledText", "string": text, "tags": []}, "type": "Research",
                                "format": 0, "private": private, "tag_list": []})
        if on:
            p = self.get("people", on)
            p["note_list"] = p.get("note_list", []) + [h]
            self.send("PUT", f"people/{on}", json=p)
        return h

    def gid(self, endpoint, handle):
        return self.get(endpoint, handle)["gramps_id"]

    def families_of(self, handle):
        return [f for f in self.send("GET", "families/", params={"page": 1, "pagesize": 2000})
                if handle in (f["father_handle"], f["mother_handle"])]

    def events_of(self, handle, etype=None):
        evs = [self.get("events", r["ref"]) for r in self.get("people", handle)["event_ref_list"]]
        return [e for e in evs if etype is None or e["type"] == etype]

    def by_anc(self, anc):
        for p in self.send("GET", "people/", params={"page": 1, "pagesize": 5000}):
            if any(a.get("type") == "Ancestry ID" and str(a.get("value")) == str(anc) for a in p.get("attribute_list", [])):
                return p
        return None

    def by_local(self, local_id):
        for p in self.send("GET", "people/", params={"page": 1, "pagesize": 5000}):
            if any(a.get("type") == "Local ID" and str(a.get("value")) == str(local_id) for a in p.get("attribute_list", [])):
                return p
        return None


class Box:
    """A proposals folder of its own for one test, and the applier pointed at it."""

    def __init__(self):
        self.dir = Path(tempfile.mkdtemp(prefix="applier-test-"))
        ap.set_root(self.dir / "proposals")
        ap.APPROVALS = self.dir / "home" / "approved-proposals.txt"
        ap.LOCK = self.dir / "home" / "applier.lock"
        ap.BASE = BASE
        ap.DIRECT_ROOT = "none"                # no direct line unless a test names whose
        os.environ["GRAMPS_USER"], os.environ["GRAMPS_PASS"] = USER, PASSWORD
        for d in (ap.INBOX, ap.APPLIED, ap.REJECTED, ap.VALID, ap.HELD, ap.UNDO):
            d.mkdir(parents=True, exist_ok=True)
        self.n = 0

    def file(self, action, name=None, **fields):
        """Write one proposal to the inbox; returns its name without .json."""
        self.n += 1
        name = name or f"{self.n:03d}-{action}"
        p = {"proposal_version": 1, "agent": "karel", "action": action, "reasoning": "test reason", "ancestry_attached": True}
        if action in ap.CLAIMS and "citation" not in fields and "confidence" not in fields:
            p["citation"] = cit()               # a claim needs a rating; tests that mean otherwise say citation=None
        p.update(fields)
        p = {k: v for k, v in p.items() if not (k == "citation" and v is None)}
        (ap.INBOX / f"{name}.json").write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
        return name

    def run(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                ap.main(list(argv))
            except SystemExit as ex:
                if ex.code not in (None, 0):
                    print(f"EXIT {ex.code}")
        return out.getvalue()

    def approve_all(self):
        self.run("--held")
        return self.run("--approve", "all")

    def where(self, name):
        for d in (ap.INBOX, ap.HELD, ap.APPLIED, ap.REJECTED):
            if (d / f"{name}.json").exists():
                return d.name
        return None

    def reason(self, name):
        f = ap.REJECTED / f"{name}.reason.txt"
        return f.read_text() if f.exists() else ""


def cit(tier="index", confidence=2, **kw):
    return {"source_title": "Test index of deaths", "page": "entry 1", "confidence": confidence, "tier": tier, **kw}


def anc_id():
    return "8" + "".join(random.choice("0123456789") for _ in range(11))


def new_person(anc, first="Test", surname="Person", gender="M", **kw):
    return {"ancestry_id": anc, "first_name": first, "surname": surname, "gender": gender, **kw}


def eq(got, want, what=""):
    assert got == want, f"{what}: got {got!r}, wanted {want!r}"


def has(text, part):
    assert part in text, f"{part!r} not in:\n{text}"


def lacks(text, part):
    assert part not in text, f"{part!r} unexpectedly in:\n{text}"


# ---------------------------------------------------------------- additions (what the applier did before, plus fixes)
def test_add_person_into_existing_family(w, b):
    fa, fa_anc = w.person("Felix", "Elder", "M", born=1850)
    mo, mo_anc = w.person("Anna", "Elder", "F", born=1855)
    fam = w.family(fa, mo)
    kid = anc_id()
    name = b.file("add_person", person=new_person(kid, "Ernest", "Elder", birth={"date": "1880-05-02", "place": "Testville, Wisconsin"},
                                                  death={"date": "1950"}, married_surname=None, suffix="Jr."),
                  relations={"father_ancestry_id": fa_anc, "mother_ancestry_id": mo_anc}, citation=cit())
    out = b.run()
    has(out, "APPLIED"); eq(b.where(name), "applied")
    p = w.by_anc(kid)
    eq(p["primary_name"]["first_name"], "Ernest"); eq(p["primary_name"]["suffix"], "Jr.")
    eq(p["parent_family_list"], [fam], "child is in the existing couple family")
    eq([c["ref"] for c in w.get("families", fam)["child_ref_list"]], [p["handle"]])
    eq(len(w.families_of(fa)), 1, "no second family was made")
    births = w.events_of(p["handle"], "Birth")
    eq(len(births), 1); eq(births[0]["date"]["dateval"][:3], [2, 5, 1880])
    eq(len(p["citation_list"]), 1)
    eq(len(p["tag_list"]), 2, "agent tags")


def test_one_parent_family_is_reused_on_a_later_run(w, b):
    """The API returns an empty parent as "": before 0.3.0 that made every later run add another father-only family."""
    fa, fa_anc = w.person("Anton", "Single", "M", born=1866)
    k1, k2 = anc_id(), anc_id()
    b.file("add_person", person=new_person(k1, "Lillian", "Single", "F", birth={"date": "1895"}), relations={"father_ancestry_id": fa_anc})
    has(b.run(), "APPLIED")
    b.file("add_person", person=new_person(k2, "Ella", "Single", "F", birth={"date": "1900"}), relations={"father_ancestry_id": fa_anc})
    has(b.run(), "APPLIED")
    fams = w.families_of(fa)
    eq(len(fams), 1, "one father-only family")
    eq(len(fams[0]["child_ref_list"]), 2)
    eq(w.get("people", fa)["family_list"], [fams[0]["handle"]])


def test_no_second_event_in_the_same_batch(w, b):
    """A person added with a birth, and the same birth filed again as an event in the same run: one event, two citations."""
    fa, fa_anc = w.person("Old", "Batch", "M", born=1840)
    kid = anc_id()
    b.file("add_person", person=new_person(kid, "Ruth", "Batch", "F", birth={"date": "1870-06-09"}, death={"date": "1940-01-02"}),
           relations={"father_ancestry_id": fa_anc}, citation=cit())
    b.file("add_event", subject={"ancestry_id": kid}, event={"type": "Birth", "date": "1870-06-09"}, citation=cit(page="entry 2"))
    b.file("add_event", subject={"ancestry_id": kid}, event={"type": "Death", "date": "1940-01-02", "place": "Testville"}, citation=cit(page="entry 3"))
    b.file("add_event", subject={"ancestry_id": kid}, event={"type": "Death", "date": "1940-01-02"}, citation=cit(page="entry 4"))
    out = b.run()
    eq(out.count("APPLIED"), 4, out)
    p = w.by_anc(kid)
    eq(len(w.events_of(p["handle"], "Birth")), 1); eq(len(w.events_of(p["handle"], "Death")), 1)
    eq(len(w.events_of(p["handle"], "Birth")[0]["citation_list"]), 2)
    eq(len(w.events_of(p["handle"], "Death")[0]["citation_list"]), 3)


def test_placeholder_and_year_only_events_are_filled_in(w, b):
    empty_death = w.event("Death")
    per, anc = w.person("Norman", "Placeholder", "M", born=1830, events=[empty_death])
    b.file("add_event", subject={"ancestry_id": anc}, event={"type": "Death", "date": "1901-09-20", "place": "Oconomowoc"}, citation=cit())
    b.file("add_event", subject={"ancestry_id": anc}, event={"type": "Birth", "date": "1830-10-10"}, citation=cit(page="entry 2"))
    b.file("add_event", subject={"ancestry_id": anc}, event={"type": "Residence", "date": "1880"}, citation=cit(page="entry 3"))
    out = b.run()
    eq(out.count("APPLIED"), 3, out)
    deaths = w.events_of(per, "Death")
    eq(len(deaths), 1, "the empty death was filled, not doubled"); eq(deaths[0]["handle"], empty_death)
    eq(deaths[0]["date"]["dateval"][:3], [20, 9, 1901])
    births = w.events_of(per, "Birth")
    eq(len(births), 1, "the year-only birth was sharpened"); eq(births[0]["date"]["dateval"][:3], [10, 10, 1830])
    p = w.get("people", per)
    eq(w.get("events", p["event_ref_list"][p["death_ref_index"]]["ref"])["date"]["dateval"][2], 1901, "main death has the date")
    eq(len(w.events_of(per, "Residence")), 1)


def test_different_dates_are_kept_apart(w, b):
    per, anc = w.person("Josef", "Conflict", "M", born=(1850, 3, 12), died=1914)
    b.file("add_event", subject={"ancestry_id": anc}, event={"type": "Birth", "date": "1850-05-19"}, citation=cit())
    b.file("add_event", subject={"ancestry_id": anc}, event={"type": "Death", "date": "1915-02-01"}, citation=cit(page="entry 2"))
    eq(b.run().count("APPLIED"), 2)
    eq(len(w.events_of(per, "Birth")), 2, "a birth with another date is evidence, not a duplicate")
    eq(len(w.events_of(per, "Death")), 2)


def test_add_family_links_people_and_refuses_unknown_ids(w, b):
    mo, mo_anc = w.person("Mary", "Weihler", "F", born=1855)
    k1, a1 = w.person("Oscar", "Toepel", "M", born=1882)
    k2, a2 = w.person("Alfred", "Toepel", "M", born=1888)
    ok = b.file("add_family", family={"mother_ancestry_id": mo_anc, "children_ancestry_ids": [a1, a2]})
    bad = b.file("add_family", family={"father_ancestry_id": "123", "mother_ancestry_id": mo_anc, "children_ancestry_ids": [a1]})
    out = b.run()
    eq(b.where(ok), "applied"); eq(b.where(bad), "rejected", out)
    has(b.reason(bad), "father_ancestry_id not found")
    fams = w.families_of(mo)
    eq(len(fams), 1); eq({c["ref"] for c in fams[0]["child_ref_list"]}, {k1, k2})
    eq(w.get("people", k2)["parent_family_list"], [fams[0]["handle"]])
    again = b.file("add_family", family={"mother_ancestry_id": mo_anc, "children_ancestry_ids": [a1, a2]})
    b.run()
    eq(b.where(again), "applied"); eq(len(w.families_of(mo)), 1, "filing it again changes nothing")


def test_notes_citations_media(w, b):
    per, anc = w.person("Noted", "Person", "F", born=1850, died=1900)
    death = w.gid("events", w.events_of(per, "Death")[0]["handle"])
    n1 = b.file("add_note", subject={"ancestry_id": anc}, ancestry_attached=False,
                note={"type": "Research", "text": "RESEARCH SUMMARY — a test", "tier": "ai-draft"})
    n2 = b.file("add_note", subject={"gramps_id": w.gid("people", per)}, note="a plain note")
    n3 = b.file("add_note", subject={"ancestry_id": anc}, ancestry_attached=False, note="needs the Ancestry flag")
    c1 = b.file("add_citation", subject={"ancestry_id": anc}, event_gramps_id=death,
                citation=cit(transcription="as written", source_title="Parish register of Testville", repository="Test archive, Brno",
                             date="1900-01-02", url="https://example.org/x", author="A", pubinfo="P"))
    c2 = b.file("add_citation", subject={"ancestry_id": anc}, citation=cit(tier="index", confidence=4))
    (ap.INBOX / "page.png").write_bytes(PNG)
    m1 = b.file("add_media", subject={"ancestry_id": anc}, citation=cit(tier="record", confidence=4, image="page.png"))
    out = b.run()
    for name, place in ((n1, "applied"), (n2, "applied"), (n3, "rejected"), (c1, "applied"), (c2, "rejected"), (m1, "applied")):
        eq(b.where(name), place, f"{name}\n{out}")
    has(b.reason(c2), "too high"); has(b.reason(n3), "ancestry_attached")
    p = w.get("people", per)
    eq(len(p["note_list"]), 2)
    texts = sorted(w.get("notes", h)["text"]["string"] for h in p["note_list"])
    assert any("RESEARCH SUMMARY — a test\n\nTier: ai-draft" in t for t in texts), texts
    eq([w.get("notes", h)["private"] for h in p["note_list"]], [False, False])
    hidden = b.file("add_note", subject={"ancestry_id": anc}, note={"text": "names somebody living", "private": True})
    b.run(); eq(b.where(hidden), "applied")
    eq(w.get("notes", w.get("people", per)["note_list"][-1])["private"], True, "a note filed private is private")
    eq(len(w.events_of(per, "Death")[0]["citation_list"]), 1)
    eq(len(p["media_list"]), 1)
    assert (ap.APPLIED / "page.png").exists() and not (ap.INBOX / "page.png").exists()


def test_rejections(w, b):
    fa, fa_anc = w.person("Known", "Father", "M", born=1850)
    cases = {
        b.file("add_person", person=new_person(anc_id(), "Alone", "Nobody", birth={"date": "1880"})): "not linked to anyone",
        b.file("add_person", person=new_person(fa_anc, "Known", "Father"), relations={"spouse_ancestry_id": fa_anc}): "already exists",
        b.file("add_person", person=new_person(anc_id(), "X", "Y"), relations={"father_ancestry_id": "555"}): "not in Gramps",
        b.file("add_person", person=new_person(anc_id(), "X", "Y", "Q"), relations={"father_ancestry_id": fa_anc}): "gender",
        b.file("add_person", person=new_person(anc_id(), "X", "Y"), relations={"father_ancestry_id": fa_anc, "father_rel": "Godfather"}): "father_rel",
        b.file("add_event", subject={"ancestry_id": fa_anc}, event={"type": "Death", "date": "1900"}, citation=None, confidence=2): "citation missing",
        b.file("update_person", subject={"ancestry_id": fa_anc}, set={"nickname": "N"}, citation=None): "confidence missing",
        b.file("add_event", subject={"ancestry_id": fa_anc}, event={"type": "Death", "date": "1900"}, citation=cit(), confidence=3): "two ratings",
        b.file("add_event", subject={"ancestry_id": fa_anc}, event={"type": "Death", "date": "1900"}, confidence=3,
               citation={"source_title": "Test index", "page": "1", "tier": "index"}): "confidence 3 too high for tier index",
        b.file("add_event", subject={"ancestry_id": fa_anc}, event={"type": "Death", "date": "1900"}, citation=cit(), confidence=7): "whole number from 0",
        b.file("add_event", subject={"ancestry_id": "777"}, event={"type": "Death"}, citation=cit()): "subject not found",
        b.file("add_event", subject={"ancestry_id": fa_anc}, event={"type": "Death"}, citation=cit(tier="record", confidence=4)): "requires an image",
        b.file("add_note", subject={"ancestry_id": fa_anc}): "note missing",
        b.file("remove_person", subject={"ancestry_id": fa_anc}): "not supported",
        b.file("add_person", person=["not", "an", "object"]): "malformed",
        b.file("add_event", subject={"ancestry_id": fa_anc}, event={"type": "Death"}, citation=cit(), reasoning=""): "reasoning missing",
    }
    (ap.INBOX / "broken.json").write_text("{not json")
    (ap.INBOX / "list.json").write_text("[1, 2]")
    (ap.INBOX / "utf16.json").write_text('{"proposal_version": 1}', encoding="utf-16")
    out = b.run()
    for name, why in cases.items():
        eq(b.where(name), "rejected", f"{name}\n{out}")
        has(b.reason(name), why)
    eq(b.where("broken"), "rejected"); eq(b.where("list"), "rejected"); eq(b.where("utf16"), "rejected")
    lacks(out, "APPLIED"); lacks(out, "Traceback")
    # a file that Windows saved with a byte-order mark in front is read like any other
    good = json.dumps({"proposal_version": 1, "agent": "karel", "action": "add_event", "reasoning": "r", "ancestry_attached": True,
                       "subject": {"ancestry_id": fa_anc}, "event": {"type": "Death", "date": "1900"}, "citation": cit()})
    (ap.INBOX / "with-bom.json").write_bytes(b"\xef\xbb\xbf" + good.encode("utf-8"))
    has(b.run(), "APPLIED"); eq(b.where("with-bom"), "applied")


def test_spouse_named_by_only_one_of_two_new_people(w, b):
    fa, fa_anc = w.person("Father", "Inlaw", "M", born=1820)
    h, wf = anc_id(), anc_id()
    b.file("add_person", name="001-husband", person=new_person(h, "John", "Kliment", "M", birth={"date": "1850"}),
           relations={"spouse_ancestry_id": wf})
    b.file("add_person", name="002-wife", person=new_person(wf, "Ella", "Inlaw", "F", birth={"date": "1852"}),
           relations={"father_ancestry_id": fa_anc})
    out = b.run()
    eq(out.count("APPLIED"), 2, out); lacks(out, "WARNING")
    fams = w.families_of(w.by_anc(h)["handle"])
    eq(len(fams), 1); eq(fams[0]["mother_handle"], w.by_anc(wf)["handle"]); eq(fams[0]["father_handle"], w.by_anc(h)["handle"])


def test_spouse_who_never_arrives_is_reported(w, b):
    fa, fa_anc = w.person("Father", "Lone", "M", born=1820)
    h, wf = anc_id(), anc_id()
    b.file("add_person", name="001-husband", person=new_person(h, "John", "Lone", "M", birth={"date": "1850"}),
           relations={"spouse_ancestry_id": wf, "father_ancestry_id": fa_anc})
    b.file("add_person", name="002-wife", person=new_person(wf, "Ella", "Gone", "Z", birth={"date": "1852"}), relations={"spouse_ancestry_id": h})
    out = b.run()
    eq(b.where("001-husband"), "applied"); eq(b.where("002-wife"), "rejected")
    has(out, "WARNING")                                     # they named each other, so he went in before she failed


def test_a_spouse_who_is_refused_takes_the_other_with_them(w, b):
    """Only one names the other: the one named goes first, and if that one fails the other is rejected too."""
    fa, fa_anc = w.person("Father", "Order", "M", born=1820)
    h, wf = anc_id(), anc_id()
    b.file("add_person", name="001-husband", person=new_person(h, "John", "Order", "M", birth={"date": "1850"}),
           relations={"spouse_ancestry_id": wf})
    b.file("add_person", name="002-wife", person=new_person(wf, "Ella", "Order", "Z", birth={"date": "1852"}),
           relations={"father_ancestry_id": fa_anc})
    out = b.run()
    eq(b.where("002-wife"), "rejected", out); eq(b.where("001-husband"), "rejected", out)
    has(b.reason("001-husband"), "was not applied"); lacks(out, "WARNING"); lacks(out, "APPLIED")


def test_marriage_goes_on_the_family(w, b):
    hu, hu_anc = w.person("Hus", "Band", "M", born=1850)
    wi, wi_anc = w.person("Wi", "Fe", "F", born=1852)
    fam = w.family(hu, wi)
    b.file("add_event", subject={"ancestry_id": hu_anc}, spouse={"ancestry_id": wi_anc},
           event={"type": "Marriage", "date": "1875-06-26", "place": "Kewaunee"}, citation=cit())
    b.file("add_event", subject={"ancestry_id": wi_anc}, spouse={"ancestry_id": hu_anc},
           event={"type": "Marriage", "date": "1875-06-26"}, citation=cit(page="entry 2"))
    eq(b.run().count("APPLIED"), 2)
    refs = w.get("families", fam)["event_ref_list"]
    eq(len(refs), 1, "one marriage event"); eq(len(w.get("events", refs[0]["ref"])["citation_list"]), 2)


def test_dry_run_writes_nothing(w, b):
    fa, fa_anc = w.person("Dry", "Run", "M", born=1850)
    before = json.dumps(w.get("people", fa), sort_keys=True)
    name = b.file("add_person", person=new_person(anc_id(), "Kid", "Run", birth={"date": "1880"}), relations={"father_ancestry_id": fa_anc}, citation=cit())
    b.file("add_event", subject={"ancestry_id": fa_anc}, event={"type": "Death", "date": "1900"}, citation=cit())
    held = b.file("update_person", subject={"ancestry_id": fa_anc}, set={"surname": "Ran"}, citation=cit(confidence=1))
    out = b.run("--dry-run")
    eq(out.count("WOULD APPLY"), 2, out); has(out, "WOULD HOLD"); has(out, "planned")
    eq(json.dumps(w.get("people", fa), sort_keys=True), before)
    eq(b.where(name), "inbox"); eq(b.where(held), "inbox")
    eq(w.families_of(fa), [])


def test_adoption_and_private_on_a_new_person(w, b):
    fa, fa_anc = w.person("Felix", "Adopter", "M", born=1851)
    mo, mo_anc = w.person("Clara", "Adopter", "F", born=1853)
    fam = w.family(fa, mo)
    kid = anc_id()
    name = b.file("add_person", person=new_person(kid, "Tomas", "Adopter", birth={"date": "1894", "place": "Lisbon"},
                                                  death={"date": "1921-07-02"}, private=True),
                  relations={"father_ancestry_id": fa_anc, "mother_ancestry_id": mo_anc, "father_rel": "Adopted", "mother_rel": "Adopted"})
    out = b.run()
    eq(b.where(name), "held", out); has(out, "adds a private person")
    listing = b.run("--held")
    has(listing, "ADD PERSON  Tomas Adopter"); has(listing, "[private]"); has(listing, "adopted by both")
    has(listing, "Felix Adopter (1851–) × "); has(listing, "born 1894 in Lisbon")
    has(b.run("--approve", "all"), "APPLIED")
    p = w.by_anc(kid)
    eq(p["private"], True)
    eq([e["private"] for e in w.events_of(p["handle"])], [True, True], "the events of a private person are private too")
    ref = w.get("families", fam)["child_ref_list"][0]
    eq((ref["frel"], ref["mrel"]), ("Adopted", "Adopted"))
    eq(w.get("families", fam)["private"], False, "the parents' family does not become private")



def test_the_family_of_a_private_couple_is_private(w, b):
    """22 Nov 2026: when the second of a new couple was added, the applier made their family public, and the add_family
    that followed reused it and dropped its "private": true (and the marriage's). The shape of a real batch; invented names."""
    fa, fa_anc = w.person("Orrin", "Brook", "M", born=1924, died=2006)
    mo, mo_anc = w.person("Hedda", "Brook", "F", born=1925, died=1993)
    parents = w.family(fa, mo)
    son, wife = anc_id(), anc_id()
    b.file("add_person", name="001-son", person=new_person(son, "Mattias", "Brook", "M", birth={"date": "1951"}, private=True),
           citation=cit())
    b.file("add_person", name="002-wife", person=new_person(wife, "Ilse", "Varga", "F", private=True),
           relations={"spouse_ancestry_id": son}, citation=cit())
    b.file("add_family", name="003-couple", family={"father_ancestry_id": son, "mother_ancestry_id": wife, "private": True,
                                                    "marriage": {"date": "1990"}}, citation=cit())
    b.file("update_family", name="004-son", family={"gramps_id": w.gid("families", parents)}, add_children=[{"ancestry_id": son}],
           citation=cit())
    b.run()
    has(b.run("--held"), "[private]")
    out = b.run("--approve", "all")
    eq(out.count("APPLIED"), 4, out)
    fams = w.families_of(w.by_anc(son)["handle"])
    eq(len(fams), 1, "one family for the couple")
    eq(fams[0]["private"], True, "the couple's family is private")
    eq([w.get("events", r["ref"])["private"] for r in fams[0]["event_ref_list"]], [True], "and so is their marriage")
    eq(w.get("families", parents)["private"], False, "the public parents' family stays public")
    eq([c["ref"] for c in w.get("families", parents)["child_ref_list"]], [w.by_anc(son)["handle"]])


def test_a_private_partner_makes_a_new_family_private(w, b):
    """A new private husband for someone already in the tree, and the parents a new child names when one is private:
    left public, either family would show on the site with a blank partner."""
    pub, pub_anc = w.person("Ruthanne", "Calder", "F", born=None)
    hus = anc_id()
    b.file("add_person", name="001-husband", person=new_person(hus, "Tobias", "Hale", "M", private=True),
           relations={"spouse_ancestry_id": pub_anc}, citation=cit())
    dad, dad_anc = w.person("Edwin", "Marsh", "M", born=1949, died=2008)
    mum, kid = anc_id(), anc_id()
    b.file("add_person", name="002-mother", person=new_person(mum, "Wilma", "Marsh", "F", private=True), citation=cit())
    b.file("add_person", name="003-child", person=new_person(kid, "Selma", "Marsh", "F", private=True),
           relations={"father_ancestry_id": dad_anc, "mother_ancestry_id": mum}, citation=cit())
    b.run()
    out = b.approve_all()
    eq(out.count("APPLIED"), 3, out)
    eq([f["private"] for f in w.families_of(pub)], [True], "the public wife and her private husband")
    eq([f["private"] for f in w.families_of(dad)], [True], "the father and the private mother of his child")


def test_private_on_a_family_from_before_is_refused(w, b):
    """An add_family may not quietly leave out what it asks for: "private": true on a family that was in the tree before
    the run is set_private's job, so the file is rejected with that reason, and nothing of it stays."""
    hu, hu_anc = w.person("Old", "Husband", "M", born=1850, died=1920)
    wi, wi_anc = w.person("Old", "Wife", "F", born=1852, died=1925)
    fam = w.family(hu, wi)
    name = b.file("add_family", family={"father_ancestry_id": hu_anc, "mother_ancestry_id": wi_anc, "private": True,
                                        "marriage": {"date": "1875"}}, citation=cit())
    b.run()
    b.approve_all()
    eq(b.where(name), "rejected"); has(b.reason(name), "set_private")
    eq((w.get("families", fam)["private"], w.get("families", fam)["event_ref_list"]), (False, []), "nothing half done")


# ---------------------------------------------------------------- children under 18
def _tag_handle(w, name):
    for t in w.send("GET", "tags/", params={"page": 1, "pagesize": 500}):
        if t.get("name") == name:
            return t["handle"]
    return None


def _ago(years, days=0):
    from datetime import date, timedelta
    t = date.today()
    try:
        d = t.replace(year=t.year - years)
    except ValueError:
        d = t.replace(year=t.year - years, day=28)
    d -= timedelta(days=days)
    return (d.year, d.month, d.day)


def test_children_under_18_are_tagged_and_untagged(w, b):
    """Invented names. Full dates, a year alone, a death, no birth at all, a private child, and someone who turned 18."""
    from datetime import date
    yr = date.today().year
    kid, _ = w.person("Pia", "Lindqvist", "F", born=_ago(10))
    teen_year, _ = w.person("Oskar", "Lindqvist", "M", born=yr - 17)          # a year alone: counts as 31 December
    adult_year, _ = w.person("Edda", "Lindqvist", "F", born=yr - 19)
    almost, _ = w.person("Rune", "Lindqvist", "M", born=_ago(18, days=-3))    # turns 18 in three days
    just18, _ = w.person("Siv", "Lindqvist", "F", born=_ago(18))              # 18 today
    gone, _ = w.person("Tove", "Lindqvist", "F", born=_ago(9), died=_ago(2))
    nobirth, _ = w.person("Ulf", "Lindqvist", "M", born=None)
    hidden, _ = w.person("Vera", "Lindqvist", "F", born=_ago(6), private=True)
    dry = b.run("--dry-run")
    has(dry, "WOULD TAG minor: ")
    eq(_tag_handle(w, "minor"), None, "a dry run makes no tag")
    out = b.run()
    has(out, "minors: 4 tagged, 0 untagged")
    tag = _tag_handle(w, "minor")
    tagged = {h for h in (kid, teen_year, adult_year, almost, just18, gone, nobirth, hidden) if tag in w.get("people", h)["tag_list"]}
    eq(tagged, {kid, teen_year, almost, hidden}, "who is tagged")
    # someone tagged earlier who is now an adult loses the tag; the next run changes nothing more
    p = w.get("people", adult_year); p["tag_list"] = p["tag_list"] + [tag]; w.send("PUT", f"people/{adult_year}", json=p)
    has(b.run(), "minors: 0 tagged, 1 untagged")
    eq(tag in w.get("people", adult_year)["tag_list"], False)
    lacks(b.run(), "minors:")
    report = b.run("--minors")
    has(report, "4 people may be under 18"); has(report, "Pia Lindqvist"); has(report, "[private]"); has(report, "The tags are up to date.")
    lacks(report, "Edda Lindqvist")
    lacks(report, "no birth date")
    # a child with no birth date can't be judged, so --minors lists them; not one whose parent's dates rule it out,
    # and not someone who is nobody's child in the tree (a spouse who married in)
    dad, _ = w.person("Gunnar", "Lindqvist", "M", born=yr - 40)
    unsure, _ = w.person("Liv", "Lindqvist", "F", born=None)
    old_dad, _ = w.person("Harald", "Lindqvist", "M", born=1900)
    old_kid, _ = w.person("Maj", "Lindqvist", "F", born=None)
    w.family(dad, None, [unsure])
    w.family(old_dad, None, [old_kid])
    report = b.run("--minors")
    has(report, "1 more has no birth date"); has(report, "Liv Lindqvist"); has(report, "(shown by name now)")
    lacks(report, "Maj Lindqvist"); lacks(report, "Ulf Lindqvist")
    lacks(b.run(), "minors:")                                   # nothing to tag: the rule leaves them alone


def test_a_child_is_tagged_the_moment_it_is_added(w, b):
    from datetime import date
    yr = date.today().year
    fa, fa_anc = w.person("Arvid", "Holm", "M", born=yr - 40)
    child, grown = anc_id(), anc_id()
    b.file("add_person", name="001-child", person=new_person(child, "Ines", "Holm", "F", birth={"date": str(yr - 8)}),
           relations={"father_ancestry_id": fa_anc}, citation=cit())
    b.file("add_person", name="002-grown", person=new_person(grown, "Jon", "Holm", "M", birth={"date": str(yr - 25)}),
           relations={"father_ancestry_id": fa_anc}, citation=cit())
    b.run()
    has(b.approve_all(), "APPLIED")
    tag = _tag_handle(w, "minor")
    eq(tag in w.by_anc(child)["tag_list"], True, "the child")
    eq(tag in w.by_anc(grown)["tag_list"], False, "the adult")

# ---------------------------------------------------------------- the approval gate
def test_changes_wait_for_approval(w, b):
    """0.4.0: a change rated 2 or more goes in at once, with its caveat and an undo; one rated 0 or 1 waits."""
    per, anc = w.person("Joann", "Unknown", "F", born=1834, died=1918)
    other, other_anc = w.person("Quick", "Change", "M", born=1834, died=1900)
    now = b.file("update_person", subject={"ancestry_id": other_anc}, set={"nickname": "Q"}, citation=cit(page="p. 9"),
                 caveats="Only the 1880 census gives the nickname.")
    name = b.file("update_person", subject={"ancestry_id": anc}, set={"first_name": "JoAnn", "surname": "LaMotte", "married_surname": "Wood"},
                  citation=cit(confidence=1))
    out = b.run()
    eq(b.where(now), "applied", out); eq(w.get("people", other)["primary_name"]["nick"], "Q")
    assert (ap.UNDO / f"{now}.undo.json").exists()
    c = w.get("citations", w.get("people", other)["citation_list"][0])
    texts = [w.get("notes", h)["text"]["string"] for h in c["note_list"]]
    assert any(t.startswith("Caveat (karel, ") and t.endswith("Only the 1880 census gives the nickname.") for t in texts), texts
    eq(c["confidence"], 2)
    has(out, "HOLD"); eq(b.where(name), "held"); has(out, "is rated 1 (low)")
    eq(w.get("people", per)["primary_name"]["first_name"], "Joann", "nothing changed yet")
    assert (ap.HELD / "_WAITING.txt").exists()
    lacks(b.run(), "HOLD")                                   # a later run does not repeat itself
    eq(b.where(name), "held")
    has(b.run("--approve", "all"), "Nothing approved")       # 'all' means what --held showed, and it has shown nothing yet
    listing = b.run("--held")
    has(listing, "CHANGE PERSON"); has(listing, "Joann Unknown  →  JoAnn LaMotte"); has(listing, "adds the married name Wood")
    has(listing, "rated 1 (low)")
    out = b.run("--approve", "all")
    has(out, "APPLIED"); eq(b.where(name), "applied")
    p = w.get("people", per)
    eq(ap.name_text(p["primary_name"]), "JoAnn LaMotte")
    eq([(n["type"], ap.name_text(n)) for n in p["alternate_names"]], [("Married Name", "JoAnn Wood")])
    assert (ap.UNDO / f"{name}.undo.json").exists()
    assert not (ap.HELD / "_WAITING.txt").exists()


def test_an_edit_after_approval_must_be_approved_again(w, b):
    per, anc = w.person("Edit", "After", "M", born=1834)
    name = b.file("update_person", subject={"ancestry_id": anc}, set={"surname": "Before"}, citation=cit(confidence=1))
    b.run(); b.run("--held")
    f = ap.HELD / f"{name}.json"
    ap.APPROVALS.parent.mkdir(parents=True, exist_ok=True)
    ap.APPROVALS.write_text(f"{ap.file_hash(f)}\t{f.name}\tnow\n")           # approved as it is now …
    p = json.loads(f.read_text()); p["set"]["surname"] = "Changed"
    f.write_text(json.dumps(p))                                              # … and then edited
    out = b.run()
    lacks(out, "APPLIED"); eq(b.where(name), "held")
    eq(ap.name_text(w.get("people", per)["primary_name"]), "Edit After")


def test_an_approval_is_for_one_file_and_ends_with_an_undo(w, b):
    per, anc = w.person("Once", "Only", "M", born=1834)
    fields = dict(subject={"ancestry_id": anc}, set={"nickname": "Nick"}, citation=cit(confidence=1))
    one = b.file("update_person", name="first", **fields)
    b.run(); b.approve_all()
    eq(b.where(one), "applied")
    two = b.file("update_person", name="second", **fields)       # the same content under another name
    eq(b.where(two), "inbox"); b.run(); eq(b.where(two), "held", "it is not covered by the approval of the first")
    has(b.run("--reject", "second"), "refused")
    has(b.run("--undo", "first"), ": undone")
    eq(w.get("people", per)["primary_name"]["nick"], "")
    has(b.run("--resubmit"), "resubmitted 2")
    eq(b.where(one), "held", "after an undo the old approval no longer counts")
    eq(w.get("people", per)["primary_name"]["nick"], "")


def test_new_arrivals_are_not_covered_by_approve_all(w, b):
    per, anc = w.person("Seen", "First", "M", born=1834)
    one = b.file("update_person", subject={"ancestry_id": anc}, set={"surname": "One"}, citation=cit(confidence=1))
    b.run(); b.run("--held")
    two = b.file("update_person", subject={"ancestry_id": anc}, set={"nickname": "Two"}, citation=cit(confidence=1))
    b.run()
    out = b.run("--approve", "all")
    has(out, "NOT approved"); eq(b.where(one), "applied"); eq(b.where(two), "held")
    lacks(out, "no approval any more")


def test_a_held_file_that_needs_no_approval_any_more_is_said_to_go_in(w, b):
    """0.7.2. A file can sit in held/ though nothing holds it any longer: the rules changed with a new applier, or
    the tree now shows what it did not. --approve all used to call it 'NOT approved' and then apply it."""
    old, old_anc = w.person("Seen", "Before", "M", born=1834)
    listed = b.file("update_person", name="a-listed", subject={"ancestry_id": old_anc}, set={"surname": "Listed"}, citation=cit(confidence=1))
    per, anc = w.person("Nothing", "Dated", "F", born=None)
    freed = b.file("add_note", name="b-freed", subject={"ancestry_id": anc}, note="x")
    later, later_anc = w.person("Seen", "Later", "M", born=1840)
    out = b.run()
    eq(b.where(listed), "held", out); eq(b.where(freed), "held", out)
    has(out, "HOLD b-freed.json: about someone who may be living, and whom nothing dates")
    # the tree learns when she was born: nothing holds the note now, but no run has been made since
    person = w.get("people", per)
    person["event_ref_list"] = [{"_class": "EventRef", "ref": w.event("Birth", (1950,)), "role": "Primary", "private": False}]
    person["birth_ref_index"] = 0
    w.send("PUT", f"people/{per}", json=person)
    listing = b.run("--held")
    has(listing, "a-listed"); lacks(listing, "b-freed")
    unseen = b.file("update_person", name="c-unseen", subject={"ancestry_id": later_anc}, set={"surname": "Unseen"}, citation=cit(confidence=1))
    held_now = b.run("--dry-run")                             # a dry run moves nothing: the new file is put in held/ by hand, as a run would
    has(held_now, "HOLD c-unseen.json")
    ap.shutil.move(str(ap.INBOX / "c-unseen.json"), ap.HELD / "c-unseen.json")
    out = b.run("--approve", "all")
    has(out, "1 held proposal(s) arrived or changed since you last ran --held; they are NOT approved:\n   c-unseen")
    has(out, "1 proposal(s) in held/ needs no approval any more (the rules or the tree have changed since it was held) and goes in on this run:\n   b-freed")
    has(out, "approved a-listed"); lacks(out, "approved b-freed"); lacks(out, "approved c-unseen")
    eq(b.where(listed), "applied", out); eq(b.where(freed), "applied", out); eq(b.where(unseen), "held", out)
    eq(ap.name_text(w.get("people", later)["primary_name"]), "Seen Later", "what was not approved was not applied")


def born_on(day):
    """Today's date, `day` days on, eighteen years back: someone born then turns 18 in `day` days (None on 29 February)."""
    d = ap.date.today() + ap.timedelta(days=day)
    try:
        return d.replace(year=d.year - ap.ADULT_AGE).isoformat()
    except ValueError:
        return None


def test_living_adults_go_in_and_children_the_undated_and_the_private_wait(w, b):
    """0.7.0. Someone who may be living goes in at once when the tree shows them to be 18 or over and nothing is
    marked private. A child waits, and so does someone whom nothing shows to be 18, a private record, a young
    death, and a death filed for someone the site shows as living."""
    Y = ap.date.today().year
    old, old_anc = w.person("Long", "Ago", "M", born=1850)
    nodates, nodates_anc = w.person("No", "Dates", "F", born=None)
    kid_of_nodates, _ = w.person("Child", "Dates", "M", born=1890)
    w.family(None, nodates, [kid_of_nodates])
    lately, lately_anc = w.person("Died", "Lately", "F", born=1958, died=2018)       # died at 60: nothing to wait for
    alive, alive_anc = w.person("Born", "Lately", "M", born=1958)                     # no death in the tree: may be living, an adult
    recent, recent_anc = w.person("Thirty", "Now", "M", born=Y - 30)                 # the same, a generation on
    child, child_anc = w.person("Small", "Child", "F", born=Y - 9)                   # may be living, and a child
    about, about_anc = w.person("About", "Nineteen", "M", born=None, events=[w.event("Birth", (Y - 19,), modifier=3)])  # "about": two years later at most
    young, young_anc = w.person("Died", "Young", "F", born=1984, died=2002)          # died at 18: Chris decides
    priv, priv_anc = w.person("Private", "Person", "M", born=1800, private=True)
    undated, undated_anc = w.person("Nothing", "Known", "M", born=None)
    (_, undated2_anc), (_, undated3_anc), (_, undated4_anc), (_, undated5_anc), (_, undated6_anc) = (
        w.person("Nothing", f"Known{i}", "M", born=None) for i in range(2, 7))
    gp, gp_anc = w.person("Grand", "Parent", "M", born=1900, died=1970)
    dead_undated, dead_undated_anc = w.person("Dead", "Undated", "M", born=None, events=[w.event("Death")])
    note = lambda anc: b.file("add_note", subject={"ancestry_id": anc}, note="x")
    names = {
        b.file("add_event", subject={"ancestry_id": old_anc}, event={"type": "Death", "date": "1910"}, citation=cit()): "applied",
        b.file("add_event", subject={"ancestry_id": nodates_anc}, event={"type": "Death", "date": "1925"}, citation=cit()): "applied",
        b.file("add_event", subject={"ancestry_id": lately_anc}, event={"type": "Burial", "date": "2018"}, citation=cit()): "applied",
        # a living adult: what is about them goes in at once ...
        note(alive_anc): "applied", note(recent_anc): "applied",
        b.file("add_event", name="adult-event", subject={"ancestry_id": alive_anc}, event={"type": "Residence", "date": "2019"}, citation=cit()): "applied",
        b.file("update_person", name="adult-update", subject={"ancestry_id": alive_anc}, set={"nickname": "Al"}): "applied",
        b.file("add_event", name="adult-witness", subject={"ancestry_id": recent_anc}, citation=cit(),
               event={"type": "Death", "date": "2020", "role": "Witness"}): "applied",          # he was at a death; it is not his
        # ... but for what is marked private, and a death: that puts a person the site shows as living on it in full
        b.file("add_event", name="adult-private-event", subject={"ancestry_id": alive_anc}, citation=cit(),
               event={"type": "Residence", "date": "2019", "private": True}): "held",
        b.file("add_event", name="dead-private-event", subject={"ancestry_id": lately_anc}, citation=cit(),
               event={"type": "Residence", "date": "2010", "private": True}): "applied",     # private, about someone who has died: as before
        b.file("add_note", name="adult-private-note", subject={"ancestry_id": alive_anc}, note={"text": "x", "private": True}): "held",
        b.file("add_event", name="adult-death", subject={"ancestry_id": alive_anc}, event={"type": "Death", "date": "2020"}, citation=cit()): "held",
        b.file("add_event", name="adult-burial", subject={"ancestry_id": recent_anc}, event={"type": "Burial", "date": "2021"}, citation=cit()): "held",
        # a child, someone "about" 19, a young death, a private record and someone nothing dates all wait, as before
        b.file("add_note", name="child-note", subject={"ancestry_id": child_anc}, note="x"): "held",
        b.file("add_note", name="about-note", subject={"ancestry_id": about_anc}, note="x"): "held",
        b.file("add_note", name="young-note", subject={"ancestry_id": young_anc}, note="x"): "held",
        b.file("add_note", name="private-note", subject={"ancestry_id": priv_anc}, note="x"): "held",
        b.file("add_note", name="undated-note", subject={"ancestry_id": undated_anc}, note="x"): "held",
        # ... until a file dates them: an event of their own shows that they were born by then
        b.file("add_event", name="undated-birth-child", subject={"ancestry_id": undated2_anc}, citation=cit(),
               event={"type": "Birth", "date": str(Y - 5)}): "held",
        b.file("add_event", name="undated-birth-about", subject={"ancestry_id": undated3_anc}, citation=cit(),
               event={"type": "Birth", "date": "1975", "date_quality": "about"}): "applied",
        b.file("add_event", name="undated-seen", subject={"ancestry_id": undated4_anc}, citation=cit(),
               event={"type": "Residence", "date": str(Y - 20)}): "applied",
        b.file("add_event", name="undated-seen-lately", subject={"ancestry_id": undated5_anc}, citation=cit(),
               event={"type": "Residence", "date": str(Y - 2)}): "held",
        b.file("add_event", name="undated-research", subject={"ancestry_id": undated6_anc}, citation=cit(),
               event={"type": "Research Note", "date": "1990"}): "held",
        # new people: an adult goes in, a child waits; the day decides
        b.file("add_person", name="new-adult", person=new_person(anc_id(), "Grand", "Child", birth={"date": "1990"}),
               relations={"father_ancestry_id": old_anc}): "applied",
        b.file("add_person", name="new-child", person=new_person(anc_id(), "New", "Child", birth={"date": str(Y - 9)}),
               relations={"father_ancestry_id": alive_anc}): "held",
        b.file("add_person", name="new-about", person=new_person(anc_id(), "New", "About", birth={"date": str(Y - 19), "date_quality": "about"}),
               relations={"father_ancestry_id": alive_anc}): "held",
        b.file("add_person", name="new-year-only", person=new_person(anc_id(), "Year", "Only", birth={"date": str(Y - 18)}),
               relations={"father_ancestry_id": alive_anc}): "held" if ap.date.today() < ap.date(Y, 12, 31) else "applied",
        b.file("add_person", person=new_person(anc_id(), "Old", "Child", birth={"date": "1880"}),
               relations={"father_ancestry_id": old_anc}): "applied",
        b.file("add_person", person=new_person(anc_id(), "Undated", "Child"), relations={"father_ancestry_id": old_anc}): "applied",
        # no birth date: the family's dates decide. The wife of a woman born in 1958 was born by 1998. Nothing dates
        # the wife of a man of thirty, but she is filed as a wife, and a husband or wife counts as an adult (0.7.1)
        b.file("add_person", name="new-spouse-old", person=new_person(anc_id(), "Undated", "Spouse", "F"),
               relations={"spouse_ancestry_id": lately_anc}): "applied",
        b.file("add_person", name="new-spouse-young", person=new_person(anc_id(), "Undated", "Wife", "F"),
               relations={"spouse_ancestry_id": recent_anc}): "applied",
        b.file("add_person", name="new-child-undated", person=new_person(anc_id(), "Undated", "Kid"),
               relations={"father_ancestry_id": recent_anc}): "held",
        b.file("add_person", name="new-nothing", person=new_person(anc_id(), "Nobody", "Knows"),
               relations={"father_ancestry_id": dead_undated_anc}): "held",                  # a father who died, nobody knows when
        # new people who have died: born 1931, died 2004 goes in; died at 15 waits; a death with no birth goes in
        b.file("add_person", person=new_person(anc_id(), "Died", "Old", birth={"date": "1931"}, death={"date": "2004-03-02"}),
               relations={"father_ancestry_id": gp_anc}): "applied",
        b.file("add_person", name="new-young-death", person=new_person(anc_id(), "Died", "Child", birth={"date": "1990"}, death={"date": "2005"}),
               relations={"father_ancestry_id": lately_anc}): "held",
        b.file("add_person", person=new_person(anc_id(), "Death", "Only", death={"date": "1995", "place": "Two Rivers"}),
               relations={"father_ancestry_id": gp_anc}): "applied",
    }
    for name, day, place in (("new-18-today", 0, "applied"), ("new-18-tomorrow", 1, "held")):
        if born_on(day):
            names[b.file("add_person", name=name, person=new_person(anc_id(), "Day", "Counts", birth={"date": born_on(day)}),
                         relations={"father_ancestry_id": alive_anc})] = place
    # someone with no dates and no relatives yet, filed as the mother of people born in the 1880s, is not recent …
    mary, mary_anc = w.person("Mary", "Weihler", "F", born=None)
    oscar, oscar_anc = w.person("Oscar", "Toepel", "M", born=1882)
    names[b.file("add_family", family={"mother_ancestry_id": mary_anc, "children_ancestry_ids": [oscar_anc]})] = "applied"
    # … nor is the undated father of a new person born in 1890
    und_f, und_f_anc = w.person("Undated", "Father", "M", born=None)
    names[b.file("add_person", person=new_person(anc_id(), "Dated", "Child", birth={"date": "1890"}),
                 relations={"father_ancestry_id": und_f_anc})] = "applied"
    # the undated mother of a man born in 1960 was born by 1948: both may be living, both are adults, the family goes in
    und_m, und_m_anc = w.person("Undated", "Mother", "F", born=None)
    kid60, kid60_anc = w.person("Kid", "Sixty", "M", born=1960)
    names[b.file("add_family", name="family-of-adults", family={"mother_ancestry_id": und_m_anc, "children_ancestry_ids": [kid60_anc]})] = "applied"
    # the family of a child waits, whoever the mother is; and so does a family that the file marks private
    und_m2, und_m2_anc = w.person("Other", "Mother", "F", born=1980)
    names[b.file("add_family", name="family-of-a-child", family={"mother_ancestry_id": und_m2_anc, "children_ancestry_ids": [child_anc]})] = "held"
    wife, wife_anc = w.person("Adult", "Wife", "F", born=1961)
    names[b.file("add_family", name="family-private", family={"father_ancestry_id": kid60_anc, "mother_ancestry_id": wife_anc, "private": True})] = "held"
    # an adult by the tree, a child by the date the file gives: a later baptism, or a birth date corrected to a child's
    names[b.file("add_event", name="adult-late-baptism", subject={"ancestry_id": kid60_anc}, citation=cit(),
                 event={"type": "Baptism", "date": str(Y - 5)})] = "held"
    names[b.file("update_event", name="adult-made-a-child", subject={"ancestry_id": wife_anc}, event={"type": "Birth"},
                 set={"date": str(Y - 5)}, citation=cit())] = "held"
    names[b.file("update_event", name="adult-birth-corrected", subject={"ancestry_id": und_m2_anc}, event={"type": "Birth"},
                 set={"date": "1979-04-02"}, citation=cit())] = "applied"
    names[b.file("add_event", name="adult-baptism", subject={"ancestry_id": und_m2_anc}, citation=cit(),
                 event={"type": "Baptism", "date": "1980-06-01"})] = "applied"
    names[b.file("add_event", name="dead-late-baptism", subject={"ancestry_id": lately_anc}, citation=cit(),
                 event={"type": "Baptism", "date": str(Y - 5)})] = "applied"            # she has died: nobody is made a child
    names[b.file("add_event", name="adult-at-a-baptism", subject={"ancestry_id": kid60_anc}, citation=cit(),
                 event={"type": "Baptism", "date": str(Y - 5), "role": "Witness"})] = "applied"   # he stood godfather
    out = b.run()
    for name, place in names.items():
        eq(b.where(name), place, f"{name}\n{out}")
    for line in (f"HOLD child-note.json: about someone who may be under 18 ({w.gid('people', child)} Small Child, born by 31 Dec {Y - 9})",
                 f"HOLD about-note.json: about someone who may be under 18 ({w.gid('people', about)} About Nineteen, born by 31 Dec {Y - 17})",
                 f"HOLD young-note.json: about someone who died young ({w.gid('people', young)} Died Young, 1984–2002)",
                 "HOLD private-note.json: about a private record",
                 f"HOLD undated-note.json: about someone who may be living, and whom nothing dates: nothing shows that they are 18 or over "
                 f"({w.gid('people', undated)} Nothing Known)",
                 f"HOLD new-child.json: adds someone who may be under 18 (New Child, born by 31 Dec {Y - 9})",
                 f"HOLD new-about.json: adds someone who may be under 18 (New About, born by 31 Dec {Y - 17})",
                 "HOLD new-child-undated.json: adds someone who may be living, and whom nothing shows to be 18 or over "
                 "(Undated Kid: no birth date, and no date in hand narrows it)",
                 "HOLD new-young-death.json: adds someone who died young (Died Child, 1990–2005)",
                 "HOLD new-nothing.json: adds someone who may be living, and whom nothing dates: nothing shows that they are 18 or over (Nobody Knows)",
                 f"HOLD adult-death.json: records a death for someone the site shows as living ({w.gid('people', alive)} Born Lately): "
                 "all of their details become public",
                 f"HOLD adult-burial.json: records a burial for someone the site shows as living ({w.gid('people', recent)} Thirty Now)",
                 f"HOLD adult-private-event.json: adds a private record about someone who may be living ({w.gid('people', alive)} Born Lately)",
                 f"HOLD adult-private-note.json: adds a private record about someone who may be living ({w.gid('people', alive)} Born Lately)",
                 f"HOLD family-of-a-child.json: about someone who may be under 18 ({w.gid('people', child)} Small Child",
                 f"HOLD adult-late-baptism.json: gives {w.gid('people', kid60)} Kid Sixty a baptism date under which they may be under 18 "
                 f"(born by 31 Dec {Y - 5})",
                 f"HOLD adult-made-a-child.json: gives {w.gid('people', wife)} Adult Wife a birth date under which they may be under 18 "
                 f"(born by 31 Dec {Y - 5})",
                 "HOLD family-private.json: adds a private record about someone who may be living ("):
        has(out, line)
    for old_reason in (": about someone who may be living (", ": adds someone who may be living ("):
        lacks(out, old_reason)                              # being alive is no longer a reason to wait
    # one person at a time: Chris tags someone "ask-chris" in Gramps Web, and what is about them waits for him again
    ask = w.make("tags", {"_class": "Tag", "name": ap.ASK_TAG, "color": "#e91e63", "priority": 0})
    p = w.get("people", recent); p["tag_list"] = p.get("tag_list", []) + [ask]; w.send("PUT", f"people/{recent}", json=p)
    asked = b.file("add_note", name="asked-first", subject={"ancestry_id": recent_anc}, note="x")
    wife_of = b.file("add_person", name="asked-first-wife", person=new_person(anc_id(), "Dated", "Wife", "F", birth={"date": "1990"}),
                     relations={"spouse_ancestry_id": recent_anc})
    free = b.file("add_note", name="not-asked", subject={"ancestry_id": kid60_anc}, note="x")
    out = b.run()
    eq(b.where(asked), "held", out); eq(b.where(wife_of), "held", out); eq(b.where(free), "applied", out)
    has(out, f"HOLD asked-first.json: about someone you asked to see first ({w.gid('people', recent)} Thirty Now, tagged ask-chris)")
    # approved, the death goes in; the man is then shown as dead, and what is about him no longer waits for anything
    out = b.run("--approve", "adult-death")
    eq(b.where("adult-death"), "applied", out)
    late = b.file("add_note", subject={"ancestry_id": alive_anc}, note={"text": "after his death", "private": True})
    b.run(); eq(b.where(late), "applied")


def test_a_batch_of_living_adults_goes_in_and_only_the_child_waits(w, b):
    """A family from a paper chart, most of them living and half of them undated. The husband's year dates his wife;
    a son's wife with no date is dated by her own child in the same batch, and a couple by their wedding. A wife
    whom nothing dates goes in because she is a wife (0.7.1), and so does a son with no date whom another file
    calls a husband. The child of three waits, and what is filed about her; so does an unmarried son whom nothing
    dates, each time a file touches him, until he marries. Nobody has to approve the others."""
    Y = ap.date.today().year
    kin, kin_anc = w.person("Old", "Folio", "M", born=1912, died=1988)
    own = cit(**PAPER)
    add = lambda name, person, **rel: b.file("add_person", name, ancestry_attached=False, citation=own, person=person, relations=rel)
    add("01-father", local("C-1", "Olof", "Folio", born=1941), father_ancestry_id=kin_anc, spouse_local_id="C-2")
    add("02-mother", local("C-2", "Signe", "Folio", "F"), spouse_local_id="C-1")                     # born by 1981: her husband's year
    add("03-son", local("C-3", "Torsten", "Folio", born=1971), father_local_id="C-1", mother_local_id="C-2")
    add("04-sons-wife", local("C-4", "Birgit", "Folio", "F"), spouse_local_id="C-3")                  # by 2011 from him: not enough …
    add("05-grandson", local("C-5", "Viggo", "Folio", born=1996), father_local_id="C-3", mother_local_id="C-4")   # … by 1984 from her son
    add("06-grandsons-wife", local("C-6", "Liv", "Folio", "F"), spouse_local_id="C-5")               # nothing shows her age: a wife
    add("07-great-grandchild", local("C-7", "Runa", "Folio", "F", born=Y - 3), father_local_id="C-5", mother_local_id="C-6")
    b.file("add_event", "08-adult-event", ancestry_attached=False, subject={"local_id": "C-3"}, citation=own,
           event={"type": "Residence", "date": "2011", "place": "Testov"})
    b.file("add_event", "09-child-event", ancestry_attached=False, subject={"local_id": "C-7"}, citation=own,
           event={"type": "Residence", "date": str(Y - 1), "place": "Testov"})
    b.file("add_family", "10-married", ancestry_attached=False, citation=own,
           family={"father_local_id": "C-8", "mother_local_id": "C-9", "marriage": {"date": "1997-05-01"}})
    add("11-groom", local("C-8", "Arvid", "Folio"), father_local_id="C-1", mother_local_id="C-2")        # married in 1997: born by 1985
    add("12-bride", local("C-9", "Solveig", "Folio", "F"), spouse_local_id="C-8")
    add("13-single-son", local("C-10", "Stig", "Folio"), father_local_id="C-5", mother_local_id="C-6")   # no date, no wife: waits
    add("14-undated-son", local("C-11", "Halvard", "Folio"), father_local_id="C-1", mother_local_id="C-2")   # no date of his own ...
    add("15-his-wife", local("C-12", "Ragnhild", "Folio", "F"), spouse_local_id="C-11")                   # ... but her file calls him a husband
    add("19-daughter", local("C-14", "Gudrun", "Folio", "F"), father_local_id="C-1", mother_local_id="C-2")  # no date, nobody's wife ...
    add("20-her-son", local("C-15", "Leif", "Folio", born=2001), mother_local_id="C-14")                  # ... but a son of 2001 dates her
    # files in shapes that nobody should send do not stop the run, or the others: each is turned away on its own
    odd = [b.file("add_person", f"9{i}-odd", ancestry_attached=False, citation=own, **fields) for i, fields in enumerate((
        {"person": "C-1", "relations": ["C-2"]}, {"person": {"local_id": "C-90", "birth": "1990"}, "relations": {"father_local_id": ["C-1"]}},
        {"person": {"local_id": "C-91", "first_name": "Odd", "surname": "Folio", "gender": "M", "birth": {"date": 1990}},
         "relations": {"father_local_id": "C-1"}}))]
    odd.append(b.file("add_family", "99-odd", ancestry_attached=False, citation=own, family={"father_local_id": {"x": 1}, "marriage": {"date": ["1997"]}}))
    (ap.INBOX / "98-odd.json").write_text(json.dumps({"proposal_version": 1, "agent": "karel", "action": ["add_person"], "reasoning": "r"}))
    odd.append("98-odd")
    out = b.run()
    for name in odd:
        eq(b.where(name), "rejected", f"{name}\n{out}")
    has(b.reason("98-odd"), "'action' must be a word")
    # the step that reads a whole batch for dates comes before any file is judged: whatever it is handed, it goes on
    eq(ap.batch_limits([(Path("x.json"), {"action": "add_person", "person": {"birth": {"date": "9" * 400}}, "relations": {"father_local_id": "C-1"}}),
                        (Path("y.json"), {"action": "add_person", "person": {"birth": {"date": "1990"}}, "relations": {"father_local_id": "C-1"}})]),
       {"C-1": [1978]})
    for name in ("01-father", "02-mother", "03-son", "04-sons-wife", "05-grandson", "06-grandsons-wife", "08-adult-event", "10-married",
                 "11-groom", "12-bride", "14-undated-son", "15-his-wife", "19-daughter", "20-her-son"):
        eq(b.where(name), "applied", f"{name}\n{out}")
    for name in ("07-great-grandchild", "09-child-event", "13-single-son"):
        eq(b.where(name), "held", f"{name}\n{out}")
    has(out, f"HOLD 07-great-grandchild.json: adds someone who may be under 18 (Runa Folio, born by 31 Dec {Y - 3})")
    has(out, f"HOLD 09-child-event.json: waits for Runa Folio, born {Y - 3}, who is not approved yet")
    has(out, "HOLD 13-single-son.json: adds someone who may be living, and whom nothing shows to be 18 or over "
             "(Stig Folio: no birth date, and no date in hand narrows it)")
    eq(out.count("HOLD "), 3, out)
    birgit = w.by_local("C-4")
    eq(w.families_of(birgit["handle"])[0]["father_handle"], w.by_local("C-3")["handle"])
    eq(w.families_of(w.by_local("C-12")["handle"])[0]["father_handle"], w.by_local("C-11")["handle"])
    eq(w.by_local("C-7"), None, "the child is not in the tree until Chris says so")
    # the unmarried son goes in once Chris approves him. The tree still cannot show his age, so the next file about him
    # waits again ...
    b.run("--held"); out = b.run("--approve", "13-single-son")
    eq(b.where("13-single-son"), "applied", out)
    again = b.file("add_note", "16-note-on-him", ancestry_attached=False, subject={"local_id": "C-10"}, note="x")
    out = b.run()
    eq(b.where(again), "held", out)
    has(out, "HOLD 16-note-on-him.json: about someone who may be living, and whom nothing shows to be 18 or over "
             f"({w.by_local('C-10')['gramps_id']} Stig Folio: no birth date, and no date in hand narrows it)")
    # ... until he marries: his wife's file goes in, and so, from then on, does what is filed about him
    wife = add("17-his-wife", local("C-13", "Tora", "Folio", "F"), spouse_local_id="C-10")
    out = b.run()
    eq(b.where(wife), "applied", out); eq(b.where(again), "applied", out)
    later = b.file("add_note", "18-note-on-him", ancestry_attached=False, subject={"local_id": "C-10"}, note="y")
    out = b.run(); eq(b.where(later), "applied", out)
    b.run("--held"); out = b.run("--approve", "all")
    for name in ("07-great-grandchild", "09-child-event"):
        eq(b.where(name), "applied", f"{name}\n{out}")
    minor = ap.MINOR_TAG
    tags = {t["handle"]: t["name"] for t in w.send("GET", "tags/", params={"page": 1, "pagesize": 500})}
    eq([tags[t] for t in w.by_local("C-7")["tag_list"] if tags.get(t) == minor], [minor], "and is tagged as a child for the public site")
    eq([tags[t] for t in w.by_local("C-4")["tag_list"] if tags.get(t) == minor], [])


def test_a_husband_or_wife_counts_as_an_adult(w, b):
    """0.7.1 (Chris, 26 Dec 2026). Someone who may be living and whom nothing shows to be 18 waits, but a husband or
    wife does not: by the tree (a partner in a family recorded as a marriage), or by the file in hand or another of
    its batch. A birth date still decides, private still waits, and somebody whose parent by birth is too young for
    them to be 18 waits whatever they are filed as."""
    Y = ap.date.today().year
    nobody = lambda first, surname, sex="M": w.person(first, surname, sex, born=None)
    note = lambda name, anc: b.file("add_note", name=name, subject={"ancestry_id": anc}, note="x")
    wedding = lambda: [{"_class": "EventRef", "ref": w.event("Marriage"), "role": "Family", "private": False}]
    child_of = lambda kid, frel="Birth": [{"_class": "ChildRef", "ref": kid, "frel": frel, "mrel": "Birth", "private": False}]
    # --- by the tree: what kind of family they are a partner in
    (m1, m1_anc), (f1, f1_anc) = nobody("Wed", "Husband"), nobody("Wed", "Wife", "F")
    w.family(m1, f1, type="Married")
    (m2, m2_anc), (f2, f2_anc) = nobody("Import", "Man"), nobody("Import", "Woman", "F")
    w.family(m2, f2)                                    # of unknown type, as the import leaves a couple with no marriage
    (m3, m3_anc), (f3, _) = nobody("Event", "Man"), nobody("Event", "Woman", "F")
    w.family(m3, f3, event_ref_list=wedding())          # of unknown type, with a marriage that has no date
    (m4, m4_anc), (f4, _) = nobody("Civil", "Man"), nobody("Civil", "Woman", "F")
    w.family(m4, f4, type="Civil Union")
    (m5, m5_anc), (f5, _) = nobody("Unwed", "Man"), nobody("Unwed", "Woman", "F")
    w.family(m5, f5, type="Unmarried")
    (lone, lone_anc), (kid, _) = nobody("Lone", "Mother", "F"), nobody("Lone", "Kid")
    w.family(None, lone, [kid], type="Married")         # a mother and her child: nobody's wife, whatever the type says
    # --- a birth date decides, married or not
    (old, old_anc), (girl, girl_anc) = w.person("Dated", "Husband", "M", born=1990), w.person("Young", "Wife", "F", born=Y - 16)
    w.family(old, girl, type="Married")
    # --- a parent by birth who is too young: born Y-29, their child is 17 at most; born Y-30, the child may be 18
    (dad29, dad29_anc), (dad30, _) = w.person("Father", "Twentynine", "M", born=Y - 29), w.person("Father", "Thirty", "M", born=Y - 30)
    (c29, c29_anc), (c30, c30_anc), (step, step_anc) = nobody("Child", "Twentynine", "F"), nobody("Child", "Thirty", "F"), nobody("Step", "Child", "F")
    w.family(dad29, None, child_ref_list=child_of(c29))
    w.family(dad30, None, child_ref_list=child_of(c30))
    (dad29b, _) = w.person("Stepfather", "Twentynine", "M", born=Y - 29)
    w.family(dad29b, None, child_ref_list=child_of(step, "Stepchild"))
    (dad50, dad50_anc), (mum29, mum29_anc), (two, two_anc) = (w.person("Father", "Fifty", "M", born=Y - 50), w.person("Mother", "Twentynine", "F", born=Y - 29),
                                                              nobody("Child", "Ofboth", "F"))
    w.family(dad50, mum29, child_ref_list=child_of(two))                # of two parents by birth, the younger one decides
    for bride, n in ((c29, 1), (c30, 2), (step, 3), (two, 4)):
        w.family(nobody("Groom", f"Number{n}")[0], bride, type="Married")
    names = {note("wed-husband", m1_anc): "applied", note("wed-wife", f1_anc): "applied",
             note("import-man", m2_anc): "held", note("import-woman", f2_anc): "held",
             note("marriage-event", m3_anc): "applied", note("civil-union", m4_anc): "applied",
             note("unmarried", m5_anc): "held", note("lone-mother", lone_anc): "held",
             note("young-wife", girl_anc): "held",
             note("too-young", c29_anc): "held", note("just-old-enough", c30_anc): "applied", note("stepchild", step_anc): "applied",
             note("young-mother", two_anc): "held"}
    out = b.run()
    for name, place in names.items():
        eq(b.where(name), place, f"{name}\n{out}")
    for line in (f"HOLD import-man.json: about someone who may be living, and whom nothing dates: nothing shows that they are 18 or over "
                 f"({w.gid('people', m2)} Import Man)",
                 f"HOLD unmarried.json: about someone who may be living, and whom nothing dates",
                 f"HOLD lone-mother.json: about someone who may be living, and whom nothing dates",
                 f"HOLD young-wife.json: about someone who may be under 18 ({w.gid('people', girl)} Young Wife, born by 31 Dec {Y - 16})",
                 f"HOLD too-young.json: about someone who is recorded as a husband or wife, but cannot be 18 yet: a parent of theirs "
                 f"was born in {Y - 29} ({w.gid('people', c29)} Child Twentynine)"):
        has(out, line)
    # --minors: the children nobody can judge. A wife is no longer one of them, unless her parent's year says she cannot be 18
    listing = b.run("--minors").split("no birth date", 1)[1]
    has(listing, "Child Twentynine"); has(listing, "Lone Kid")
    lacks(listing, "Child Thirty"); lacks(listing, "Step Child")
    # --- by the file in hand: a new wife, and the husband she names
    (bach, bach_anc), (blank, blank_anc), (blank2, blank2_anc) = w.person("Thirty", "Bachelor", "M", born=Y - 30), nobody("Blank", "Bachelor"), nobody("Blank", "Brother")
    wife = lambda name, first, **rel: b.file("add_person", name=name, person=new_person(anc_id(), first, "Newcomer", "F"), relations=rel)
    names = {
        wife("wife-of-thirty", "Alma", spouse_ancestry_id=bach_anc): "applied",
        wife("wife-of-nobody-dated", "Berta", spouse_ancestry_id=blank_anc): "applied",       # nothing dates either: husband and wife all the same
        b.file("add_person", name="wife-of-sixteen", person=new_person(anc_id(), "Cilka", "Newcomer", "F", birth={"date": str(Y - 16)}),
               relations={"spouse_ancestry_id": old_anc}): "held",
        wife("daughter-too-young", "Dana", spouse_ancestry_id=blank2_anc, father_ancestry_id=dad29_anc): "held",
        wife("adopted-daughter", "Ema", spouse_ancestry_id=blank2_anc, father_ancestry_id=dad29_anc, father_rel="Adopted"): "applied",
        wife("daughter-of-both", "Eliska", spouse_ancestry_id=blank2_anc, father_ancestry_id=dad50_anc, mother_ancestry_id=mum29_anc): "held",
        wife("only-a-daughter", "Fany", father_ancestry_id=bach_anc): "held",                 # no date, and nobody's wife
        b.file("add_person", name="private-wife", person=new_person(anc_id(), "Gita", "Newcomer", "F", private=True),
               relations={"spouse_ancestry_id": bach_anc}): "held"}
    out = b.run()
    for name, place in names.items():
        eq(b.where(name), place, f"{name}\n{out}")
    for line in (f"HOLD wife-of-sixteen.json: adds someone who may be under 18 (Cilka Newcomer, born by 31 Dec {Y - 16})",
                 f"HOLD daughter-too-young.json: adds someone who is filed as a husband or wife, but cannot be 18 yet: a parent of theirs "
                 f"was born in {Y - 29} (Dana Newcomer)",
                 "HOLD only-a-daughter.json: adds someone who may be living, and whom nothing shows to be 18 or over (Fany Newcomer",
                 "HOLD private-wife.json: adds a private person"):
        has(out, line)
    eq(w.families_of(blank)[0]["type"], "Married")
    # --- by a file that records the marriage: add_family with its marriage, and a marriage filed for a couple who are there
    pairs = [(nobody("Pair", f"Man{i}"), nobody("Pair", f"Woman{i}", "F")) for i in range(3)]
    w.family(pairs[2][0][0], pairs[2][1][0])            # of unknown type: the marriage is what is filed now
    names = {
        b.file("add_family", name="family-with-marriage", citation=cit(),
               family={"father_ancestry_id": pairs[0][0][1], "mother_ancestry_id": pairs[0][1][1], "marriage": {"place": "Testov"}}): "applied",
        b.file("add_family", name="family-without", family={"father_ancestry_id": pairs[1][0][1], "mother_ancestry_id": pairs[1][1][1]}): "held",
        b.file("add_event", name="marriage-filed", subject={"ancestry_id": pairs[2][0][1]}, spouse={"ancestry_id": pairs[2][1][1]},
               event={"type": "Marriage", "date": str(Y - 1)}, citation=cit()): "applied",
        note("on-the-man-of-it", pairs[2][0][1]): "applied"}
    out = b.run()
    for name, place in names.items():
        eq(b.where(name), place, f"{name}\n{out}")
    has(out, "HOLD family-without.json: about someone who may be living, and whom nothing dates")
    # the marriage is on record now: what is filed about the two of them later goes in by the tree alone
    later = note("on-the-woman-later", pairs[2][1][1])
    out = b.run(); eq(b.where(later), "applied", out)
    # what another file says of somebody in the tree counts even while that file waits: a woman nothing dates, and a son
    # of 1995 filed for her on a source rated low. The son waits for Chris; the note about her does not
    (solo, solo_anc) = nobody("Solo", "Mother", "F")
    son = b.file("add_person", name="her-son-rated-low", person=new_person(anc_id(), "Son", "Ofsolo", birth={"date": "1995"}),
                 relations={"mother_ancestry_id": solo_anc}, citation=cit(confidence=1))
    about = note("about-his-mother", solo_anc)
    out = b.run()
    eq(b.where(son), "held", out); has(out, "HOLD her-son-rated-low.json: is rated 1 (low)")
    eq(b.where(about), "applied", out)
    # whatever shape a file is in, reading the batch for husbands and wives goes on
    eq(ap.batch_wed([(Path("a.json"), {"action": "add_event", "event": {"type": ["Marriage"]}, "subject": {"gramps_id": "I0001"}, "spouse": "I0002"}),
                     (Path("b.json"), {"action": "add_person", "person": {"local_id": "C-1"}, "relations": {"spouse_gramps_id": "I0003"}}),
                     (Path("c.json"), {"action": "add_person", "person": {"local_id": "C-2"}, "relations": {"father_local_id": "C-1"}}),
                     (Path("d.json"), {"action": "add_family", "family": {"father_local_id": "C-4", "mother_local_id": "C-5", "marriage": {}}}),
                     (Path("e.json"), {"action": "add_event", "event": {"type": "Divorce"}, "subject": {"gramps_id": "I0006"}, "spouse": {"local_id": "C-7"}}),
                     (Path("f.json"), {"action": "add_event", "event": {"type": "Marriage"}, "subject": {"gramps_id": "I0008"}}),
                     (Path("g.json"), {"action": "add_event", "event": {"type": "Residence"}, "subject": {"gramps_id": "I0010"}, "spouse": {"gramps_id": "I0011"}})]),
       {"C-1", "I0003", "I0006", "C-7"})
    # and a file that names a spouse says so by itself, whatever else is in the queue
    tree = ap.Tree(ap.Api())
    newcomer = lambda **rel: {"action": "add_person", "person": new_person(anc_id(), "Hana", "Newcomer", "F"), "relations": rel}
    eq(ap.new_person_recent(newcomer(spouse_ancestry_id=bach_anc), tree), None)
    has(ap.new_person_recent(newcomer(father_ancestry_id=bach_anc), tree), "nothing shows to be 18")


def test_people_with_no_birth_are_dated_by_any_event(w, b):
    """Parents with no dates of their own whose son has only an occupation in 1840 and a death in 1870 are not
    recent; nor is someone with only a census of 1920, or a man whose family has a residence of 1915. "After 1920"
    may be 1930: she may be living, and is an adult. An event of 25 years ago shows an adult, "after" it may be ten
    years later and does not; and a research note dates nobody."""
    Y = ap.date.today().year
    adam, adam_anc = w.person("Adam", "Oldline", "M", born=None)
    eva, eva_anc = w.person("Eva", "Oldline", "F", born=None)
    son, _ = w.person("Jan", "Oldline", "M", born=None, died=1870, events=[w.event("Occupation", (1840,))])
    w.family(adam, eva, [son])
    census, census_anc = w.person("Census", "Only", "F", born=None, events=[w.event("Residence", (1920, 4, 1))])
    after, after_anc = w.person("After", "Twenty", "F", born=None, events=[w.event("Residence", (1920,), modifier=2)])
    noted, noted_anc = w.person("Research", "Only", "M", born=None, events=[w.event("Research Note", (1900,))])
    head, head_anc = w.person("Family", "Head", "M", born=None)
    w.family(head, None, [], event_ref_list=[{"_class": "EventRef", "ref": w.event("Residence", (1915,)), "role": "Family", "private": False}])
    seen, seen_anc = w.person("Seen", "Lately", "F", born=None, events=[w.event("Residence", (Y - 25,))])
    after_seen, after_seen_anc = w.person("After", "Lately", "F", born=None, events=[w.event("Residence", (Y - 25,), modifier=2)])
    old_dead, old_dead_anc = w.person("Undated", "Death", "M", born=1930, events=[w.event("Death")])     # died, we don't know when
    young_dead, young_dead_anc = w.person("Undated", "Young", "F", born=2000, events=[w.event("Death")])  # young, whenever it was
    names = {
        b.file("add_note", subject={"ancestry_id": a}, note="x"): place for a, place in (
            (adam_anc, "applied"), (eva_anc, "applied"), (census_anc, "applied"), (head_anc, "applied"),
            (old_dead_anc, "applied"), (after_anc, "applied"), (seen_anc, "applied"), (after_seen_anc, "held"),
            (noted_anc, "held"), (young_dead_anc, "held"))
    }
    out = b.run()
    for name, place in names.items():
        eq(b.where(name), place, f"{name}\n{out}")
    has(out, f"whom nothing shows to be 18 or over ({w.gid('people', after_seen)} After Lately: no birth date; the dates in hand "
             f"show only that they were born by {Y - 15})")
    has(out, "whom nothing dates: nothing shows that they are 18 or over ("); has(out, "Research Only)"); has(out, "Undated Young, 2000–?)")
    # a new child of the undated couple, with no dates of their own: dated through the brother as well
    kid = b.file("add_person", person=new_person(anc_id(), "Lena", "Oldline", "F"),
                 relations={"father_ancestry_id": adam_anc, "mother_ancestry_id": eva_anc})
    out = b.run(); eq(b.where(kid), "applied", out)


def test_family_changes_go_in_unless_they_touch_a_child_or_the_private_or_are_rated_low(w, b):
    fa, _ = w.person("Karl", "Linker", "M", born=1854, died=1926)
    mo, _ = w.person("Rosa", "Linker", "F", born=1860, died=1930)
    sis, sis_anc = w.person("Ida", "Linker", "F", born=1884, died=1940)
    fam = w.family(fa, mo, [sis]); fid = w.gid("families", fam)
    otto, otto_anc = w.person("Otto", "Linker", "M", born=1901, died=1972)                # in the tree, no parents yet
    placed, placed_anc = w.person("Has", "Parents", "M", born=1890, died=1950)            # a second family for him
    w.family(w.person("Other", "Father", "M", born=1860, died=1920)[0], None, [placed])
    lone, lone_anc = w.person("Lone", "Father", "M", born=1850, died=1910)
    lone_fam = w.family(lone, None, [])
    yfa, _ = w.person("Young", "Father", "M", born=1950)
    ymo, _ = w.person("Young", "Mother", "F", born=1955)
    yfam = w.family(yfa, ymo, []); yfid = w.gid("families", yfam)
    ykid, ykid_anc = w.person("Undated", "Son", "M", born=None)
    yadult, yadult_anc = w.person("Grown", "Daughter", "F", born=1980)
    pfam = w.family(w.person("Private", "Father", "M", born=1850, died=1920)[0], None, [], private=True)
    pkid, pkid_anc = w.person("Child", "Ofprivate", "M", born=1880, died=1950)
    priv_kid, priv_kid_anc = w.person("Private", "Child", "M", born=1890, died=1960, private=True)
    low, low_anc = w.person("Low", "Rated", "M", born=1888, died=1950)
    bare, bare_anc = w.person("No", "Source", "M", born=1889, died=1951)
    names = {
        b.file("update_family", name="a-otto", family={"gramps_id": fid}, add_children=[{"ancestry_id": otto_anc}], citation=cit()): "applied",
        b.file("update_family", name="b-second-family", family={"gramps_id": fid}, add_children=[{"ancestry_id": placed_anc, "rel": "Adopted"}]): "applied",
        b.file("update_family", name="c-correction", family={"gramps_id": fid}, add_children=[{"ancestry_id": sis_anc, "rel": "Adopted"}]): "applied",
        b.file("update_family", name="d-with-set", family={"gramps_id": w.gid("families", lone_fam)}, set={"type": "Married"}): "applied",
        b.file("update_family", name="e-young-parents", family={"gramps_id": yfid}, add_children=[{"ancestry_id": ykid_anc}]): "held",
        b.file("update_family", name="j-living-adults", family={"gramps_id": yfid}, add_children=[{"ancestry_id": yadult_anc}]): "applied",
        b.file("update_family", name="f-private-family", family={"gramps_id": w.gid("families", pfam)},
               add_children=[{"ancestry_id": pkid_anc}]): "held",
        b.file("update_family", name="g-private-child", family={"gramps_id": fid}, add_children=[{"ancestry_id": priv_kid_anc}]): "held",
        b.file("update_family", name="h-rated-low", family={"gramps_id": fid}, add_children=[{"ancestry_id": low_anc}],
               citation=cit(confidence=1)): "held",
        b.file("update_family", name="i-no-citation", family={"gramps_id": fid}, add_children=[{"ancestry_id": bare_anc}],
               citation=None, confidence=2): "held",
    }
    out = b.run()
    for name, place in names.items():
        eq(b.where(name), place, f"{name}\n{out}")
    f = w.get("families", fam)
    eq([c["ref"] for c in f["child_ref_list"]], [sis, otto, placed]); eq(len(f["citation_list"]), 3)
    eq(next(c for c in f["child_ref_list"] if c["ref"] == sis)["frel"], "Adopted")
    eq(w.get("families", lone_fam)["type"], "Married")
    assert all((ap.UNDO / f"{n}.undo.json").exists() for n in ("a-otto", "b-second-family", "c-correction", "d-with-set"))
    has(out, "e-young-parents.json: about someone who may be living, and whom nothing shows to be 18 or over (")
    eq([c["ref"] for c in w.get("families", yfam)["child_ref_list"]], [yadult], "living parents, a grown daughter: nobody had to approve")
    has(out, "f-private-family.json: is about a private family"); has(out, "g-private-child.json: about a private record (")
    has(out, "h-rated-low.json: is rated 1 (low)")
    has(out, "i-no-citation.json: has no citation, so it stands on the Ancestry tree and is rated 1 (low) at most")
    # approved, the one with no citation goes in cited to the Ancestry tree
    b.run("--held"); b.run("--approve", "i-no-citation")
    eq(b.where("i-no-citation"), "applied")
    c = w.get("citations", w.get("families", fam)["citation_list"][-1])
    eq((c["confidence"], c["page"][:19]), (1, "as shown on Ancestr"))
    eq([a["value"] for a in c["attribute_list"] if a["type"] == "Tier"], ["tree"])
    eq(w.get("sources", c["source_handle"])["title"], ap.TREE_SOURCE)
    has(b.run("--undo", "i-no-citation"), ": undone")


def test_chris_own_line_waits_for_him(w, b):
    """Corrections to Chris's record or an ancestor's, and new parents for any of them, wait. Additions about them,
    and brothers and sisters of his ancestors, go in."""
    gg, gg_anc = w.person("Great", "Grandfather", "M", born=1850, died=1920)           # no parents in the tree yet
    gm, gm_anc = w.person("Grand", "Mother", "F", born=1890, died=1960)
    gp_fam = w.family(gg, None, [gm])
    dad, dad_anc = w.person("Dad", "Line", "M", born=1920, died=1990)
    w.family(None, gm, [dad])
    me, me_anc = w.person("Me", "Line", "M", born=1990)
    w.family(dad, None, [me])
    ap.DIRECT_ROOT = w.gid("people", me)
    old_fa, _ = w.person("Old", "Father", "M", born=1820, died=1890)
    old_mo, _ = w.person("Old", "Mother", "F", born=1825, died=1895)
    old_fam = w.family(old_fa, old_mo, []); ofid = w.gid("families", old_fam)
    sibling, sib_anc = w.person("Great", "Uncle", "M", born=1852, died=1930)              # never anyone's ancestor
    names = {
        b.file("update_family", name="a-new-parents", family={"gramps_id": ofid}, add_children=[{"ancestry_id": gg_anc}]): "held",
        b.file("update_person", name="b-correction", subject={"ancestry_id": gm_anc}, set={"nickname": "Gran"}): "held",
        b.file("update_family", name="c-set-on-line", family={"gramps_id": w.gid("families", gp_fam)}, set={"type": "Married"}): "held",
        b.file("update_event", name="d-event", subject={"ancestry_id": gg_anc}, event={"type": "Birth"}, set={"date": "1851"}): "held",
        b.file("add_event", name="e-addition", subject={"ancestry_id": gg_anc}, event={"type": "Residence", "date": "1900"}): "applied",
        b.file("update_family", name="f-sibling", family={"gramps_id": w.gid("families", gp_fam)}, add_children=[{"ancestry_id": sib_anc}]): "applied",
        b.file("add_family", name="g-parents-for-dad", family={"father_ancestry_id": sib_anc, "children_ancestry_ids": [dad_anc]}): "held",
        # Chris himself: living, an adult. An addition about him goes in (0.7.0); a correction to his record is still his to approve
        b.file("add_event", name="j-me-addition", subject={"ancestry_id": me_anc}, event={"type": "Residence", "date": "2015"}): "applied",
        b.file("update_person", name="k-me-correction", subject={"ancestry_id": me_anc}, set={"nickname": "M"}): "held",
    }
    out = b.run()
    for name, place in names.items():
        eq(b.where(name), place, f"{name}\n{out}")
    has(out, "k-me-correction.json: corrects a record on your direct line (")
    has(out, "a-new-parents.json: gives "); has(out, "Great Grandfather, on your direct line, new parents")
    has(out, "b-correction.json: corrects a record on your direct line (")
    has(out, "c-set-on-line.json: changes F"); has(out, ", a family on your direct line")
    has(out, "d-event.json: corrects an event on your direct line (")
    has(out, "g-parents-for-dad.json: gives "); has(out, "Dad Line, on your direct line, new parents")
    has(b.run("--held"), "rated 2 (normal)")
    out = b.run("--approve", "all")
    for name in ("a-new-parents", "b-correction", "c-set-on-line", "d-event", "g-parents-for-dad"):
        eq(b.where(name), "applied", out)
    # 0.5.0: taking an ancestor of his out of a family is said to be what it is
    mine = b.file("move_child", name="h-move-on-line", child={"ancestry_id": gm_anc}, to={"gramps_id": ofid}, **{"from": w.gid("families", gp_fam)})
    away_f, _ = w.person("Far", "Away", "M", born=1850, died=1920)
    away, away_anc = w.person("Further", "Away", "M", born=1880, died=1950)
    other = b.file("move_child", name="i-move-off-line", child={"ancestry_id": away_anc}, to={"gramps_id": ofid},
                   **{"from": w.gid("families", w.family(away_f, None, [away]))})
    out = b.run()
    has(out, "h-move-on-line.json: takes "); has(out, "Grand Mother, on your direct line, out of a family: your own ancestry changes")
    has(out, "i-move-off-line.json: takes a child out of a family")


def test_caveats_go_on_the_citation_and_a_family_can_be_cited(w, b):
    fa, fa_anc = w.person("Cited", "Father", "M", born=1850, died=1920)
    mo, _ = w.person("Cited", "Mother", "F", born=1852, died=1925)
    fam = w.family(fa, mo, []); fid = w.gid("families", fam)
    ev = b.file("add_event", subject={"ancestry_id": fa_anc}, event={"type": "Residence", "date": "1900"}, confidence=3,
                citation={"source_title": "Test census", "page": "sheet 4", "tier": "compiled"}, caveats=["Ages are off by two.", "Street not legible."])
    fc = b.file("add_citation", subject=None, family=fid, citation=cit(page="marriage index", confidence=2),
                caveats="The index has no image.")
    out = b.run()
    eq(b.where(ev), "applied", out); eq(b.where(fc), "applied", out)
    res = w.events_of(fa, "Residence")[0]
    c = w.get("citations", res["citation_list"][0])
    eq(c["confidence"], 3)
    texts = [w.get("notes", h)["text"]["string"] for h in c["note_list"]]
    assert any(t.startswith("Caveat (karel, ") and t.endswith("Ages are off by two.; Street not legible.") for t in texts), texts
    eq(all(not w.get("notes", h)["private"] for h in c["note_list"]), True, "caveats are public notes")
    fcit = w.get("citations", w.get("families", fam)["citation_list"][0])
    eq(fcit["page"], "marriage index")
    assert any(w.get("notes", h)["text"]["string"].endswith("The index has no image.") for h in fcit["note_list"])
    listing = ap.describe(json.loads((ap.APPLIED / f"{ev}.json").read_text()), ap.Tree(ap.Api()))
    has(listing, "rated 3 (high)"); has(listing, "caveats: Ages are off by two.; Street not legible.")


def test_rate_gives_citations_a_tier_confidence_and_caveats(w, b):
    per, anc = w.person("Rated", "Person", "M", born=1850, died=1910)
    src = w.make("sources", {"_class": "Source", "title": "Imported index", "author": "", "pubinfo": "", "private": False, "tag_list": []})
    def citation(page, conf=2, tier=None):
        h = w.make("citations", {"_class": "Citation", "source_handle": src, "page": page, "confidence": conf, "private": False,
                                 "tag_list": [], "note_list": [], "media_list": [],
                                 "attribute_list": [ap.attr("Tier", tier, "SrcAttribute")] if tier else []})
        p = w.get("people", per); p["citation_list"] = p.get("citation_list", []) + [h]; w.send("PUT", f"people/{per}", json=p)
        return h
    c1, c2, c3 = citation("entry 1"), citation("entry 2", tier="index"), citation("entry 3")
    (ap.INBOX / "scan.png").write_bytes(b"\x89PNG fake")
    g = lambda h: w.gid("citations", h)
    good = b.file("rate", ancestry_attached=None, ratings=[
        {"citation": g(c1), "tier": "index", "confidence": 1, "caveats": "Common name; nothing ties it to him."},
        {"citation": g(c2), "tier": "record", "confidence": 4, "image": "scan.png", "transcription": "Rated Person, died 1910",
         "reasoning": "The image shows his name, his wife and the farm."}])
    bad = {
        b.file("rate", ratings=[{"citation": "C9999", "tier": "index", "confidence": 2}]): "not found",
        b.file("rate", ratings=[{"citation": g(c3), "tier": "index", "confidence": 3}]): "too high for tier index",
        b.file("rate", ratings=[{"citation": g(c3), "tier": "record", "confidence": 4}]): "needs the record's image",
        b.file("rate", ratings=[{"citation": g(c3), "tier": "index", "confidence": 2}, {"citation": g(c3), "tier": "index", "confidence": 1}]): "rated twice",
        b.file("rate", ratings=[]): "ratings must be a list",
        b.file("rate", ratings=[{"citation": g(c3), "tier": "guess", "confidence": 1}]): "tier must be one of",
    }
    out = b.run()
    eq(b.where(good), "applied", out)
    for name, why in bad.items():
        eq(b.where(name), "rejected", f"{name}\n{out}"); has(b.reason(name), why)
    one, two = w.get("citations", c1), w.get("citations", c2)
    eq((one["confidence"], [a["value"] for a in one["attribute_list"] if a["type"] == "Tier"]), (1, ["index"]))
    eq((two["confidence"], [a["value"] for a in two["attribute_list"] if a["type"] == "Tier"]), (4, ["record"]))
    eq(len(two["media_list"]), 1)
    t1 = [w.get("notes", h)["text"]["string"] for h in one["note_list"]]
    assert any("rated index, 1 (low). test reason" in t for t in t1) and any(t.endswith("nothing ties it to him.") for t in t1), t1
    t2 = [w.get("notes", h)["text"]["string"] for h in two["note_list"]]
    assert any("The image shows his name" in t for t in t2) and any(t.startswith("Transcription (as written)") for t in t2), t2
    has(out, "rate for 2 citation(s)"); assert (ap.APPLIED / "scan.png").exists()
    has(b.run("--undo", good), ": undone")
    eq((w.get("citations", c1)["confidence"], w.get("citations", c2)["confidence"]), (2, 2))
    eq([a["value"] for a in w.get("citations", c2)["attribute_list"] if a["type"] == "Tier"], ["index"])


def test_what_depends_on_a_waiting_person_waits_too(w, b):
    gp, gp_anc = w.person("Grand", "Parent", "M", born=1900, died=1980)
    parent, child, spouse = anc_id(), anc_id(), anc_id()
    names = [
        b.file("add_person", name="001-parent", person=new_person(parent, "Living", "Parent", "F", birth={"date": "1950"}, private=True),
               relations={"father_ancestry_id": gp_anc}),
        b.file("add_person", name="002-child", person=new_person(child, "Living", "Child", "M", birth={"date": "1975"}, private=True),
               relations={"mother_ancestry_id": parent, "father_ancestry_id": spouse}),
        b.file("add_person", name="003-spouse", person=new_person(spouse, "Living", "Spouse", "M", private=True),
               relations={"spouse_ancestry_id": parent}),
        b.file("add_event", name="004-event", subject={"ancestry_id": child}, event={"type": "Residence", "date": "2019", "private": True}, citation=cit()),
        b.file("update_family", name="005-family", family={"father": {"ancestry_id": spouse}, "mother": {"ancestry_id": parent}},
               set={"private": True}),
    ]
    out = b.run()
    for n in names:
        eq(b.where(n), "held", f"{n}\n{out}")
    lacks(out, "APPLIED"); lacks(out, "REJECT")
    eq(w.by_anc(parent), None)
    listing = b.run("--held")
    has(listing, "5 proposal(s) waiting")
    has(listing, "child of Living Spouse (also new, in this batch) × Living Parent, born 1950 (also new, in this batch)")
    has(listing, "waits for Living Parent, born 1950, who is not approved yet")
    out = b.run("--approve", "001-parent")
    eq(b.where("001-parent"), "applied", out)
    for n in names[1:]:
        eq(b.where(n), "held", f"{n} still waits for its own approval\n{out}")
    b.run("--held")
    out = b.run("--approve", "all")
    for n in names:
        eq(b.where(n), "applied", f"{n}\n{out}")
    p, c, s = w.by_anc(parent), w.by_anc(child), w.by_anc(spouse)
    fam = w.families_of(p["handle"])
    eq(len(fam), 1); eq(fam[0]["father_handle"], s["handle"]); eq([x["ref"] for x in fam[0]["child_ref_list"]], [c["handle"]])
    eq(fam[0]["private"], True)
    eq(w.events_of(c["handle"], "Residence")[0]["private"], True)


def test_refusing_a_proposal(w, b):
    gp, gp_anc = w.person("Grand", "Refuse", "M", born=1900, died=1980)
    parent = anc_id()
    one = b.file("add_person", name="001-wrong", person=new_person(parent, "Wrong", "Generation", birth={"date": "1993"}, private=True),
                 relations={"father_ancestry_id": gp_anc, "father_rel": "Adopted"})
    two = b.file("add_event", name="002-event", subject={"ancestry_id": parent}, event={"type": "Death", "date": "2019"}, citation=cit())
    b.run()
    eq(b.where(one), "held"); eq(b.where(two), "held")
    out = b.run("--reject", "001", "--reason", "not their son, he is their nephew")
    has(out, "refused 001-wrong"); eq(b.where(one), "rejected"); has(b.reason(one), "their nephew")
    b.run()
    eq(b.where(two), "rejected", "what depended on it is rejected on the next run"); has(b.reason(two), "subject not found")
    eq(w.by_anc(parent), None)


def test_a_corrected_file_replaces_the_held_one(w, b):
    per, anc = w.person("Correct", "Me", "M", born=1834)
    name = b.file("update_person", name="fix-name", subject={"ancestry_id": anc}, set={"surname": "Wrnog"}, citation=cit(confidence=1))
    b.run(); b.run("--held")
    b.file("update_person", name="fix-name", subject={"ancestry_id": anc}, set={"surname": "Right"}, citation=cit(confidence=1))
    out = b.run("--approve", "all")                         # the approval was for the old text
    lacks(out, "APPLIED"); eq(b.where(name), "held")
    has(b.run("--held"), "Correct Me  →  Correct Right")
    has(b.run("--approve", "all"), "APPLIED")
    eq(ap.name_text(w.get("people", per)["primary_name"]), "Correct Right")


# ---------------------------------------------------------------- the change actions
def test_update_person(w, b):
    e_wrong, e_right = w.event("Birth", (1898,)), w.event("Birth", (1899, 7, 4))
    per, anc = w.person("Anna", "", "F", born=None, events=[e_wrong, e_right])
    wrong_sex, ws_anc = w.person("Jane", "Wrongsex", "M", born=1880)
    first = b.file("update_person", subject={"ancestry_id": anc},
                   set={"surname": "Suchomel", "married_surname": "Wacek", "also_known_as": ["Annie Wacek", {"first_name": "Anna", "surname": "Sukomel"}],
                        "nickname": "Nan", "call_name": "Ann", "suffix": "Sr.", "private": True, "prefer_event": w.gid("events", e_right)},
                   citation=cit())
    second = b.file("update_person", subject={"gramps_id": w.gid("people", wrong_sex)}, set={"gender": "F"})
    bad = [b.file("update_person", subject={"ancestry_id": anc}, set={"birth_year": 1871}),
           b.file("update_person", subject={"ancestry_id": anc}, set={"surname": ""}),
           b.file("update_person", subject={"ancestry_id": anc}, set={}),
           b.file("update_person", subject={"ancestry_id": anc}, set={"prefer_event": "E99999"}),
           b.file("update_person", subject={"ancestry_id": ws_anc}, set={"prefer_event": w.gid("events", e_right)})]
    out = b.run()
    for n in bad:
        eq(b.where(n), "rejected", out)
    b.approve_all()
    eq(b.where(first), "applied"); eq(b.where(second), "applied")
    p = w.get("people", per)
    pn = p["primary_name"]
    eq((pn["first_name"], pn["surname_list"][0]["surname"], pn["suffix"], pn["call"], pn["nick"]), ("Anna", "Suchomel", "Sr.", "Ann", "Nan"))
    eq(sorted((n["type"], ap.name_text(n)) for n in p["alternate_names"]),
       [("Also Known As", "Anna Sukomel"), ("Also Known As", "Annie Wacek"), ("Married Name", "Anna Wacek")])
    eq(p["private"], True); eq(len(p["citation_list"]), 1)
    eq(p["event_ref_list"][0]["ref"], e_right); eq(p["birth_ref_index"], 0, "the preferred birth is the main one")
    eq(w.get("people", wrong_sex)["gender"], 0)
    bare_anc = anc_id()
    bare = w.make("people", {"_class": "Person", "gender": 0, "primary_name": {"_class": "Name", "first_name": "Joann", "surname_list": []},
                             "attribute_list": [ap.attr("Ancestry ID", bare_anc)],
                             "event_ref_list": [{"_class": "EventRef", "ref": w.event("Birth", (1834, 6, 21)), "role": "Primary"}]})
    b.file("update_person", subject={"ancestry_id": bare_anc}, set={"first_name": "JoAnn", "surname": "LaMotte", "married_surname": "Wood"})
    b.run(); b.approve_all()
    eq(ap.name_text(w.get("people", bare)["primary_name"]), "JoAnn LaMotte", "a name that had no surname entry at all")
    again = b.file("update_person", subject={"ancestry_id": anc}, set={"surname": "Suchomel", "married_surname": "wacek", "also_known_as": "Annie Wacek", "private": True})
    b.run(); out = b.approve_all()
    has(out, "nothing (already so)"); eq(b.where(again), "applied")
    eq(len(w.get("people", per)["alternate_names"]), 3, "filing it again adds nothing")


def test_update_person_takes_a_guessed_surname_off(w, b):
    """A wife who was filed under her husband's surname. No source gives her own, so it comes off the birth name and
    the married name stays (0.7.3). An empty set.surname is still refused: a surname never goes by accident."""
    per, anc = w.person("Sigrid", "Halvorsen", "F", born=1835)
    lone, lone_anc = w.person("Dagny", "Brekke", "F", born=1860)
    bare, bare_anc = w.person("Ingeborg", "", "F", born=1840)
    bad = {
        b.file("update_person", subject={"ancestry_id": anc}, set={"surname_unknown": False}): "may only be true",
        b.file("update_person", subject={"ancestry_id": anc}, set={"surname_unknown": "yes"}): "may only be true",
        b.file("update_person", subject={"ancestry_id": anc}, set={"surname_unknown": True, "surname": "Aasen"}): "a surname is given",
        b.file("update_person", subject={"ancestry_id": anc}, set={"surname": ""}): '"surname_unknown": true',
    }
    name = b.file("update_person", name="sigrid", subject={"ancestry_id": anc}, citation=cit(confidence=1),
                  set={"first_name": "Sigrid Marie", "surname_unknown": True, "married_surname": "Halvorsen"})
    alone = b.file("update_person", name="dagny", subject={"ancestry_id": lone_anc}, set={"surname_unknown": True}, citation=cit(confidence=1))
    nothing = b.file("update_person", name="ingeborg", subject={"ancestry_id": bare_anc}, set={"surname_unknown": True}, citation=cit(confidence=1))
    out = b.run()
    for n, why in bad.items():
        eq(b.where(n), "rejected", f"{n}\n{out}"); has(b.reason(n), why)
    for n in (name, alone, nothing):                    # a weak source: each waits, and --held says what it would do
        eq(b.where(n), "held", f"{n}\n{out}")
    listing = b.run("--held")
    has(listing, "name: Sigrid Halvorsen  →  Sigrid Marie")
    has(listing, "no birth surname is known: Halvorsen is taken off the birth name; it stays on the record as a married or other name")
    has(listing, "adds the married name Halvorsen")
    has(listing, "name: Dagny Brekke  →  Dagny")
    has(listing, "no birth surname is known: Brekke is taken off the birth name; it is kept nowhere else on the record")
    has(listing, "none is on the record now: nothing is taken off")
    out = b.run("--approve", "all")
    for n in (name, alone, nothing):
        eq(b.where(n), "applied", f"{n}\n{out}")
    p = w.get("people", per)
    eq(ap.name_text(p["primary_name"]), "Sigrid Marie"); eq(ap.surnames_of(p["primary_name"]), "")
    eq(len(p["primary_name"]["surname_list"]), 1, "one empty surname entry, as add_person files a first name alone")
    eq([(n["type"], ap.name_text(n)) for n in p["alternate_names"]], [("Married Name", "Sigrid Marie Halvorsen")])
    eq(ap.name_text(w.get("people", lone)["primary_name"]), "Dagny")
    eq(ap.name_text(w.get("people", bare)["primary_name"]), "Ingeborg")
    again = b.file("update_person", name="sigrid-again", subject={"ancestry_id": anc}, set={"surname_unknown": True, "married_surname": "Halvorsen"})
    out = b.run()                                       # an ordinary source, not on Chris's line: it goes in without waiting
    has(out, "nothing (already so)"); eq(b.where(again), "applied")
    eq(len(w.get("people", per)["alternate_names"]), 1, "filing it again adds nothing")
    has(b.run("--undo", "dagny"), ": undone")
    eq(ap.name_text(w.get("people", lone)["primary_name"]), "Dagny Brekke", "undo puts the surname back")
    # when a record does give her own surname later, the usual correction puts it on
    back = b.file("update_person", name="sigrid-found", subject={"ancestry_id": anc}, set={"surname": "Tollefsen"})
    b.run()
    eq(b.where(back), "applied"); eq(ap.name_text(w.get("people", per)["primary_name"]), "Sigrid Marie Tollefsen")


def test_update_family(w, b):
    fa, fa_anc = w.person("Anton", "Wacek", "M", born=1866)
    mo, mo_anc = w.person("Anna", "Suchomel", "F", born=1871)
    k1, a1 = w.person("Lillian", "Wacek", "F", born=1895)
    k2, a2 = w.person("Caroline", "Wacek", "F", born=1899)
    fam = w.family(fa, None, [k1])
    fid = w.gid("families", fam)
    name = b.file("update_family", family={"gramps_id": fid}, set={"mother": {"ancestry_id": mo_anc}, "type": "Married"},
                  add_children=[{"ancestry_id": a2}], citation=cit(confidence=1))
    out = b.run(); eq(b.where(name), "held", out)
    listing = b.run("--held")
    has(listing, f"CHANGE FAMILY  {fid}"); has(listing, "mother: "); has(listing, "Anna Suchomel"); has(listing, "Caroline Wacek (1899–)  (by birth)")
    has(b.run("--approve", "all"), "APPLIED")
    f = w.get("families", fam)
    eq((f["father_handle"], f["mother_handle"], f["type"]), (fa, mo, "Married"))
    eq([c["ref"] for c in f["child_ref_list"]], [k1, k2]); eq(len(f["citation_list"]), 1)
    eq(w.get("people", mo)["family_list"], [fam]); eq(w.get("people", k2)["parent_family_list"], [fam])
    eq(w.get("people", fa)["family_list"], [fam])

    # swap father and mother; a parent is never replaced
    stranger, st_anc = w.person("Some", "Stranger", "M", born=1860)
    swap = b.file("update_family", family={"gramps_id": fid}, set={"father": {"ancestry_id": mo_anc}, "mother": {"ancestry_id": fa_anc}},
                  citation=cit(confidence=1))
    replace = b.file("update_family", family={"gramps_id": fid}, set={"father": {"ancestry_id": st_anc}})
    half = b.file("update_family", family={"gramps_id": fid}, set={"mother": {"ancestry_id": fa_anc}})
    as_child = b.file("update_family", family={"gramps_id": fid}, add_children=[{"ancestry_id": fa_anc}])
    out = b.run()
    eq(b.where(replace), "rejected", out); has(b.reason(replace), "replace a parent")
    eq(b.where(half), "rejected"); has(b.reason(half), "same person")
    eq(b.where(as_child), "rejected"); has(b.reason(as_child), "cannot also be its child")
    b.approve_all()
    eq(b.where(swap), "applied")
    f = w.get("families", fam)
    eq((f["father_handle"], f["mother_handle"]), (mo, fa))
    eq(w.get("people", mo)["family_list"], [fam]); eq(w.get("people", fa)["family_list"], [fam])


def test_update_family_adoption_and_second_parents(w, b):
    birth_f, bf_anc = w.person("Hugo", "Birth", "M", born=1849)
    birth_m, bm_anc = w.person("Ida", "Birth", "F", born=1850)
    adopt_f, af_anc = w.person("Emil", "Adopt", "M", born=1845)
    adopt_m, am_anc = w.person("Olga", "Adopt", "F", born=1846)
    child, child_anc = w.person("Vera", "Adopt", "F", born=1870)
    birth_fam = w.family(birth_f, birth_m, [child])
    adopt_fam = w.family(adopt_f, adopt_m)
    wrong = b.file("update_family", family={"gramps_id": w.gid("families", adopt_fam)}, add_children=[{"ancestry_id": child_anc}])
    right = b.file("update_family", family={"gramps_id": w.gid("families", adopt_fam)}, add_children=[{"ancestry_id": child_anc, "rel": "Adopted"}])
    step = b.file("update_family", family={"father": {"ancestry_id": af_anc}, "mother": {"ancestry_id": am_anc}},
                  add_children=[{"ancestry_id": child_anc, "father_rel": "Adopted", "mother_rel": "Stepchild"}])
    out = b.run()
    eq(b.where(wrong), "rejected", out); has(b.reason(wrong), "already has a father by birth")
    b.approve_all()
    eq(b.where(right), "applied"); eq(b.where(step), "applied")
    eq(sorted(w.get("people", child)["parent_family_list"]), sorted([birth_fam, adopt_fam]))
    ref = w.get("families", adopt_fam)["child_ref_list"][0]
    eq((ref["frel"], ref["mrel"]), ("Adopted", "Stepchild"), "the relationship of a child already there can be corrected")
    # the same father in two families: merge, do not link twice
    half_fam = w.family(birth_f, None)
    twice = b.file("update_family", family={"gramps_id": w.gid("families", half_fam)}, add_children=[{"ancestry_id": child_anc}])
    b.run()
    eq(b.where(twice), "rejected"); has(b.reason(twice), "merge the two families")
    # and a couple that already has a family is not given a second one
    lone = w.family(adopt_f, None)
    dup = b.file("update_family", family={"gramps_id": w.gid("families", lone)}, set={"mother": {"ancestry_id": am_anc}})
    b.run()
    eq(b.where(dup), "rejected"); has(b.reason(dup), "use merge_family")


def test_move_child(w, b):
    """0.5.0: someone filed under the wrong parents is taken out and put where they belong. It always waits for
    Chris, says in plain words what it takes away, and an undo puts every link back."""
    gf, _ = w.person("Bartolomej", "Lukas", "M", born=1898)
    gm, _ = w.person("Bozena", "Tauber", "F", born=1897, died=1975)
    marie, _ = w.person("Marie", "Lukasova", "F", born=1922, died=1964)
    anna, _ = w.person("Anna", "Lukasova", "F", born=1931, died=1996)
    jar, _ = w.person("Jitka", "Kopecka", "F", born=None)      # the granddaughter, filed as a daughter
    husband, _ = w.person("Hubert", "Jarolim", "M", born=None)
    son, _ = w.person("Otakar", "Jarolim", "M", born=None)
    wrong = w.family(gf, gm, [marie, jar, anna])
    own = w.family(husband, jar, [son])
    everyone, fams = [gf, gm, marie, anna, jar, husband, son], [wrong, own]
    was, own_was = snapshot(w, everyone, fams), snapshot(w, [husband, son], [own])
    wid = w.gid("families", wrong)
    name = b.file("move_child", child={"gramps_id": w.gid("people", jar)}, to={"mother": {"gramps_id": w.gid("people", marie)}},
                  citation=cit(tier="compiled", confidence=3, source_title="A chart drawn by the family", page="the chart"),
                  **{"from": {"gramps_id": wid}})
    out = b.run()
    eq(b.where(name), "held", out); has(out, "takes a child out of a family")
    eq(snapshot(w, everyone, fams), was, "nothing changes before Chris approves")
    listing = b.run("--held")
    has(listing, "MOVE CHILD"); has(listing, "Jitka Kopecka (no dates)")
    has(listing, f"out of  {wid} ("); has(listing, "where they are a child by birth")
    has(listing, "staying there: "); has(listing, "Marie Lukasova (1922–1964)"); has(listing, "Anna Lukasova (1931–1996)")
    has(listing, "into    a new family (father: not named; mother: "); has(listing, "as a child by birth")
    has(listing, "A chart drawn by the family"); has(listing, "rated 3 (high)")
    out = b.run("--approve", "all")
    has(out, "APPLIED"); eq(b.where(name), "applied", out)
    eq([c["ref"] for c in w.get("families", wrong)["child_ref_list"]], [marie, anna], "the others stay, in their order")
    made = w.families_of(marie)
    eq(len(made), 1, "one new family, with Marie as the mother")
    made = made[0]
    eq((made["father_handle"] or None, made["mother_handle"]), (None, marie))
    eq([(c["ref"], c["frel"], c["mrel"]) for c in made["child_ref_list"]], [(jar, "Birth", "Birth")])
    eq(len(made["citation_list"]), 1, "the citation is on the family she was put into")
    c = w.get("citations", made["citation_list"][0])
    eq((c["confidence"], w.get("sources", c["source_handle"])["title"]), (3, "A chart drawn by the family"))
    per = w.get("people", jar)
    eq(per["parent_family_list"], [made["handle"]]); eq(per["family_list"], [own])
    eq(w.get("people", marie)["family_list"], [made["handle"]])
    said = [w.get("notes", h)["text"]["string"] for h in per["note_list"]]
    eq(len(said), 1, "what the tree said before stays on the record")
    has(said[0], f"a family link on this record was corrected ({name}.json)")
    has(said[0], f"was recorded as a child of Bartolomej Lukas and Bozena Tauber (family {wid}).")
    note_h = per["note_list"][0]
    eq(snapshot(w, [husband, son], [own]), own_was, "her own family is not touched")
    assert (ap.UNDO / f"{name}.undo.json").exists()
    # filed a second time it changes nothing, so it does not wait and nothing is written
    again = b.file("move_child", child={"gramps_id": w.gid("people", jar)}, to={"mother": {"gramps_id": w.gid("people", marie)}},
                   **{"from": {"gramps_id": wid}})
    after = snapshot(w, everyone, fams + [made["handle"]])
    out = b.run()
    eq(b.where(again), "applied", out); lacks(out, "HOLD"); has(out, "already so")
    eq(snapshot(w, everyone, fams + [made["handle"]]), after)
    # undo: every link is back, and the family that was made is gone
    has(b.run("--undo", name), ": undone")
    eq(b.where(name), "rejected")
    strip_tags = lambda s: re.sub(r'"tag_list": \[[^\]]*\]', '"tag_list": []', s)
    eq(strip_tags(snapshot(w, everyone, fams)), strip_tags(was), "everything is as it was")
    eq(w.get("families", made["handle"]), None, "the family that was made is gone")
    eq(w.get("people", jar)["parent_family_list"], [wrong]); eq(w.get("people", marie)["family_list"], [])
    eq(w.get("notes", note_h), None, "and so is the note")


def test_move_child_into_a_family_that_is_there(w, b):
    fa, fa_anc = w.person("Otto", "Right", "M", born=1850)
    mo, mo_anc = w.person("Ida", "Right", "F", born=1852)
    k1, _ = w.person("Emil", "Right", "M", born=1875)
    other_f, _ = w.person("Karl", "Wrong", "M", born=1848)
    other_m, _ = w.person("Lena", "Wrong", "F", born=1849)
    stay, _ = w.person("Paul", "Wrong", "M", born=1872)
    kid, kid_anc = w.person("Rosa", "Right", "F", born=1878)
    wrong, right = w.family(other_f, other_m, [kid, stay]), w.family(fa, mo, [k1])
    wid, rid = w.gid("families", wrong), w.gid("families", right)
    # the destination named by its parents (they have one family) and by its Gramps ID: the same thing
    by_parents = b.file("move_child", child={"ancestry_id": kid_anc}, to={"father": {"ancestry_id": fa_anc}, "mother": {"ancestry_id": mo_anc}},
                        **{"from": wid})
    out = b.run(); eq(b.where(by_parents), "held", out)
    listing = b.run("--held")
    has(listing, f"into    {rid} ("); has(listing, "already there: "); has(listing, "Emil Right (1875–)")
    has(listing, "staying there: "); has(listing, "Paul Wrong (1872–)")
    has(b.run("--approve", "all"), "APPLIED")
    eq([c["ref"] for c in w.get("families", wrong)["child_ref_list"]], [stay])
    eq([c["ref"] for c in w.get("families", right)["child_ref_list"]], [k1, kid], "added after the children already there")
    eq(w.get("people", kid)["parent_family_list"], [right]); eq(len(w.get("families", right)["citation_list"]), 1)
    eq(len(w.families_of(fa)), 1, "no second family was made for the couple")
    # someone linked to both families by mistake: the move takes the wrong link away and keeps the right one as it is
    twice, twice_anc = w.person("Max", "Right", "M", born=1880)
    for fam in (wrong, right):
        f = w.get("families", fam)
        f["child_ref_list"].append({"_class": "ChildRef", "ref": twice, "frel": "Birth", "mrel": "Birth", "private": False})
        w.send("PUT", f"families/{fam}", json=f)
    eq(sorted(w.get("people", twice)["parent_family_list"]), sorted([wrong, right]))
    both = b.file("move_child", child={"ancestry_id": twice_anc}, to=rid, **{"from": wid})
    b.run(); has(b.run("--held"), "where they are a child already: nothing is added")
    out = b.run("--approve", "all")
    eq(b.where(both), "applied", out)
    eq(w.get("people", twice)["parent_family_list"], [right])
    eq([c["ref"] for c in w.get("families", right)["child_ref_list"]].count(twice), 1, "not linked a second time")
    # an adopted child goes into the adoptive family as adopted
    adopted, ad_anc = w.person("Vera", "Taken", "F", born=1882)
    f = w.get("families", wrong)
    f["child_ref_list"].append({"_class": "ChildRef", "ref": adopted, "frel": "Birth", "mrel": "Birth", "private": False})
    w.send("PUT", f"families/{wrong}", json=f)
    as_adopted = b.file("move_child", child={"ancestry_id": ad_anc}, to=rid, rel="Adopted", **{"from": wid})
    b.run(); listing = b.run("--held")
    has(listing, "as a child (father: adopted, mother: adopted)")
    b.run("--approve", "all")
    ref = [c for c in w.get("families", right)["child_ref_list"] if c["ref"] == adopted][0]
    eq((ref["frel"], ref["mrel"]), ("Adopted", "Adopted"))


def test_move_child_with_nowhere_to_go(w, b):
    """With no 'to' the link is only taken away. That is allowed when the person is still tied to somebody."""
    fa, _ = w.person("Josef", "Only", "M", born=1850)
    mo, _ = w.person("Marta", "Only", "F", born=1852)
    kid, kid_anc = w.person("Alone", "Only", "F", born=1878)
    married, married_anc = w.person("Wed", "Only", "F", born=1880)
    husband, _ = w.person("Hans", "Other", "M", born=1878)
    fam = w.family(fa, mo, [kid, married])
    own = w.family(husband, married)
    fid = w.gid("families", fam)
    lonely = b.file("move_child", child={"ancestry_id": kid_anc}, **{"from": fid})
    fine = b.file("move_child", child={"ancestry_id": married_anc}, **{"from": fid})
    out = b.run()
    eq(b.where(lonely), "rejected", out); has(b.reason(lonely), "would be left linked to no one")
    eq(b.where(fine), "held", out)
    has(b.run("--held"), "into    no family: the link is taken away and nothing is put in its place")
    has(b.run("--approve", "all"), "APPLIED")
    eq([c["ref"] for c in w.get("families", fam)["child_ref_list"]], [kid])
    per = w.get("people", married)
    eq((per["parent_family_list"], per["family_list"]), ([], [own]))
    eq(len(per["citation_list"]), 1, "with no family to put it on, the citation goes on the person")
    has(b.run("--undo", fine), ": undone")
    eq([c["ref"] for c in w.get("families", fam)["child_ref_list"]], [kid, married])
    per = w.get("people", married)
    eq((per["parent_family_list"], per["citation_list"]), ([fam], []))


def test_move_child_rejections(w, b):
    fa, fa_anc = w.person("Adam", "Strict", "M", born=1850)
    mo, mo_anc = w.person("Eva", "Strict", "F", born=1852)
    kid, kid_anc = w.person("Kain", "Strict", "M", born=1875)
    out_f, of_anc = w.person("Noah", "Elsewhere", "M", born=1848)
    out_m, om_anc = w.person("Naama", "Elsewhere", "F", born=1849)
    stranger, st_anc = w.person("Some", "Stranger", "M", born=1877)
    fam, other = w.family(fa, mo, [kid]), w.family(out_f, out_m)
    fid, oid = w.gid("families", fam), w.gid("families", other)
    twin_a, twin_b = w.family(out_f, None), w.family(out_f, None)       # two families with the same single parent
    # a third family in which the child already has parents by birth
    birth_f, _ = w.person("Seth", "Birth", "M", born=1845)
    birth_m, _ = w.person("Ada", "Birth", "F", born=1846)
    both, both_anc = w.person("Twice", "Born", "M", born=1876)
    birth_fam = w.family(birth_f, birth_m, [both])
    f = w.get("families", fam)
    f["child_ref_list"].append({"_class": "ChildRef", "ref": both, "frel": "Adopted", "mrel": "Adopted", "private": False})
    w.send("PUT", f"families/{fam}", json=f)
    was = snapshot(w, [fa, mo, kid, out_f, out_m, stranger, both], [fam, other, birth_fam])
    cases = {
        b.file("move_child", child={"ancestry_id": st_anc}, to=oid, **{"from": fid}): "is not a child in",
        b.file("move_child", child={"ancestry_id": kid_anc}, to=fid, **{"from": fid}): "from and to are the same family",
        b.file("move_child", child={"ancestry_id": kid_anc}, to={"father": {"ancestry_id": kid_anc}}, **{"from": fid}): "cannot also be its child",
        b.file("move_child", child={"ancestry_id": kid_anc}, to=oid, **{"from": "F99999"}): "from: family F99999 not found",
        b.file("move_child", child={"ancestry_id": kid_anc}, to="F99998", **{"from": fid}): "to: family F99998 not found",
        b.file("move_child", child={"ancestry_id": kid_anc}, to={"father": {"ancestry_id": of_anc}}, **{"from": fid}): "2 families have exactly these parents",
        b.file("move_child", child={"ancestry_id": kid_anc}, to={"father": {"ancestry_id": fa_anc}, "mother": {"ancestry_id": fa_anc}}, **{"from": fid}): "the same person",
        b.file("move_child", child={"ancestry_id": kid_anc}, to={"note": "her mother"}, **{"from": fid}): "to must be a family's Gramps ID",
        b.file("move_child", child={"ancestry_id": kid_anc}, to=oid, rel="Natural", **{"from": fid}): "child relationship must be one of",
        b.file("move_child", to=oid, **{"from": fid}): "child missing",
        b.file("move_child", child={"ancestry_id": kid_anc}, to=oid): "from: family must be given",
        b.file("move_child", child={"ancestry_id": "700000000001"}, to=oid, **{"from": fid}): "child not found in Gramps",
        b.file("move_child", child=kid_anc, to=oid, **{"from": fid}): "'child' must be an object",
        b.file("move_child", child={"ancestry_id": kid_anc}, to=[oid], **{"from": fid}): "'to' must be an object or a Gramps ID",
        b.file("move_child", child={"ancestry_id": kid_anc}, to=oid, citation=None, **{"from": fid}): "confidence missing",
        # by birth into a second set of parents while the first birth family still stands
        b.file("move_child", child={"ancestry_id": both_anc}, to=oid, **{"from": fid}): "already has a father by birth",
        b.file("update_family", family=fid, remove_children=[{"ancestry_id": kid_anc}]): "use move_child",
        b.file("remove_child", family=fid, child={"ancestry_id": kid_anc}): "use move_child",
        b.file("reparent", child={"ancestry_id": kid_anc}): "use move_child",
    }
    out = b.run()
    for name, why in cases.items():
        eq(b.where(name), "rejected", f"{name}: {why}\n{out}"); has(b.reason(name), why)
    eq(snapshot(w, [fa, mo, kid, out_f, out_m, stranger, both], [fam, other, birth_fam]), was, "nothing was touched")
    # the same move as adopted is fine: the birth family stands, and the adoptive link moves
    ok = b.file("move_child", child={"ancestry_id": both_anc}, to=oid, rel="Adopted", **{"from": fid})
    b.run(); out = b.approve_all()
    eq(b.where(ok), "applied", out)
    eq(sorted(w.get("people", both)["parent_family_list"]), sorted([birth_fam, other]))
    # with no citation and a rating it stands on the Ancestry tree, like any other claim, and says so
    bare = b.file("move_child", child={"ancestry_id": kid_anc}, to=oid, citation=None, confidence=3, **{"from": fid})
    b.run(); listing = b.run("--held")
    has(listing, "rated 1 (low): no citation, so the Ancestry tree is its source")


def test_move_child_dry_run_and_a_failure_half_way(w, b):
    fa, _ = w.person("Anton", "Half", "M", born=1850)
    mo, _ = w.person("Anna", "Half", "F", born=1852)
    kid, kid_anc = w.person("Moved", "Half", "F", born=1878)
    stays, _ = w.person("Stays", "Half", "F", born=1880)
    right_m, rm_anc = w.person("Berta", "Whole", "F", born=1855)
    wrong = w.family(fa, mo, [kid, stays])
    everyone, fams = [fa, mo, kid, stays, right_m], [wrong]
    was = snapshot(w, everyone, fams)
    name = b.file("move_child", child={"ancestry_id": kid_anc}, to={"mother": {"ancestry_id": rm_anc}}, **{"from": w.gid("families", wrong)})
    has(b.run("--dry-run"), "WOULD HOLD"); eq(snapshot(w, everyone, fams), was)
    b.run(); b.run("--held")
    strip_tags = lambda s: re.sub(r'"tag_list": \[[^\]]*\]', '"tag_list": []', s)
    # a failure at each step in turn, the last one after everything is written, while the result is checked:
    # each time everything is put back, the new family included, and the file waits for the next run
    steps = [("GET", f"people/{kid}", 0), ("POST", "families/", 0), ("PUT", f"people/{right_m}", 0), ("POST", "citations/", 0),
             ("PUT", f"families/{wrong}", 0), ("PUT", f"people/{kid}", 0), ("PUT", "families/", 1), ("GET", f"people/{kid}", 3)]
    for i, (method, path, skip) in enumerate(steps):
        FAULTS.append((method, path, 500, "boom", skip))
        out = b.run("--approve", "all") if i == 0 else b.run()
        has(out, "STOP at"); eq(b.where(name), "held", out)
        eq(FAULTS, [], f"the failure at step {i} ({method} {path}) was reached")
        eq(strip_tags(snapshot(w, everyone, fams)), strip_tags(was), f"everything is as it was after a failure at {method} {path}")
        eq(w.families_of(right_m), [], "the family that was half made is gone")
    # approved now, so a dry run goes through the move without writing anything
    out = b.run("--dry-run")
    has(out, "WOULD APPLY"); eq(strip_tags(snapshot(w, everyone, fams)), strip_tags(was)); eq(w.families_of(right_m), [])
    out = b.run()
    has(out, "APPLIED"); eq(b.where(name), "applied", out)
    made = w.families_of(right_m)
    eq(len(made), 1); eq(w.get("people", kid)["parent_family_list"], [made[0]["handle"]])
    eq([c["ref"] for c in w.get("families", wrong)["child_ref_list"]], [stays])


def test_move_child_to_a_parent_filed_in_the_same_batch(w, b):
    """The right parent may be new: once their own file is in, the move is looked at; while it waits, so does the move."""
    fa, _ = w.person("Anton", "Batch", "M", born=1850)
    mo, _ = w.person("Anna", "Batch", "F", born=1852)
    kid, kid_anc = w.person("Moved", "Batch", "F", born=1878)
    late, late_anc = w.person("Later", "Batch", "F", born=1990)
    wrong = w.family(fa, mo, [kid, late])
    wid = w.gid("families", wrong)
    old_m, living_m = anc_id(), anc_id()
    b.file("add_person", name="010-mother", person=new_person(old_m, "Berta", "New", "F", birth={"date": "1855"}))
    move = b.file("move_child", name="005-move", child={"ancestry_id": kid_anc}, to={"mother": {"ancestry_id": old_m}}, **{"from": wid})
    waiting = b.file("add_person", name="020-living", person=new_person(living_m, "Clara", "Living", "F", birth={"date": "1960"}, private=True))
    second = b.file("move_child", name="015-move", child={"ancestry_id": late_anc}, to={"mother": {"ancestry_id": living_m}}, **{"from": wid})
    out = b.run()
    eq(b.where("010-mother"), "applied", out); eq(b.where(move), "held"); has(out, "HOLD 005-move.json: takes a child out of a family")
    eq(b.where(waiting), "held"); eq(b.where(second), "held"); has(out, "HOLD 015-move.json: waits for Clara Living")
    listing = b.run("--held")
    has(listing, "mother: Clara Living, born 1960 (also new, in this batch)")
    out = b.run("--approve", "all")
    eq(out.count("APPLIED"), 3, out)
    for child, anc in ((kid, old_m), (late, living_m)):
        fams = w.families_of(w.by_anc(anc)["handle"])
        eq(len(fams), 1); eq(w.get("people", child)["parent_family_list"], [fams[0]["handle"]])
    eq(w.get("families", wrong)["child_ref_list"], [])


# ---------------------------------------------------------------- not on Ancestry (0.6.0)
PAPER = dict(tier="compiled", confidence=3, source_title="Chart of the Paper family, drawn by a cousin, 2011", page="left branch",
             author="A cousin")


def local(lid, first, surname, gender="M", born=None, died=None, **kw):
    """The 'person' of an add_person for someone who is not in the Ancestry tree."""
    pe = {"local_id": lid, "first_name": first, "surname": surname, "gender": gender, **kw}
    if born: pe["birth"] = {"date": str(born)}
    if died: pe["death"] = {"date": str(died)}
    return pe


def test_a_person_who_is_not_in_the_ancestry_tree(w, b):
    """A relative known from a family paper goes in on that paper alone: no Ancestry ID, a local ID in its place."""
    mo, mo_anc = w.person("Marta", "Paper", "F", born=1890, died=1960)
    before = len(w.send("GET", "people/", params={"page": 1, "pagesize": 5000}))
    son = b.file("add_person", ancestry_attached=False, citation=cit(**PAPER),
                 person=local("CZ-0001", "Rudolf", "Paper", born="1915-05-17", died="1975-03-01"),
                 relations={"mother_gramps_id": w.gid("people", mo)})
    out = b.run()
    eq(b.where(son), "applied", out); lacks(out, "HOLD")
    p = w.by_local("CZ-0001")
    eq({a["type"]: a["value"] for a in p["attribute_list"]}, {"Local ID": "CZ-0001"}, "a local ID and no Ancestry ID")
    fam = w.families_of(mo)
    eq(len(fam), 1); eq([c["ref"] for c in fam[0]["child_ref_list"]], [p["handle"]])
    c = w.get("citations", p["citation_list"][0])
    eq(w.get("sources", c["source_handle"])["title"], PAPER["source_title"], "cited to the paper, not to the Ancestry tree")
    eq(c["confidence"], 3)
    # from here on he is named by local ID or by Gramps ID, and may be the parent of someone new
    ev = b.file("add_event", ancestry_attached=False, subject={"local_id": "CZ-0001"}, citation=cit(**PAPER),
                event={"type": "Residence", "date": "1950", "place": "Testov"})
    ev2 = b.file("add_event", ancestry_attached=False, subject={"gramps_id": p["gramps_id"]}, citation=cit(**PAPER),
                 event={"type": "Occupation", "date": "1951", "description": "miller"})
    kid = b.file("add_person", ancestry_attached=False, citation=cit(**PAPER),
                 person=local("CZ-0002", "Dana", "Paper", "F", born=1940, died=2001), relations={"father_local_id": "CZ-0001"})
    out = b.run()
    has(out, "1 with a local ID")
    for name in (ev, ev2, kid):
        eq(b.where(name), "applied", out)
    eq(len(w.events_of(p["handle"])), 4, "birth, death and the two events")
    d = w.by_local("CZ-0002")
    eq(w.get("families", d["parent_family_list"][0])["father_handle"], p["handle"])
    # the same local ID again is the same person: never a second one
    again = b.file("add_person", ancestry_attached=False, citation=cit(**PAPER),
                   person=local("CZ-0001", "Somebody", "Else", died=1900), relations={"mother_gramps_id": w.gid("people", mo)})
    b.run()
    eq(b.where(again), "rejected"); has(b.reason(again), "already exists in Gramps"); has(b.reason(again), "local_id CZ-0001 is")
    has(b.reason(again), "Rudolf Paper")
    eq(len(w.send("GET", "people/", params={"page": 1, "pagesize": 5000})), before + 2)


def test_new_people_with_local_ids_in_one_batch(w, b):
    """New people who name each other by local ID: parents before children, a couple linked once, and whoever
    depends on someone waiting for Chris waits too."""
    kin, kin_anc = w.person("Old", "Batch", "M", born=1870, died=1940)
    own = cit(**PAPER)
    b.file("add_person", "003-child", ancestry_attached=False, citation=own,
           person=local("K-3", "Child", "Batch", "F", born=1930, died=1999), relations={"father_local_id": "K-1", "mother_local_id": "K-2"})
    b.file("add_person", "001-father", ancestry_attached=False, citation=own,
           person=local("K-1", "Father", "Batch", born=1900, died=1970),
           relations={"spouse_local_id": "K-2", "father_ancestry_id": kin_anc})
    b.file("add_person", "002-mother", ancestry_attached=False, citation=own,
           person=local("K-2", "Mother", "Batch", "F", born=1902, died=1980), relations={"spouse_local_id": "K-1"})
    b.file("add_family", "004-family", ancestry_attached=False, citation=own,
           family={"father_local_id": "K-1", "mother_local_id": "K-2", "children_local_ids": ["K-3"],
                   "marriage": {"date": "1928-06-02", "place": "Testov"}})
    out = b.run()
    eq(out.count("APPLIED"), 4, out); lacks(out, "WARNING")
    fa, mo, kid = (w.by_local(k) for k in ("K-1", "K-2", "K-3"))
    fams = w.families_of(fa["handle"])
    eq(len(fams), 1, "one family for the couple"); eq(fams[0]["mother_handle"], mo["handle"])
    eq([c["ref"] for c in fams[0]["child_ref_list"]], [kid["handle"]]); eq(len(fams[0]["event_ref_list"]), 1, "the marriage")
    eq(w.get("families", fa["parent_family_list"][0])["father_handle"], kin, "a parent in the Ancestry tree, a child who is not")
    # a private relative waits for Chris; so does everything that needs them
    b.file("add_person", "010-living", ancestry_attached=False, citation=own,
           person=local("K-10", "Living", "Batch", born=1960, private=True), relations={"father_local_id": "K-1", "mother_local_id": "K-2"})
    b.file("add_person", "011-grandchild", ancestry_attached=False, citation=own,
           person=local("K-11", "Grand", "Batch", "F", born=1985), relations={"father_local_id": "K-10"})
    b.file("add_event", "012-event", ancestry_attached=False, subject={"local_id": "K-10"}, citation=own,
           event={"type": "Residence", "date": "2011", "place": "Testov"})
    out = b.run()
    for name in ("010-living", "011-grandchild", "012-event"):
        eq(b.where(name), "held", out)
    has(out, "HOLD 010-living.json: adds a private person"); has(out, "HOLD 012-event.json: waits for Living Batch, born 1960")
    listing = b.run("--held")
    has(listing, "not in the Ancestry tree; known here as K-10"); has(listing, "not on Ancestry: it stands on this source alone")
    has(listing, "Living Batch, born 1960 (also new, in this batch)")
    out = b.approve_all()
    eq(out.count("APPLIED"), 3, out)
    eq(w.get("families", w.by_local("K-11")["parent_family_list"][0])["father_handle"], w.by_local("K-10")["handle"])


def test_skipping_ancestry_has_its_rules(w, b):
    """What a file may not do when it says the Ancestry tree does not show it."""
    fa, fa_anc = w.person("Rule", "Father", "M", born=1850, died=1920)
    fgid = w.gid("people", fa)
    own = cit(**PAPER)
    people = lambda: len(w.send("GET", "people/", params={"page": 1, "pagesize": 5000}))
    count = people()
    kid = lambda lid="R-1", **kw: local(lid, "Rule", "Child", born=1880, died=1950, **kw)
    rel = {"father_gramps_id": fgid}
    cases = {
        b.file("add_person", citation=own, person=kid(), relations=rel): "ancestry_attached must be false",
        b.file("add_person", ancestry_attached=False, citation=None, confidence=2, person=kid(), relations=rel): "there is no citation",
        b.file("add_person", ancestry_attached=False, citation=cit(tier="tree", confidence=1, source_title=ap.TREE_SOURCE),
               person=kid(), relations=rel): "the citation is the Ancestry tree itself",
        b.file("add_person", ancestry_attached=False, citation=cit(ancestry_record_id="1234:5678"), person=kid(), relations=rel):
            "found on Ancestry (it has an ancestry_record_id)",
        b.file("add_person", ancestry_attached=False, citation=cit(url="https://www.ancestry.com/discoveryui-content/view/1:2"),
               person=kid(), relations=rel): "its url is on Ancestry",
        b.file("add_person", ancestry_attached=False, citation=cit(repository="Ancestry.com"), person=kid(), relations=rel):
            "its repository is Ancestry",
        b.file("add_person", ancestry_attached=False, citation=own, person=kid("r-1"), relations=rel): "r-1 is not a local ID",
        b.file("add_person", ancestry_attached=False, citation=own, person=kid("R0001"), relations=rel): "R0001 is not a local ID",
        b.file("add_person", ancestry_attached=False, citation=own, person=kid(ancestry_id=anc_id()), relations=rel): "not both",
        b.file("add_person", ancestry_attached=False, citation=own, person={"first_name": "No", "surname": "Key", "gender": "M"},
               relations=rel): "person.ancestry_id missing (or person.local_id",
        b.file("add_person", person=new_person("R-9", "Rule", "Child", death={"date": "1950"}), relations=rel):
            "R-9 is a local ID: it goes in local_id",
        b.file("add_person", person=new_person(fgid, "Rule", "Child", death={"date": "1950"}), relations=rel): "is a Gramps ID",
        b.file("add_person", ancestry_attached=False, citation=own, person=kid(),
               relations={"father_gramps_id": fgid, "father_ancestry_id": fa_anc}): "name the father once",
        b.file("add_person", ancestry_attached=False, citation=own, person=kid(), relations={"father_ancestry_id": fgid}):
            f"{fgid} is a Gramps ID: it goes in father_gramps_id",
        b.file("add_person", ancestry_attached=False, citation=own, person=kid(), relations={"father_local_id": fa_anc}):
            "is not a local ID",
        b.file("add_person", ancestry_attached=False, citation=own, person=kid(), relations={"mother_gramps_id": "F0001"}):
            "is not a person's Gramps ID",
        b.file("add_person", ancestry_attached=False, citation=own, person=kid(), relations={"father_local_id": "ZZ-9"}):
            "relations.father_local_id ZZ-9 not in Gramps",
        b.file("add_person", ancestry_attached=False, citation=own, person=kid(not_same_as="I0001"), relations=rel):
            "not_same_as must be a list",
        b.file("add_person", ancestry_attached=False, citation=own, person=kid(not_same_as=["I9999"]), relations=rel):
            "I9999 not found in Gramps",
        b.file("add_family", ancestry_attached=False, citation=own, family={"father_gramps_id": fgid, "children_gramps_ids": ["nobody"]}):
            "nobody is not a person's Gramps ID",
        b.file("add_family", ancestry_attached=False, citation=own, family={"father_gramps_id": fgid, "father_ancestry_id": fa_anc}):
            "name the father once",
        b.file("add_family", ancestry_attached=False, citation=own, family={"father_gramps_id": fgid, "children_local_ids": "R-1"}):
            "'family.children_local_ids' must be a list",
        b.file("set_private", ancestry_attached=False, records=[fgid], private=True): "ancestry_attached must be true for set_private",
        b.file("set_private", ancestry_attached=False, records=[fgid], private=True, citation=own): "ancestry_attached must be true for set_private",
        b.file("add_event", ancestry_attached=None, subject={"gramps_id": fgid}, event={"type": "Residence", "date": "1900"}):
            "ancestry_attached must be true",
        b.file("add_event", ancestry_attached="false", subject={"gramps_id": fgid}, event={"type": "Residence", "date": "1900"}):
            "ancestry_attached must be true",
        b.file("add_event", ancestry_attached=False, citation=None, confidence=2, subject={"gramps_id": fgid},
               event={"type": "Residence", "date": "1900"}): "there is no citation",
    }
    out = b.run()
    for name, why in cases.items():
        eq(b.where(name), "rejected", f"{name} ({why})\n{out}")
        has(b.reason(name), why)
    eq(people(), count, "nobody was added")
    # the rule about records found on Ancestry is a switch: off, such a record may be filed without Ancestry
    ap.ANCESTRY_FIRST = False
    try:
        late = b.file("add_person", ancestry_attached=False, citation=cit(ancestry_record_id="1234:5678"), person=kid(), relations=rel)
        b.run()
        eq(b.where(late), "applied")
    finally:
        ap.ANCESTRY_FIRST = True


def test_a_new_person_who_looks_like_one_in_the_tree(w, b):
    """Without the Ancestry tree to say who is who, a new person with the name of someone already there is not
    added until the file says they are someone else."""
    pa, pa_anc = w.person("Parent", "Dvořák", "M", born=1870, died=1940)
    rel = {"father_ancestry_id": pa_anc}
    own = cit(**PAPER)
    first = b.file("add_person", ancestry_attached=False, citation=own, relations=rel,
                   person=local("D-1", "Jan", "Dvořák", born=1900, died=1970, married_surname=None))
    wife = b.file("add_person", ancestry_attached=False, citation=own, relations={"spouse_local_id": "D-1"},
                  person=local("D-2", "Marie", "Nováková", "F", born=1902, died=1975, married_surname="Dvořáková"))
    full = b.file("add_person", ancestry_attached=False, citation=own, relations=rel,
                  person=local("D-3", "Rudolf Jan", "Dvořák", born=1904, died=1960))
    out = b.run()
    for name in (first, wife, full):
        eq(b.where(name), "applied", out)
    jan = w.by_local("D-1")
    same = {
        "plain": local("D-10", "Jan", "Dvořák"),
        "no accents, other case": local("D-11", "JAN", "dvorak"),
        "a year off": local("D-12", "Jan", "Dvořák", born=1901),
        "by her married name": local("D-13", "Marie", "Dvořáková", "F"),
        "by his first name alone": local("D-14", "Rudolf", "Dvořák", died=1961),
    }
    apart = {
        "born a generation later": local("D-20", "Jan", "Dvořák", born=1930, died=1990),
        "died long before": local("D-21", "Jan", "Dvořák", died=1890),
        "a woman": local("D-22", "Jan", "Dvořák", "F", died=1970),
        "another second name": local("D-23", "Rudolf Karel", "Dvořák", died=1962),
        "another surname": local("D-24", "Jan", "Dvořáček", died=1970),
    }
    names = {k: b.file("add_person", ancestry_attached=False, citation=own, relations=rel, person=pe) for k, pe in {**same, **apart}.items()}
    out = b.run()
    for k in same:
        eq(b.where(names[k]), "rejected", f"{k}\n{out}"); has(b.reason(names[k]), "looks like "); has(b.reason(names[k]), "already in the tree")
    has(b.reason(names["plain"]), f"{jan['gramps_id']} Jan Dvořák (1900–1970)")
    has(b.reason(names["plain"]), f'"not_same_as": ["{jan["gramps_id"]}"]')
    for k in apart:
        eq(b.where(names[k]), "applied", f"{k}\n{out}")
    # the file may say that they are two people; Chris sees that it says so
    twin = b.file("add_person", ancestry_attached=False, citation=own, relations=rel,
                  person=local("D-30", "Jan", "Dvořák", born=1899, not_same_as=[jan["gramps_id"], w.by_local("D-20")["gramps_id"],
                                                                                 w.by_local("D-21")["gramps_id"]]))
    out = b.run()
    eq(b.where(twin), "applied", out)
    living = b.file("add_person", ancestry_attached=False, citation=own, relations={"father_local_id": "D-1"},
                    person=local("D-31", "Marie", "Dvořáková", "F", born=1965, private=True, not_same_as=[w.by_local("D-2")["gramps_id"]]))
    out = b.run()
    eq(b.where(living), "held", out)
    has(b.run("--held"), f"said not to be {w.by_local('D-2')['gramps_id']} Marie Nováková (1902–1975)")
    # a father and son of one name, new in one batch: each is named in the other's file by the key it is filed under
    b.file("add_person", "200-senior", ancestry_attached=False, citation=own, relations=rel,
           person=local("D-40", "Karel", "Dvořák", died=1950, not_same_as=["D-41"]))
    b.file("add_person", "201-junior", ancestry_attached=False, citation=own, relations={"father_local_id": "D-40"},
           person=local("D-41", "Karel", "Dvořák", died=1990, not_same_as=["D-40"]))
    b.file("add_person", "202-third", ancestry_attached=False, citation=own, relations={"father_local_id": "D-40"},
           person=local("D-42", "Karel", "Dvořák", died=1991, not_same_as=["D-40", "D-99"]))
    out = b.run()
    eq(b.where("200-senior"), "applied", out); eq(b.where("201-junior"), "applied", out)
    eq(b.where("202-third"), "rejected"); has(b.reason("202-third"), "D-99 not found in Gramps")
    # with an Ancestry ID the old rule holds: namesakes in the Ancestry tree are told apart by their IDs ...
    namesake = b.file("add_person", person=new_person(anc_id(), "Parent", "Dvořák", death={"date": "1941"}), relations=rel)
    # ... but someone who is in the tree without one may be this very person, now added to Ancestry
    back = b.file("add_person", person=new_person(anc_id(), "Jan", "Dvořák", birth={"date": "1900"}, death={"date": "1970"}), relations=rel)
    out = b.run()
    eq(b.where(namesake), "applied", out); eq(b.where(back), "rejected", out)
    has(b.reason(back), "in the tree without an Ancestry ID"); has(b.reason(back), "set.ancestry_id")


def test_what_is_in_the_tree_may_skip_ancestry_too(w, b):
    """A fact about someone who is in the Ancestry tree may stand on a paper alone; a claim with no source about
    someone who is not there cannot stand on the Ancestry tree."""
    per, anc = w.person("Both", "Trees", "F", born=1880, died=1950)
    own = cit(**PAPER)
    ev = b.file("add_event", ancestry_attached=False, subject={"ancestry_id": anc}, citation=own,
                event={"type": "Residence", "date": "1930", "place": "Testov"})
    out = b.run()
    eq(b.where(ev), "applied", out); eq(len(w.events_of(per)), 3)
    kid = b.file("add_person", ancestry_attached=False, citation=own, person=local("T-1", "Only", "Here", born=1905, died=1980),
                 relations={"mother_ancestry_id": anc})
    b.run()
    eq(b.where(kid), "applied")
    here = w.by_local("T-1")
    ref = {"gramps_id": here["gramps_id"]}
    aunt, aunt_anc = w.person("Aunt", "Trees", "F", born=1878, died=1955)
    bare = b.file("update_person", citation=None, confidence=2, subject=ref, set={"nickname": "Onny"})
    sib = b.file("add_person", citation=None, confidence=2, person=new_person(anc_id(), "Sib", "Trees", death={"date": "1970"}),
                 relations={"spouse_gramps_id": here["gramps_id"]})
    cousin, cousin_anc = w.person("Cousin", "Trees", "F", born=1907, died=1990)
    was_in = w.family(None, aunt, [cousin])
    moved = b.file("move_child", citation=None, confidence=2, child=ref, to={"mother": {"ancestry_id": aunt_anc}},
                   **{"from": {"mother": {"ancestry_id": anc}}})
    link = b.file("update_family", citation=None, confidence=2, family={"mother": {"ancestry_id": aunt_anc}},
                  add_children=[dict(ref, rel="Foster")])
    into = b.file("move_child", citation=None, confidence=2, child={"ancestry_id": cousin_anc}, to={"father": ref},
                  **{"from": w.gid("families", was_in)})
    there = b.file("update_person", citation=None, confidence=2, subject={"ancestry_id": anc}, set={"nickname": "Bo"})
    note1 = b.file("add_note", ancestry_attached=False, subject=ref, note="a plain note about someone who is not on Ancestry")
    note2 = b.file("add_note", ancestry_attached=False, subject={"ancestry_id": anc}, note="a plain note about someone who is")
    cited = b.file("add_event", subject=ref, citation=own, event={"type": "Occupation", "date": "1935", "description": "smith"})
    out = b.run()
    for name in (bare, sib, moved, link, into):
        eq(b.where(name), "rejected", f"{name}\n{out}"); has(b.reason(name), "Only Here is not in the Ancestry tree"); has(b.reason(name), "give a citation")
    eq(b.where(there), "held", "as before: with no citation it stands on the Ancestry tree and waits for Chris")
    eq(b.where(note1), "applied", out); eq(b.where(note2), "rejected"); has(b.reason(note2), "only when its subject is not in the Ancestry tree")
    eq(b.where(cited), "applied", "what has its own source needs nothing from Ancestry, whatever the flag says")
    # the list for bringing Ancestry up to date
    report = b.run("--no-ancestry")
    has(report, "1 of 4 people are in the tree and not in the Ancestry tree")
    has(report, f"{here['gramps_id']} Only Here (1905–1980)  local ID T-1")
    has(report, "3 applied file(s) said that what they add is not on Ancestry")
    for name in (ev, kid, note1):
        has(report, name)
    lacks(report, cited)


def test_the_ancestry_id_of_someone_filed_without_one(w, b):
    """When a person who was filed without Ancestry is added to the Ancestry tree later, update_person records the
    ID: no rating, no citation, undoable; and they can then be named by it."""
    mo, mo_anc = w.person("Elder", "Sync", "F", born=1880, died=1950)
    other, other_anc = w.person("Taken", "Sync", "M", born=1882, died=1951)
    own = cit(**PAPER)
    b.file("add_person", ancestry_attached=False, citation=own, person=local("S-1", "Late", "Sync", born=1905, died=1980),
           relations={"mother_ancestry_id": mo_anc})
    b.file("add_person", ancestry_attached=False, citation=own, person=local("S-2", "Young", "Sync", born=ap.date.today().year - 9),
           relations={"father_local_id": "S-1"})
    b.run(); b.approve_all()
    late, young = w.by_local("S-1"), w.by_local("S-2")
    new_id = anc_id()
    bad = {
        b.file("update_person", ancestry_attached=False, subject={"local_id": "S-1"}, set={"ancestry_id": new_id}):
            "ancestry_attached must be true",
        b.file("update_person", subject={"local_id": "S-1"}, set={"ancestry_id": "S-1"}): "digits only",
        b.file("update_person", subject={"local_id": "S-1"}, set={"ancestry_id": int(new_id)}): "digits only",
        b.file("update_person", subject={"local_id": "S-1"}, set={"ancestry_id": other_anc}): "is already",
        b.file("update_person", subject={"ancestry_id": mo_anc}, set={"ancestry_id": new_id}): "already has Ancestry ID",
        b.file("update_person", citation=None, subject={"local_id": "S-1"}, set={"ancestry_id": new_id, "nickname": "Latey"}):
            "confidence missing",
    }
    out = b.run()
    for name, why in bad.items():
        eq(b.where(name), "rejected", f"{name} ({why})\n{out}"); has(b.reason(name), why)
    has(b.reason(next(iter(list(bad)[3:4]))), "Taken Sync")
    good = b.file("update_person", "100-sync", citation=None, subject={"local_id": "S-1"}, set={"ancestry_id": new_id})
    kid = b.file("update_person", "101-sync-living", citation=None, subject={"gramps_id": young["gramps_id"]}, set={"ancestry_id": anc_id()})
    out = b.run()
    eq(b.where(good), "applied", out); has(out, f"Ancestry ID {new_id}")
    eq(b.where(kid), "held", out); has(out, "HOLD 101-sync-living.json: about someone who may be under 18")
    has(b.run("--held"), "now in the Ancestry tree: Ancestry ID (none)  →  ")
    p = w.get("people", late["handle"])
    eq({a["type"]: a["value"] for a in p["attribute_list"]}, {"Local ID": "S-1", "Ancestry ID": new_id}, "both kept")
    eq(len(p["citation_list"]), len(late["citation_list"]), "no citation to the Ancestry tree was made for it")
    eq(w.by_anc(new_id)["handle"], late["handle"])
    out = b.run("--undo", "100-sync")
    eq({a["type"] for a in w.get("people", late["handle"])["attribute_list"]}, {"Local ID"}, out)
    has(b.run("--no-ancestry"), "Late Sync")
    b.file("update_person", "102-sync-again", citation=None, subject={"local_id": "S-1"}, set={"ancestry_id": new_id})
    b.run()
    by_anc = b.file("add_event", subject={"ancestry_id": new_id}, event={"type": "Residence", "date": "1960"})
    again = b.file("update_person", citation=None, subject={"ancestry_id": new_id}, set={"ancestry_id": new_id})
    out = b.run()
    eq(b.where(by_anc), "applied", out); eq(b.where(again), "applied"); has(out, "nothing (already so)")
    lacks(b.run("--no-ancestry"), "Late Sync")


def test_a_first_name_alone(w, b):
    """Someone whose surname no source gives is filed by first name, said in so many words; a surname is never guessed."""
    hu, hu_anc = w.person("Edgar", "Flint", "M", born=1890, died=1960)
    plain = b.file("add_person", person={"ancestry_id": anc_id(), "first_name": "Astrid", "gender": "F", "death": {"date": "1970"}},
                   relations={"spouse_ancestry_id": hu_anc})
    both = b.file("add_person", person=new_person(anc_id(), "Astrid", "Flint", "F", surname_unknown=True, death={"date": "1970"}),
                  relations={"spouse_ancestry_id": hu_anc})
    word = b.file("add_person", person={"ancestry_id": anc_id(), "first_name": "Astrid", "gender": "F", "surname_unknown": "yes"},
                  relations={"spouse_ancestry_id": hu_anc})
    aid = anc_id()
    good = b.file("add_person", person={"ancestry_id": aid, "first_name": "Astrid", "gender": "F", "surname_unknown": True,
                                        "death": {"date": "1970"}}, relations={"spouse_ancestry_id": hu_anc})
    here = b.file("add_person", ancestry_attached=False, citation=cit(**PAPER), relations={"father_ancestry_id": hu_anc},
                  person={"local_id": "FL-1", "first_name": "Tilda", "gender": "F", "surname_unknown": True,
                          "birth": {"date": str(ap.date.today().year - 9)}})
    out = b.run()
    eq(b.where(plain), "rejected", out); has(b.reason(plain), "person needs surname or married_surname"); has(b.reason(plain), "surname_unknown")
    eq(b.where(both), "rejected"); has(b.reason(both), "but a surname is given")
    eq(b.where(word), "rejected"); has(b.reason(word), "surname_unknown must be true or false")
    eq(b.where(good), "applied", out)
    p = w.by_anc(aid)
    eq(p["primary_name"]["first_name"], "Astrid"); eq(ap.name_text(p["primary_name"]), "Astrid")
    eq(w.families_of(hu)[0]["mother_handle"], p["handle"])
    eq(b.where(here), "held", out)
    has(b.run("--held"), f"ADD PERSON  Tilda (no surname known): female; born {ap.date.today().year - 9}")


def test_local_ids_in_a_dry_run(w, b):
    """A dry run goes through a batch of people who are not in the Ancestry tree and writes nothing."""
    kin, kin_anc = w.person("Dry", "Elder", "M", born=1870, died=1940)
    own = cit(**PAPER)
    b.file("add_person", "001", ancestry_attached=False, citation=own, person=local("DR-1", "Dry", "One", born=1900, died=1970),
           relations={"father_ancestry_id": kin_anc})
    b.file("add_person", "002", ancestry_attached=False, citation=own, person=local("DR-2", "Dry", "Two", "F", born=1925, died=1990),
           relations={"father_local_id": "DR-1"})
    b.file("add_event", "003", ancestry_attached=False, citation=own, subject={"local_id": "DR-2"},
           event={"type": "Residence", "date": "1950"})
    count = lambda: [len(w.send("GET", f"{ep}/", params={"page": 1, "pagesize": 5000})) for ep in ("people", "families", "events", "citations")]
    before, was = count(), snapshot(w, [kin])
    out = b.run("--dry-run")
    eq(out.count("WOULD APPLY"), 3, out); has(out, "planned")
    eq(count(), before, "nothing written"); eq(snapshot(w, [kin]), was)
    for name in ("001", "002", "003"):
        eq(b.where(name), "inbox")
    out = b.run()
    eq(out.count("APPLIED"), 3, out)


def test_merge_family(w, b):
    fa, fa_anc = w.person("Anton", "Merge", "M", born=1866)
    mo, mo_anc = w.person("Anna", "Merge", "F", born=1871)
    k1, _ = w.person("Lillian", "Merge", "F", born=1895)
    k2, _ = w.person("Emma", "Merge", "F", born=1894)
    k3, _ = w.person("Ella", "Merge", "F", born=1900)
    marriage = w.event("Marriage", (1890,))
    keep = w.family(fa, None, [k1, k2])
    drop = w.family(fa, None, [k3, k1], event_ref_list=[{"_class": "EventRef", "ref": marriage, "role": "Family", "private": False}])
    with_mother = w.family(fa, mo)
    kid, did, mid = (w.gid("families", h) for h in (keep, drop, with_mother))
    name = b.file("merge_family", keep={"gramps_id": kid}, drop={"gramps_id": did})
    out = b.run(); eq(b.where(name), "held", out)
    listing = b.run("--held")
    has(listing, f"MERGE FAMILIES  keep {kid}"); has(listing, f"fold in and delete {did}"); has(listing, "Ella Merge")
    has(b.run("--approve", "all"), "APPLIED")
    eq(w.get("families", drop), None, "the duplicate is gone")
    f = w.get("families", keep)
    eq(sorted(c["ref"] for c in f["child_ref_list"]), sorted([k1, k2, k3])); eq(len(f["event_ref_list"]), 1)
    eq(sorted(w.get("people", fa)["family_list"]), sorted([keep, with_mother]))
    for k in (k1, k2, k3):
        eq(w.get("people", k)["parent_family_list"], [keep])
    # now fold the father-only family into the couple's family: the mother is kept
    second = b.file("merge_family", keep=mid, drop=kid)
    b.run(); out = b.approve_all()
    eq(b.where(second), "applied", out)
    f = w.get("families", with_mother)
    eq((f["father_handle"], f["mother_handle"]), (fa, mo)); eq(len(f["child_ref_list"]), 3)
    eq(w.get("people", fa)["family_list"], [with_mother]); eq(w.get("people", mo)["family_list"], [with_mother])
    eq(w.get("people", k3)["parent_family_list"], [with_mother])


def test_merge_family_takes_the_parent_the_kept_one_lacks(w, b):
    fa, _ = w.person("Felix", "Takes", "M", born=1886)
    mo, _ = w.person("Anna", "Takes", "F", born=1889)
    k1, _ = w.person("Ernest", "Takes", "M", born=1910)
    k2, _ = w.person("Gerda", "Takes", "F", born=1922)
    keep, drop = w.family(fa, None, [k1]), w.family(fa, mo, [k2])
    name = b.file("merge_family", keep=w.gid("families", keep), drop=w.gid("families", drop))
    b.run(); out = b.approve_all()
    eq(b.where(name), "applied", out)
    f = w.get("families", keep)
    eq((f["father_handle"], f["mother_handle"]), (fa, mo)); eq(len(f["child_ref_list"]), 2)
    eq(w.get("people", mo)["family_list"], [keep]); eq(w.get("people", fa)["family_list"], [keep])


def test_merge_family_never_merges_people(w, b):
    a, _ = w.person("Aaa", "Different", "M", born=1850)
    c, _ = w.person("Bbb", "Different", "M", born=1851)
    mo, _ = w.person("Shared", "Mother", "F", born=1855)
    lone_m, _ = w.person("Other", "Mother", "F", born=1856)
    one, two = w.family(a, mo), w.family(c, mo)
    three, four = w.family(a, None), w.family(None, lone_m)
    names = {
        b.file("merge_family", keep=w.gid("families", one), drop=w.gid("families", two)): "different fathers",
        b.file("merge_family", keep=w.gid("families", three), drop=w.gid("families", four)): "share no parent",
        b.file("merge_family", keep=w.gid("families", one), drop=w.gid("families", one)): "same family",
        b.file("merge_family", keep=w.gid("families", one), drop="F99999"): "not found",
    }
    out = b.run()
    for n, why in names.items():
        eq(b.where(n), "rejected", out); has(b.reason(n), why)
    assert w.get("people", a) and w.get("people", c), "both men are still there"
    assert w.get("families", one) and w.get("families", two)


def test_merge_family_checks_again_just_before_merging(w, b):
    """If the tree changes between validation and the merge, the merge is not sent."""
    a, _ = w.person("Aaa", "Race", "M", born=1850)
    c, _ = w.person("Ccc", "Race", "M", born=1851)
    keep, drop = w.family(a, None), w.family(a, None)
    name = b.file("merge_family", keep=w.gid("families", keep), drop=w.gid("families", drop))
    b.run(); b.run("--held")
    real_get = ap.Api.get
    def get(self, path, **params):
        obj = real_get(self, path, **params)
        if path == f"families/{drop}":
            obj = dict(obj, father_handle=c)            # as if someone had changed the father meanwhile
        return obj
    ap.Api.get = get
    try:
        out = b.run("--approve", "all")
    finally:
        ap.Api.get = real_get
    has(out, "FAILED"); has(out, "different fathers"); eq(b.where(name), "rejected"); has(b.reason(name), "different fathers")
    assert w.get("people", c) and w.get("families", drop), "nothing was merged"


def test_merge_event(w, b):
    place = w.place("Oconomowoc, Wisconsin")
    empty, dated = w.event("Death"), w.event("Death", (2018, 9, 20), place=place)
    b1, b2 = w.event("Birth", (1691, 7, 1), place=place), w.event("Birth", (1691, 7, 1))
    per, anc = w.person("Norman", "Wood", "M", born=None, events=[empty, dated, b2, b1])
    gid = w.gid("people", per)
    one = b.file("merge_event", subject={"gramps_id": gid}, keep=w.gid("events", dated), drop=w.gid("events", empty))
    two = b.file("merge_event", subject={"gramps_id": gid}, keep=w.gid("events", b1), drop=w.gid("events", b2))
    wrong_way = b.file("merge_event", subject={"gramps_id": gid}, keep=w.gid("events", empty), drop=w.gid("events", dated))
    mixed = b.file("merge_event", subject={"gramps_id": gid}, keep=w.gid("events", dated), drop=w.gid("events", b1))
    out = b.run()
    eq(b.where(wrong_way), "rejected", out); has(b.reason(wrong_way), "swap keep and drop")
    eq(b.where(mixed), "rejected"); has(b.reason(mixed), "different types")
    listing = b.run("--held")
    has(listing, "MERGE EVENTS  of"); has(listing, "20 Sep 2018, Oconomowoc, Wisconsin"); has(listing, "no date")
    has(b.run("--approve", "all"), "APPLIED")
    eq(b.where(one), "applied"); eq(b.where(two), "applied")
    p = w.get("people", per)
    eq(sorted(r["ref"] for r in p["event_ref_list"]), sorted([dated, b1]))
    eq(p["event_ref_list"][p["death_ref_index"]]["ref"], dated); eq(p["event_ref_list"][p["birth_ref_index"]]["ref"], b1)
    eq(w.get("events", empty), None); eq(w.get("events", b2), None)


def test_merge_event_with_different_details_keeps_a_note(w, b):
    p1, p2 = w.place("Middleborough, Plymouth, Massachusetts"), w.place("Middleborough, Plymouth, Massachusetts, USA")
    est, exact = w.event("Birth", (1867,), place=p1, description="age 83 in 1950"), w.event("Birth", (1866, 5, 30), place=p2, description="obituary")
    per, anc = w.person("Anton", "Estimate", "M", born=None, events=[est, exact])
    plain = b.file("merge_event", subject={"ancestry_id": anc}, keep=w.gid("events", exact), drop=w.gid("events", est))
    out = b.run(); eq(b.where(plain), "rejected", out); has(b.reason(plain), "allow_different")
    name = b.file("merge_event", subject={"ancestry_id": anc}, keep=w.gid("events", exact), drop=w.gid("events", est), allow_different=True)
    b.run(); out = b.approve_all()
    eq(b.where(name), "applied", out)
    ev = w.get("events", exact)
    eq(len(ev["note_list"]), 1)
    text = w.get("notes", ev["note_list"][0])["text"]["string"]
    has(text, "date 1867"); has(text, "Middleborough, Plymouth, Massachusetts"); has(text, "age 83 in 1950")
    eq(ev["date"]["dateval"][:3], [30, 5, 1866]); eq(ev["place"], p2)
    eq([r["ref"] for r in w.get("people", per)["event_ref_list"]], [exact])


def test_merge_event_on_a_family_and_a_shared_event(w, b):
    hu, _ = w.person("Hus", "Shared", "M", born=1850)
    wi, _ = w.person("Wi", "Shared", "F", born=1852)
    m1, m2 = w.event("Marriage", (1875, 6, 26)), w.event("Marriage", (1875,))
    fam = w.family(hu, wi, event_ref_list=[{"_class": "EventRef", "ref": h, "role": "Family", "private": False} for h in (m1, m2)])
    c1, c2 = w.event("Census", (1880,)), w.event("Census", (1880,))
    for person in (hu, wi):
        p = w.get("people", person)
        p["event_ref_list"] += [{"_class": "EventRef", "ref": h, "role": "Primary", "private": False} for h in ((c1, c2) if person == hu else (c2,))]
        w.send("PUT", f"people/{person}", json=p)
    one = b.file("merge_event", family={"gramps_id": w.gid("families", fam)}, keep=w.gid("events", m1), drop=w.gid("events", m2))
    two = b.file("merge_event", subject={"gramps_id": w.gid("people", hu)}, keep=w.gid("events", c1), drop=w.gid("events", c2))
    b.run(); out = b.approve_all()
    eq(b.where(one), "applied", out); eq(b.where(two), "applied", out)
    eq([r["ref"] for r in w.get("families", fam)["event_ref_list"]], [m1])
    eq([r["ref"] for r in w.get("people", wi)["event_ref_list"]][-1], c1, "the wife's reference moved to the kept event")
    eq(sum(1 for r in w.get("people", hu)["event_ref_list"] if r["ref"] == c1), 1)


def test_merge_event_by_type(w, b):
    """Without event IDs (a living person's events are not in the published bundle): 'type' means the two of that type."""
    place = w.place("Oconomowoc, Waukesha, Wisconsin")
    empty, dated = w.event("Death"), w.event("Death", (2018, 9, 20), place=place)
    b_bare, b_full = w.event("Birth", (1930, 10, 10)), w.event("Birth", (1930, 10, 10), place=place)
    per, anc = w.person("Norman", "Bytype", "M", born=None, events=[empty, dated, b_bare, b_full])
    one = b.file("merge_event", subject={"ancestry_id": anc}, type="Death")
    two = b.file("merge_event", subject={"ancestry_id": anc}, type="Birth")
    out = b.run(); eq(b.where(one), "held", out); eq(b.where(two), "held", out)
    listing = b.run("--held")
    has(listing, f"keep Death {w.gid('events', dated)} (20 Sep 2018, Oconomowoc, Waukesha, Wisconsin)")
    has(listing, f"fold in and delete Death {w.gid('events', empty)} (no date)")
    has(listing, f"keep Birth {w.gid('events', b_full)}")
    has(b.run("--approve", "all"), "APPLIED")
    p = w.get("people", per)
    eq(sorted(r["ref"] for r in p["event_ref_list"]), sorted([dated, b_full]), "the fuller of each pair is the one kept")
    eq(p["event_ref_list"][p["death_ref_index"]]["ref"], dated)
    # what 'type' alone may not decide
    c1, c2 = w.event("Birth", (1850, 3, 12)), w.event("Birth", (1850, 5, 19))
    r1, r2, r3 = (w.event("Residence", (y,)) for y in (1880, 1880, 1880))
    p1, p2 = w.place("Middleborough, Plymouth, Massachusetts"), w.place("Middleborough, Plymouth, Massachusetts, USA")
    j1, j2 = w.event("Baptism", (1691, 7, 1), place=p1), w.event("Baptism", (1691, 7, 1), place=p2)
    other, o_anc = w.person("Jabez", "Bytype", "M", born=None, events=[c1, c2, r1, r2, r3, j1, j2])
    cases = {
        b.file("merge_event", subject={"ancestry_id": o_anc}, type="Birth"): "different dates",
        b.file("merge_event", subject={"ancestry_id": o_anc}, type="Residence"): "not two",
        b.file("merge_event", subject={"ancestry_id": o_anc}, type="Burial"): "not two",
        b.file("merge_event", subject={"ancestry_id": o_anc}, type="Baptism"): "different place records",
        b.file("merge_event", subject={"ancestry_id": o_anc}): "give keep and drop",
        b.file("merge_event", subject={"ancestry_id": o_anc}, keep=w.gid("events", c1)): "give keep and drop",
    }
    out = b.run()
    for name, why in cases.items():
        eq(b.where(name), "rejected", f"{name}\n{out}"); has(b.reason(name), why)
    ok = b.file("merge_event", subject={"ancestry_id": o_anc}, type="Baptism", allow_different=True)
    b.run(); out = b.approve_all()
    eq(b.where(ok), "applied", out)
    left = w.events_of(other, "Baptism")
    eq([e["handle"] for e in left], [j1], "on a tie the one listed first is kept"); eq(len(left[0]["note_list"]), 1)


def test_update_event(w, b):
    """Anton Wacek's birth: 'about 1867' from a census, to be replaced by the date on a record."""
    bohemia = w.place("Bohemia")
    birth = w.event("Birth", (1867,), place=bohemia, modifier=3)
    res1, res2 = w.event("Residence", (1900,)), w.event("Residence", (1910,))
    per, anc = w.person("Anton", "Corrected", "M", born=None, events=[birth, res1, res2])
    other, other_anc = w.person("Some", "Oneelse", "M", born=1850)
    wife, _ = w.person("Anna", "Corrected", "F", born=1871)
    wedding = w.event("Marriage", (1890,))
    fam = w.family(per, wife, event_ref_list=[{"_class": "EventRef", "ref": wedding, "role": "Family", "private": False}])
    gid = {"gramps_id": w.gid("people", per)}
    was = snapshot(w, [per], [fam], [birth, res1, res2, wedding])
    bad = {
        b.file("update_event", subject=gid, event={"type": "Birth"}, set={"date": "1866-05-30"}, citation=None, confidence=2): "citation missing",
        b.file("update_event", subject=gid, event={"type": "Residence"}, set={"description": "x"}): "has 2 Residence events",
        b.file("update_event", subject=gid, event={"type": "Burial"}, set={"description": "x"}): "has no Burial event",
        b.file("update_event", subject=gid, event="E99999", set={"description": "x"}): "not found",
        b.file("update_event", subject=gid, event=w.gid("events", w.events_of(other, "Birth")[0]["handle"]), set={"description": "x"}): "is not an event of",
        b.file("update_event", subject=gid, event={"type": "Birth"}, set={}): "set must name",
        b.file("update_event", subject=gid, event={"type": "Birth"}, set={"type": "Baptism"}): "may contain only",
        b.file("update_event", subject=gid, event={"type": "Birth"}, set={"date": ""}, citation=cit()): "may not be empty",
        b.file("update_event", subject=gid, event={"type": "Birth"}, set={"date_quality": "about"}): "needs set.date",
        b.file("update_event", subject=gid, set={"description": "x"}): "give its Gramps ID",
    }
    main = b.file("update_event", name="100-birth", subject=gid, event={"type": "Birth"},
                  set={"date": "1866-05-30", "place": "Kutná Hora, Bohemia"}, citation=cit(page="death record", confidence=1))
    second = b.file("update_event", name="101-residence", subject=gid, event={"type": "Residence", "date": "1910"},
                    set={"description": "on the farm", "private": True})
    third = b.file("update_event", name="102-wedding", family={"gramps_id": w.gid("families", fam)}, event={"type": "Marriage"},
                   set={"date": "1890-02-11", "date_quality": "about"}, citation=cit(page="register", confidence=1))
    out = b.run()
    for name, why in bad.items():
        eq(b.where(name), "rejected", f"{name}\n{out}"); has(b.reason(name), why)
    for name in (main, second, third):
        eq(b.where(name), "held", out)
    eq(snapshot(w, [per], [fam], [birth, res1, res2, wedding]), was, "nothing is changed before Chris approves")
    listing = b.run("--held")
    has(listing, f"CHANGE EVENT  Birth {w.gid('events', birth)} (about 1867, Bohemia)  of {w.gid('people', per)} Anton Corrected")
    has(listing, "date: about 1867  →  30 May 1866"); has(listing, "place: Bohemia  →  Kutná Hora, Bohemia")
    has(listing, "description: none  →  on the farm"); has(listing, "private: no  →  yes"); has(listing, "date: 1890  →  about 11 Feb 1890")
    has(b.run("--approve", "all"), "APPLIED")
    ev = w.get("events", birth)
    eq(ev["date"]["dateval"][:3], [30, 5, 1866]); eq(ev["date"]["modifier"], 0, "no longer 'about'")
    eq(w.get("places", ev["place"])["name"]["value"], "Kutná Hora, Bohemia"); eq(len(ev["citation_list"]), 1)
    eq(len(ev["note_list"]), 1)
    text = w.get("notes", ev["note_list"][0])["text"]["string"]
    has(text, "Before, it said: date about 1867; place Bohemia"); has(text, "100-birth.json")
    p = w.get("people", per)
    eq(p["event_ref_list"][p["birth_ref_index"]]["ref"], birth, "still the same event, and still the main birth")
    ev2 = w.get("events", res2)
    eq((ev2["description"], ev2["private"], ev2["note_list"]), ("on the farm", True, []), "nothing to remember, so no note")
    eq(w.get("events", res1)["description"], "", "the other residence was not touched")
    wed = w.get("events", wedding)
    eq((wed["date"]["dateval"][:3], wed["date"]["modifier"]), ([11, 2, 1890], 3))
    assert all((ap.UNDO / f"{n}.undo.json").exists() for n in (main, second, third))
    # the same again changes nothing and adds no second citation
    again = b.file("update_event", subject=gid, event={"type": "Birth"}, set={"date": "1866-05-30", "place": "Kutná Hora, Bohemia"},
                   citation=cit(page="death record"))
    out = b.run()                                               # rated 2: goes in at once
    has(out, "nothing (already so)"); eq(len(w.get("events", birth)["citation_list"]), 1)
    # and each can be put back
    for name in (again, third, second, main):
        has(b.run("--undo", name), ": undone")
    strip_tags = lambda s: re.sub(r'"tag_list": \[[^\]]*\]', '"tag_list": []', s)
    eq(strip_tags(snapshot(w, [per], [fam], [birth, res1, res2, wedding])), strip_tags(was), "everything is as it was")


def test_set_private(w, b):
    fa, fa_anc = w.person("Adam", "Household", "M", born=1850)
    mo, mo_anc = w.person("Beth", "Household", "F", born=1852)
    kid, kid_anc = w.person("Cora", "Household", "F", born=1880)
    fam = w.family(fa, mo, [kid])
    res = w.event("Residence", (1900,))
    p = w.get("people", fa); p["event_ref_list"].append({"_class": "EventRef", "ref": res, "role": "Primary", "private": False})
    w.send("PUT", f"people/{fa}", json=p)
    n1 = w.note("A research note that names somebody who is still alive and should not be on the public site.", on=fa)
    ids = [w.gid("people", fa), w.gid("families", fam), w.gid("events", res), w.gid("notes", n1)]
    bad = {
        b.file("set_private", records=[], private=True): "records must be a list",
        b.file("set_private", records=ids[0], private=True): "records must be a list",
        b.file("set_private", records=ids): "private must be true or false",
        b.file("set_private", records=ids, private="yes"): "private must be true or false",
        b.file("set_private", records=["I99999"], private=True): "I99999 not found",
        b.file("set_private", records=["N99999"], private=True): "N99999 not found",
        b.file("set_private", records=["S0001"], private=True): "name a person",
        b.file("set_private", records=[{"ancestry_id": "555"}], private=True): "person not found",
    }
    name = b.file("set_private", name="100-household", records=ids + [{"ancestry_id": kid_anc}, ids[0]], private=True)
    out = b.run()
    for n, why in bad.items():
        eq(b.where(n), "rejected", f"{n}\n{out}"); has(b.reason(n), why)
    eq(b.where(name), "held", out)
    listing = b.run("--held")
    has(listing, "MARK PRIVATE"); has(listing, f"person  {ids[0]} Adam Household (1850–)")
    has(listing, f"family  {ids[1]} ("); has(listing, "children: "); has(listing, "Cora Household")
    has(listing, f"event   Residence {ids[2]} (1900) of {ids[0]} Adam Household")
    has(listing, f"note    {ids[3]} on {ids[0]} Adam Household: “A research note that names somebody")
    has(b.run("--approve", "all"), "APPLIED")
    for ep, h in (("people", fa), ("families", fam), ("events", res), ("notes", n1), ("people", kid)):
        eq(w.get(ep, h)["private"], True, f"{ep} {h}")
    eq(w.get("people", mo)["private"], False, "only what was named")
    eq(w.get("people", fa)["tag_list"], [], "marking private is not research: no agent tags")
    if LIVE and os.environ.get("APPLIER_TEST_GUEST"):
        gu, gp = os.environ["APPLIER_TEST_GUEST"].split(":", 1)
        token = requests.post(f"{BASE}/token/", json={"username": gu, "password": gp}).json()["access_token"]
        guest = lambda path: requests.request("GET", f"{BASE}/{path}", headers={"Authorization": f"Bearer {token}"}).json()
        eq(guest(f"people/{fa}"), {}, "a guest (the public export) gets nothing for him now")
        eq(guest(f"notes/{n1}"), {}); eq(guest(f"families/{fam}"), {})
    # making public again, and filing the first one again
    back = b.file("set_private", name="200-public", records=[ids[0], ids[3]], private=False)
    b.run()
    listing = b.run("--held")
    has(listing, "MAKE PUBLIC"); has(listing, f"person  {ids[0]} Adam Household")
    has(b.run("--approve", "all"), "APPLIED")
    eq((w.get("people", fa)["private"], w.get("notes", n1)["private"], w.get("events", res)["private"]), (False, False, True))
    again = b.file("set_private", name="300-again", records=[ids[1], ids[2]], private=True)
    b.run(); listing = b.run("--held")
    eq(listing.count("(already so)"), 2, listing)
    has(b.run("--approve", "all"), "nothing (already so)")
    has(b.run("--undo", "200-public"), ": undone")
    eq((w.get("people", fa)["private"], w.get("notes", n1)["private"]), (True, True))


def test_add_family_with_the_marriage(w, b):
    """A couple and their marriage in one file."""
    hu, hu_anc = w.person("Georg", "Marriage", "M", born=1850)
    wi, wi_anc = w.person("Lotte", "Marriage", "F", born=1852)
    one = b.file("add_family", family={"father_ancestry_id": hu_anc, "mother_ancestry_id": wi_anc,
                                       "marriage": {"date": "1875-12-27", "place": "Manitowoc, Wisconsin"}}, citation=cit())
    bad = {
        b.file("add_family", family={"father_ancestry_id": hu_anc, "marriage": {"date": "1875-12-27"}}, citation=cit()): "needs both partners",
        b.file("add_family", family={"father_ancestry_id": hu_anc, "mother_ancestry_id": wi_anc, "marriage": {"date": "1875-12-27"}},
               citation=None, confidence=2): "citation missing",
        b.file("add_family", family={"father_ancestry_id": hu_anc, "mother_ancestry_id": wi_anc, "marriage": {}}, citation=cit()): "needs a date or a place",
        b.file("add_family", family={"father_ancestry_id": hu_anc, "mother_ancestry_id": wi_anc, "marriage": "1875"}, citation=cit()): "must be an object",
    }
    out = b.run()
    eq(b.where(one), "applied", out)
    for n, why in bad.items():
        eq(b.where(n), "rejected", f"{n}\n{out}"); has(b.reason(n), why)
    fams = w.families_of(hu)
    eq(len(fams), 1); eq(fams[0]["mother_handle"], wi)
    refs = fams[0]["event_ref_list"]
    eq(len(refs), 1); eq(refs[0]["role"], "Family")
    ev = w.get("events", refs[0]["ref"])
    eq((ev["type"], ev["date"]["dateval"][:3], len(ev["citation_list"])), ("Marriage", [27, 12, 1875], 1))
    eq(w.get("places", ev["place"])["name"]["value"], "Manitowoc, Wisconsin")
    # filed again from a second source: the same marriage, one more citation; the family is not doubled
    two = b.file("add_family", family={"father_ancestry_id": hu_anc, "mother_ancestry_id": wi_anc, "marriage": {"date": "1875"}},
                 citation=cit(page="entry 2"))
    b.run(); eq(b.where(two), "applied")
    fams = w.families_of(hu)
    eq(len(fams), 1); eq(len(fams[0]["event_ref_list"]), 1)
    eq(len(w.get("events", refs[0]["ref"])["citation_list"]), 2)
    # a marriage long ago shows that two people without dates are not living; a recent one waits for Chris
    a, a_anc = w.person("Undated", "Groom", "M", born=None)
    c, c_anc = w.person("Undated", "Bride", "F", born=None)
    old = b.file("add_family", family={"father_ancestry_id": a_anc, "mother_ancestry_id": c_anc, "marriage": {"date": "1875"}}, citation=cit())
    d, d_anc = w.person("Undated", "Husband", "M", born=None)
    e, e_anc = w.person("Undated", "Wife", "F", born=None)
    recent = b.file("add_family", family={"father_ancestry_id": d_anc, "mother_ancestry_id": e_anc, "private": True,
                                          "marriage": {"date": "1947-12-27", "place": "Manitowoc"}}, citation=cit())
    out = b.run()
    eq(b.where(old), "applied", out); eq(b.where(recent), "held", out)
    later = b.file("add_note", subject={"ancestry_id": a_anc}, note="a later note about the groom of 1875")
    b.run(); eq(b.where(later), "applied", "once the marriage is in the tree it dates them for later files too")
    listing = b.run("--held")
    has(listing, "married 27 Dec 1947 in Manitowoc"); has(listing, "[private]")
    has(b.run("--approve", "all"), "APPLIED")
    fam = w.families_of(d)[0]
    eq(fam["private"], True); eq(w.get("events", fam["event_ref_list"][0]["ref"])["private"], True, "the marriage of a private family is private")


def test_names_from_elsewhere_get_a_pointer(w, b):
    """An agent that guesses an action's name is told what it is called here."""
    fa, fa_anc = w.person("Guess", "Work", "M", born=1850)
    cases = {
        b.file("link_child", subject={"ancestry_id": fa_anc}): "use update_family with add_children",
        b.file("rename_person", subject={"ancestry_id": fa_anc}): "use update_person",
        b.file("merge_families", keep="F0001", drop="F0002"): "use merge_family",
        b.file("delete_event", subject={"ancestry_id": fa_anc}): "use merge_event",
        b.file("set_family_parents", family="F0001"): "use update_family",
    }
    out = b.run()
    for name, why in cases.items():
        eq(b.where(name), "rejected", out); has(b.reason(name), why); has(b.reason(name), "PROPOSALS.md")


# ---------------------------------------------------------------- undo, failures, housekeeping
def snapshot(w, people=(), families=(), events=()):
    def clean(o):
        return None if o is None else {k: v for k, v in o.items() if k != "change"}
    return json.dumps([[clean(w.get(ep, h)) for h in hs] for ep, hs in (("people", people), ("families", families), ("events", events))], sort_keys=True)


def test_undo_puts_everything_back(w, b):
    fa, _ = w.person("Anton", "Undo", "M", born=1866)
    mo, _ = w.person("Anna", "Undo", "F", born=1871)
    k1, _ = w.person("Lillian", "Undo", "F", born=1895)
    k2, _ = w.person("Ella", "Undo", "F", born=1900)
    keep, drop = w.family(fa, None, [k1]), w.family(fa, mo, [k2])
    e1, e2 = w.event("Death", (1953, 1, 15)), w.event("Death")
    per, anc = w.person("Events", "Undo", "M", born=1866, events=[e2, e1])
    was = snapshot(w, [fa, mo, k1, k2, per], [keep, drop], [e1, e2])
    m1 = b.file("merge_family", keep=w.gid("families", keep), drop=w.gid("families", drop))
    m2 = b.file("merge_event", subject={"ancestry_id": anc}, keep=w.gid("events", e1), drop=w.gid("events", e2))
    m3 = b.file("update_person", subject={"ancestry_id": anc}, set={"surname": "Changed", "private": True})
    b.run(); out = b.approve_all()
    eq(out.count("APPLIED"), 3, out)
    assert snapshot(w, [fa, mo, k1, k2, per], [keep, drop], [e1, e2]) != was
    for name in (m3, m2, m1):
        has(b.run("--undo", name), ": undone")
        eq(b.where(name), "rejected")
    now = snapshot(w, [fa, mo, k1, k2, per], [keep, drop], [e1, e2])
    strip_tags = lambda s: re.sub(r'"tag_list": \[[^\]]*\]', '"tag_list": []', s)
    eq(strip_tags(now), strip_tags(was), "everything is as it was")


def test_undo_leaves_what_later_proposals_share(w, b):
    """The first proposal to cite a source creates it; later ones use it. Undoing the first must not take it away."""
    per, anc = w.person("First", "Citer", "M", born=1834)
    other, other_anc = w.person("Later", "Citer", "M", born=1840)
    once = anc_id()[-6:]                    # new names each time: on a real scratch tree the last run's are still there
    shared = dict(source_title=f"A book both proposals cite {once}", repository=f"A shared archive {once}")
    town = f"A town both use {once}"
    first = b.file("update_event", name="001-first", subject={"ancestry_id": anc}, event={"type": "Birth"},
                   set={"date": "1834-02-03", "place": town}, citation=cit(page="p. 1", **shared))
    b.run(); out = b.approve_all(); eq(b.where(first), "applied", out)
    second = b.file("add_event", name="002-second", subject={"ancestry_id": other_anc},
                    event={"type": "Death", "date": "1900", "place": town}, citation=cit(page="p. 2", **shared))
    has(b.run(), "APPLIED")
    death = w.events_of(other, "Death")[0]
    c = w.get("citations", death["citation_list"][0])
    out = b.run("--undo", "001-first")
    has(out, ": undone"); has(out, "left in place")
    birth = w.events_of(per, "Birth")[0]
    eq((birth["date"]["dateval"][:3], birth["place"], birth["citation_list"], birth["note_list"]), ([0, 0, 1834], "", [], []), "the event is as it was")
    src = w.get("sources", c["source_handle"])
    assert src and src["title"] == shared["source_title"], "the second proposal still has its source"
    assert w.get("repositories", src["reporef_list"][0]["ref"]), "and the source its repository"
    assert w.get("places", death["place"]), "and its event the place"
    eq(w.get("citations", death["citation_list"][0])["page"], "p. 2")


def test_undo_refuses_if_the_tree_has_moved_on(w, b):
    per, anc = w.person("Moved", "On", "M", born=1866)
    name = b.file("update_person", subject={"ancestry_id": anc}, set={"surname": "First"})
    b.run(); b.approve_all()
    p = w.get("people", per); p["primary_name"]["first_name"] = "Later"; w.send("PUT", f"people/{per}", json=p)
    out = b.run("--undo", name)
    has(out, "NOT undone"); has(out, "has been changed since")
    eq(ap.name_text(w.get("people", per)["primary_name"]), "Later First")


def test_a_failure_in_the_middle_is_rolled_back(w, b):
    fa, fa_anc = w.person("Roll", "Back", "M", born=1850)
    was = snapshot(w, [fa])
    kid = anc_id()
    name = b.file("add_person", person=new_person(kid, "Half", "Done", birth={"date": "1880", "place": "Nowhere"}, death={"date": "1940"}),
                  relations={"father_ancestry_id": fa_anc}, citation=cit())
    later = b.file("add_event", subject={"ancestry_id": fa_anc}, event={"type": "Death", "date": "1910"}, citation=cit())
    FAULTS.append(("POST", "families/", 500, "boom", 0))
    out = b.run()
    has(out, "STOP at"); has(out, "rolling back"); lacks(out, "APPLIED")
    eq(b.where(name), "inbox", "it stays in the inbox for the next run"); eq(b.where(later), "inbox", "and the queue stops behind it")
    eq(w.by_anc(kid), None, "the half-made person is gone")
    eq(snapshot(w, [fa]), was)
    out = b.run()                                            # the next run, with nothing in the way, does it all
    eq(out.count("APPLIED"), 2, out)
    assert w.by_anc(kid)


def test_a_failed_change_is_rolled_back(w, b):
    fa, _ = w.person("Anton", "Fail", "M", born=1866)
    mo, mo_anc = w.person("Anna", "Fail", "F", born=1871)
    k1, k1_anc = w.person("Kid", "Fail", "F", born=1895)
    fam = w.family(fa, None)
    was = snapshot(w, [fa, mo, k1], [fam])
    name = b.file("update_family", family=w.gid("families", fam), set={"mother": {"ancestry_id": mo_anc}}, add_children=[{"ancestry_id": k1_anc}],
                  citation=cit(confidence=1))
    b.run(); b.run("--held")
    FAULTS.append(("GET", f"people/{k1}", 500, "boom", 0))  # fails after the family was changed, while the applier checks the result
    out = b.run("--approve", "all")
    has(out, "STOP at"); has(out, "rolling back"); eq(b.where(name), "held")
    strip_tags = lambda s: re.sub(r'"tag_list": \[[^\]]*\]', '"tag_list": []', s)
    eq(strip_tags(snapshot(w, [fa, mo, k1], [fam])), strip_tags(was), "the family is as it was")
    out = b.run()
    has(out, "APPLIED"); eq(w.get("families", fam)["mother_handle"], mo)


def test_a_failure_that_will_not_go_away_rejects_and_the_queue_goes_on(w, b):
    fa, fa_anc = w.person("Queue", "Goes", "M", born=1850)
    was = snapshot(w, [fa])
    kid = anc_id()
    bad = b.file("add_person", name="001-bad", person=new_person(kid, "Half", "Made", birth={"date": "1880"}),
                 relations={"father_ancestry_id": fa_anc}, citation=cit())
    good = b.file("add_event", name="002-good", subject={"ancestry_id": fa_anc}, event={"type": "Death", "date": "1910"}, citation=cit())
    wrong_gid = b.file("update_family", name="003-nofamily", family="F99999", set={"private": True})
    FAULTS.append(("POST", "families/", 400, {"error": {"code": 400, "message": "Schema validation failed"}}, 0))
    out = b.run()
    has(out, "FAILED 001-bad"); has(out, "rolling back"); has(out, "REJECT 001-bad"); lacks(out, "STOP")
    eq(b.where(bad), "rejected"); has(b.reason(bad), "Schema validation failed")
    eq(w.by_anc(kid), None, "nothing of the failed proposal is left")
    eq(b.where(good), "applied", "and the next one was still applied")
    eq(len(w.events_of(fa, "Death")), 1); eq(len(w.families_of(fa)), 0)
    assert json.loads(was)[0][0]["event_ref_list"] == w.get("people", fa)["event_ref_list"][:1]
    eq(b.where(wrong_gid), "rejected"); has(b.reason(wrong_gid), "family F99999 not found")


def test_a_date_that_cannot_be_read_rejects_that_file_only(w, b):
    """Before 0.3.1 one unreadable date stopped the whole queue, or the run itself, every half hour."""
    fa, fa_anc = w.person("Known", "Father", "M", born=1850)
    ev = lambda **e: dict(subject={"ancestry_id": fa_anc}, event={"type": "Residence", **e}, citation=cit())
    cases = {
        b.file("add_person", person=new_person(anc_id(), "Bad", "Date", birth={"date": "abt 1880"}), relations={"father_ancestry_id": fa_anc}): "is not a date",
        b.file("add_person", person=new_person(anc_id(), "Bad", "Shape", birth="1880"), relations={"father_ancestry_id": fa_anc}): "must be an object",
        b.file("add_event", **ev(date="June 1910")): "is not a date",
        b.file("add_event", **ev(date="1910-13-45")): "is not a date",
        b.file("add_event", **ev(date="1910-02-30")): "is not a date",
        b.file("add_event", **ev(date=1910)): "in quotes",
        b.file("add_event", **ev(date="2999")): "in the future",
        b.file("add_event", **ev(date="1910", date_quality="circa")): "must be one of",
        b.file("add_event", **ev(date="1910", date_quality="between")): "not supported",
        b.file("add_event", subject={"ancestry_id": fa_anc}, event={"type": "Residence", "date": "1910"}, citation=cit(date="16 April 1979")): "citation.date",
        b.file("update_event", subject={"ancestry_id": fa_anc}, event={"type": "Birth"}, set={"date": "30 May 1866"}, citation=cit()): "set.date",
        b.file("add_family", family={"father_ancestry_id": fa_anc, "marriage": {"date": "1875-6-26"}}, citation=cit()): "family.marriage.date",
    }
    good = b.file("add_event", name="zzz-good", **ev(date="1904-02-29", date_quality="about"))
    out = b.run()
    for name, why in cases.items():
        eq(b.where(name), "rejected", f"{name}\n{out}"); has(b.reason(name), why)
    eq(b.where(good), "applied", "the file behind them was still applied"); lacks(out, "STOP"); lacks(out, "Traceback")
    eq(len(w.get("people", fa)["event_ref_list"]), 2, "and nothing of the bad ones was written")


def test_a_fault_in_one_file_does_not_block_the_queue_but_a_lost_connection_does(w, b):
    fa, fa_anc = w.person("Queue", "Robust", "M", born=1850)
    was = snapshot(w, [fa])
    real = ap.place_handle
    def place_handle(name, *a, **kw):
        if name == "BOOM": raise KeyError("something the applier did not foresee")
        if name == "DOWN": raise requests.exceptions.ConnectionError("connection refused")
        return real(name, *a, **kw)
    ap.place_handle = place_handle
    try:
        bad = b.file("add_event", name="001-bad", subject={"ancestry_id": fa_anc}, event={"type": "Death", "date": "1910", "place": "BOOM"}, citation=cit())
        good = b.file("add_event", name="002-good", subject={"ancestry_id": fa_anc}, event={"type": "Burial", "date": "1910"}, citation=cit(page="p2"))
        out = b.run()
        has(out, "FAILED 001-bad"); has(out, "rolling back"); lacks(out, "STOP")
        eq(b.where(bad), "rejected"); has(b.reason(bad), "KeyError"); has(b.reason(bad), "tell Claude")
        eq(b.where(good), "applied"); eq(len(w.events_of(fa, "Death")), 0); eq(len(w.events_of(fa, "Burial")), 1)
        down = b.file("add_event", name="003-down", subject={"ancestry_id": fa_anc}, event={"type": "Death", "date": "1911", "place": "DOWN"}, citation=cit(page="p3"))
        behind = b.file("add_event", name="004-behind", subject={"ancestry_id": fa_anc}, event={"type": "Residence", "date": "1900"}, citation=cit(page="p4"))
        out = b.run()
        has(out, "STOP at 003-down"); eq(b.where(down), "inbox", "it is tried again next time"); eq(b.where(behind), "inbox")
    finally:
        ap.place_handle = real
    out = b.run()
    eq(out.count("APPLIED"), 2, out)


def test_busy_database_and_expired_token(w, b):
    fa, fa_anc = w.person("Busy", "Database", "M", born=1850)
    real_time, naps = ap.time, []
    ap.time = type("T", (), {"sleep": staticmethod(naps.append), "time": staticmethod(time.time)})
    try:
        FAULTS.append(("PUT", f"people/{fa}", 500, "sqlite3.OperationalError: database is locked", 0))
        FAULTS.append(("GET", "events/", 401, {"message": "Token has expired"}, 0))
        name = b.file("add_event", subject={"ancestry_id": fa_anc}, event={"type": "Death", "date": "1910"}, citation=cit())
        out = b.run()
    finally:
        ap.time = real_time
    has(out, "APPLIED"); eq(b.where(name), "applied"); assert 2 in naps, naps
    eq(len(w.events_of(fa, "Death")), 1)


def test_only_one_run_at_a_time(w, b):
    fa, fa_anc = w.person("Lock", "Ed", "M", born=1850)
    name = b.file("add_event", subject={"ancestry_id": fa_anc}, event={"type": "Death", "date": "1910"}, citation=cit())
    held = ap.take_lock(wait=0)
    real = ap.take_lock
    ap.take_lock = lambda wait=0: real(wait=0)
    try:
        out = b.run()
    finally:
        ap.take_lock = real
        held.close()
    has(out, "another applier run"); eq(b.where(name), "inbox")
    has(b.run(), "APPLIED")


# ---------------------------------------------------------------- closing the checker's flag (review)
def flag_kit(w):
    """The tags as the checker leaves them, a source, and a maker of citations: (tags by name, citation(...))."""
    have = {t["name"]: t["handle"] for t in w.send("GET", "tags/", params={"page": 1, "pagesize": 500})}
    tag = {n: have.get(n) or w.make("tags", {"_class": "Tag", "name": n, "color": "#000000", "priority": 0})
           for n in ("needs-human", "ai-validated", "unreviewed", "agent-proposed", "agent-validator", "reviewed")}
    src = w.make("sources", {"_class": "Source", "title": "Test census of 1900", "author": "", "pubinfo": "", "private": False, "tag_list": []})

    def citation(page, tags=("needs-human", "agent-validator"), said="consistent", flags="surname Smith differs from Novak"):
        notes = []
        if said:
            notes.append(w.make("notes", {"_class": "Note", "type": "Research", "format": 0, "private": False, "tag_list": [],
                                          "text": {"_class": "StyledText", "tags": [], "string":
                                                   f"Validator (test-model, 2026-10-28): {said}, confidence 3/4, tier record.\nReads well."
                                                   + (f"\nFlags: {flags}" if flags else "")}}))
        return w.make("citations", {"_class": "Citation", "source_handle": src, "page": page, "confidence": 2, "private": False,
                                    "tag_list": [tag[t] for t in tags], "note_list": notes, "media_list": [], "attribute_list": []})
    return tag, citation


def tags_of(w, endpoint, handle, tag):
    """The names of the tags an object carries, of those the kit knows."""
    back = {h: n for n, h in tag.items()}
    return sorted(back[t] for t in w.get(endpoint, handle)["tag_list"] if t in back)


def closing_notes(w, citation):
    texts = [w.get("notes", h)["text"]["string"] for h in w.get("citations", citation)["note_list"]]
    return [t for t in texts if t.startswith("Flag closed (")]


def test_a_review_says_once_what_keeps_its_flag_as_it_stands_at_the_end(w, b):
    """0.7.2. A fact with several flagged sources was reported after each of them: 'still flagged' for sources that
    the same file went on to close, and the same fact several times over."""
    tag, citation = flag_kit(w)
    c1, c2, c3, c4, c5 = (citation(f"page {i}") for i in range(1, 6))
    flagged = [tag["needs-human"], tag["agent-validator"]]
    born = w.event("Birth", (1880, 3, 12), citation_list=[c1, c2, c3], tag_list=flagged)      # every source of it is in the file
    lived = w.event("Residence", (1900,), citation_list=[c3, c4, c5], tag_list=flagged)       # one of its sources is not
    per, anc = w.person("Anna", "Novak", "F", born=None, died=1950, events=(born, lived))
    g = lambda h: w.gid("citations", h)                                                      # noqa: E731
    name = b.file("review", ancestry_attached=None, reasoning="Ordinary differences for a census.",
                  reviews=[{"citation": g(c)} for c in (c1, c2, c3, c4)])
    b.run(); b.run("--held"); out = b.run("--approve", "all")
    eq(b.where(name), "applied", out); has(out, "review for 4 source(s) and 1 fact(s)")
    eq(tags_of(w, "events", born, tag), ["agent-validator", "ai-validated"], "its last flagged source closed, the birth's flag went")
    eq(tags_of(w, "events", lived, tag), ["agent-validator", "needs-human"], "a source the file did not name still flags the residence")
    line = next(ln for ln in out.split("\n") if ln.startswith(f"APPLIED {name}.json"))
    eq(line.count(w.gid("events", lived)), 1, f"the residence is said once: {line}")
    has(line, f"'facts still flagged': ['{w.gid('events', lived)} ({g(c5)} still flagged)']")
    has(line, f"'facts': ['{w.gid('events', born)}']")
    lacks(line.split("'facts still flagged'")[1], w.gid("events", born))                     # the birth is not called flagged: it no longer is


def test_review_waits_for_chris_then_closes_the_flag_and_keeps_the_reason(w, b):
    tag, citation = flag_kit(w)
    c1, c2, c3, c4 = citation("page 1"), citation("page 2"), citation("page 3", said="partial", flags=""), citation("page 4")
    born = w.event("Birth", (1880, 3, 12), citation_list=[c1, c2], tag_list=[tag["needs-human"], tag["agent-validator"]])
    lived = w.event("Residence", (1900,), citation_list=[c3], tag_list=[tag["ai-validated"], tag["needs-human"]])
    per, anc = w.person("Anna", "Novak", "F", born=None, died=1950, events=(born, lived))
    p = w.get("people", per); p["citation_list"] = [c4]; w.send("PUT", f"people/{per}", json=p)
    g = lambda h: w.gid("citations", h)
    first = b.file("review", ancestry_attached=None, reasoning="Ordinary differences for a census.", reviews=[
        {"citation": g(c1), "why": "The census lists her as Smith, her married name, which the tree has"},
        {"citation": g(c3)}, {"citation": g(c4)}])
    out = b.run()
    eq(b.where(first), "held", out); has(out, f"HOLD {first}.json: closes 3 “needs a look” flags")
    eq(tags_of(w, "citations", c1, tag), ["agent-validator", "needs-human"], "nothing changes before Chris approves")
    eq(closing_notes(w, c1), [])
    listing = b.run("--held")
    for part in ("CLOSE FLAGS  3 source(s) marked “needs a look”", "Approving says that the reason given for each one holds",
                 "reason: The census lists her as Smith, her married name, which the tree has",
                 "reason: Ordinary differences for a census.   [2 sources]",
                 f"{g(c1)}  Test census of 1900; page 1", f"on: Birth {w.gid('events', born)} (12 Mar 1880) of {w.gid('people', per)} Anna Novak",
                 f"on: the person {w.gid('people', per)} Anna Novak",
                 "the checker, 2026-10-28: consistent — surname Smith differs from Novak",
                 "        ! the checker, 2026-10-28: partial, and no flag of its own",
                 "    ! 1 of them: the checker did not find that the record supports the fact. Closing says that this has been put right.",
                 f"{w.gid('events', born)} keeps its flag: {g(c2)}, also cited there, is still flagged", "proposed by: karel"):
        has(listing, part)
    has((ap.HELD / "_WAITING.txt").read_text(encoding="utf-8"), "CLOSE FLAGS  3 source(s)")
    out = b.run("--dry-run", "--approve", first)
    has(out, f"WOULD APPLY {first}.json"); eq(b.where(first), "held")
    eq(tags_of(w, "citations", c1, tag), ["agent-validator", "needs-human"], "a dry run writes nothing")
    eq(closing_notes(w, c1), [])
    out = b.run()                                          # the approval was recorded: the next run applies it
    eq(b.where(first), "applied", out); has(out, "review for 3 source(s) and 1 fact(s)")
    for c in (c1, c3, c4):
        eq(tags_of(w, "citations", c, tag), ["agent-validator", "ai-validated"], "the flag gives way to ai-validated")
    today = ap.date.today().isoformat()
    eq(closing_notes(w, c1), [f"Flag closed ({today}, approved by Chris): The census lists her as Smith, her married name, "
                              f"which the tree has. Proposed by karel in {first}."])
    eq(closing_notes(w, c3), [f"Flag closed ({today}, approved by Chris): Ordinary differences for a census. Proposed by karel in {first}."])
    eq(tags_of(w, "events", born, tag), ["agent-validator", "needs-human"], "another flagged source is still on the birth")
    eq(tags_of(w, "events", lived, tag), ["ai-validated"], "the residence had the one source: its flag goes, and one state is left")
    eq(tags_of(w, "citations", c2, tag), ["agent-validator", "needs-human"], "a source the file did not name is not touched")
    has(out, "facts still flagged")
    second = b.file("review", ancestry_attached=None, agent="validator", reasoning="Read again: nothing left to remark on.",
                    reviews=[{"citation": g(c2)}])
    b.run(); out = b.run("--approve", second)
    eq(b.where(second), "applied", out)
    eq(tags_of(w, "events", born, tag), ["agent-validator", "ai-validated"], "with its last flagged source closed, the birth's flag goes")
    has(closing_notes(w, c2)[0], "Proposed by validator in")
    has(b.run("--undo", second), ": undone")
    eq(tags_of(w, "citations", c2, tag), ["agent-validator", "needs-human"]); eq(closing_notes(w, c2), [])
    eq(tags_of(w, "events", born, tag), ["agent-validator", "needs-human"])
    has(b.run("--undo", first), ": undone")
    for c in (c1, c3, c4):
        eq(tags_of(w, "citations", c, tag), ["agent-validator", "needs-human"], "undone: flagged again")
        eq(closing_notes(w, c), [])
    eq(tags_of(w, "events", lived, tag), ["ai-validated", "needs-human"], "undone: exactly as it was")


def test_review_names_flagged_citations_or_is_rejected(w, b):
    tag, citation = flag_kit(w)
    c1, c2 = citation("page 1"), citation("page 2", tags=("ai-validated",), flags="")
    born = w.event("Birth", (1880,), citation_list=[c1, c2], tag_list=[tag["needs-human"]])
    per, anc = w.person("Anna", "Novak", "F", born=None, died=1950, events=(born,))
    g = lambda h: w.gid("citations", h)
    one = {"citation": g(c1), "why": "her married name"}
    bad = {
        b.file("review", reviews=[{"citation": "C9999", "why": "x"}]): "citation not found in Gramps",
        b.file("review", reviews=[one, dict(one)]): "named twice in this file",
        b.file("review", reviews=[]): "reviews must be a list of {citation, why}",
        b.file("review", reviews="C0001"): "reviews must be a list of {citation, why}",
        b.file("review", reviews=[g(c1)]): "must be {citation, why}",
        b.file("review", reviews=[{"citation": g(c1), "why": ["a list"]}]): "why must be text",
        b.file("review", reviews=[{"citation": g(c1), "reason": "her married name"}]): "'reason' is not read (the reason goes in why)",
        b.file("review", reviews=[{"citation": g(c2)}]): "nothing to close",
        b.file("review", reviews=[one], reasoning=""): "reasoning missing",
        b.file("review", reviews=[one], agent="somebody"): "agent must be karel, validator or claude",
        b.file("review", reviews=[one] * (ap.MAX_REVIEWS + 1)): f"at most {ap.MAX_REVIEWS} reviews in one file",
        b.file("add_event", agent="claude", subject={"ancestry_id": anc}, event={"type": "Residence", "date": "1900"}): "agent must be karel",
        b.file("add_event", agent="validator", ancestry_attached=None, subject={"ancestry_id": anc},
               event={"type": "Residence", "date": "1900"}): "ancestry_attached must be true",
    }
    mine = b.file("review", ancestry_attached=None, agent="claude", reviews=[one])     # no ancestry_attached, and from Claude: in order
    out = b.run()
    for name, why in bad.items():
        eq(b.where(name), "rejected", f"{name}: {why}\n{out}"); has(b.reason(name), why)
    eq(b.where(mine), "held", out)
    eq(tags_of(w, "citations", c1, tag), ["agent-validator", "needs-human"])
    lacks(out, "APPLIED")


def test_a_review_overtaken_by_another_changes_nothing_more(w, b):
    tag, citation = flag_kit(w)
    c1, c5 = citation("page 1"), citation("page 5")
    born = w.event("Birth", (1880,), citation_list=[c1], tag_list=[tag["needs-human"]])
    died = w.event("Death", (1950,), citation_list=[c5], tag_list=[tag["needs-human"]])
    w.person("Anna", "Novak", "F", born=None, died=None, events=(born, died))
    g = lambda h: w.gid("citations", h)
    a = b.file("review", name="a-karel", reviews=[{"citation": g(c1), "why": "her married name"}])
    same = b.file("review", name="b-checker", agent="validator", reviews=[{"citation": g(c1), "why": "read again"}])
    both = b.file("review", name="c-both", reviews=[{"citation": g(c1), "why": "her married name"}, {"citation": g(c5), "why": "age a year out"}])
    out = b.run()
    for n in (a, same, both):
        eq(b.where(n), "held", out)
    has(b.run("--held"), "read together with no.")
    out = b.run("--approve", a)
    eq(b.where(a), "applied", out)
    eq(b.where(same), "rejected", "a review with nothing left to close is turned away\n" + out); has(b.reason(same), "nothing to close")
    eq(b.where(both), "held", "one that still has something to close waits on")
    listing = b.run("--held")
    has(listing, "CLOSE FLAGS  1 source(s)"); has(listing, f"nothing to do for {g(c1)}: no longer flagged")
    has(listing, "closes 1 “needs a look” flag\n")
    out = b.run("--approve", both)
    eq(b.where(both), "applied", out); has(out, "'nothing to do': ['" + g(c1) + "']")
    eq(len(closing_notes(w, c1)), 1, "the citation closed earlier gets no second note")
    eq(tags_of(w, "citations", c5, tag), ["agent-validator", "ai-validated"])
    eq(tags_of(w, "events", died, tag), ["ai-validated"])


def test_review_lifts_a_flag_left_on_a_fact_and_leaves_reviewed_alone(w, b):
    tag, citation = flag_kit(w)
    left = citation("page 6", tags=("ai-validated", "agent-validator"), flags="")              # its own flag is gone; the fact's is not
    seen = citation("page 7", tags=("reviewed", "needs-human"))                                # Chris has read this one himself
    wed = citation("page 8")
    byhand = citation("page 9", tags=("needs-human",), said=None)                              # flagged by hand: no checker's note
    e_left = w.event("Residence", (1900,), citation_list=[left], tag_list=[tag["needs-human"]])
    e_seen = w.event("Census", (1910,), citation_list=[seen, byhand], tag_list=[tag["needs-human"], tag["agent-proposed"]])
    fa, _ = w.person("Jan", "Novak", "M", born=1850, died=1910, events=(e_left, e_seen))
    mo, _ = w.person("Marie", "Vesela", "F", born=1855, died=1920)
    fam = w.family(fa, mo, citation_list=[wed], tag_list=[tag["needs-human"], tag["unreviewed"]])
    g = lambda h: w.gid("citations", h)
    name = b.file("review", reasoning="Ordinary for the kind of record.",
                  reviews=[{"citation": g(c)} for c in (left, seen, wed, byhand)])
    out = b.run()
    eq(b.where(name), "held", out)
    listing = b.run("--held")
    has(listing, "its own flag is closed already: this closes the one left on the fact")
    has(listing, "the checker left no note on it: the flag was put there by hand")
    has(listing, f"on: the family {w.gid('families', fam)} (")
    lacks(listing, "keeps its flag")                       # both sources of the census are in this file
    out = b.run("--approve", name)
    eq(b.where(name), "applied", out); has(out, "review for 3 source(s) and 3 fact(s)")
    eq(tags_of(w, "citations", left, tag), ["agent-validator", "ai-validated"]); eq(len(closing_notes(w, left)), 1)
    eq(tags_of(w, "events", e_left, tag), ["ai-validated"])
    eq(tags_of(w, "citations", seen, tag), ["reviewed"], "reviewed stays, and nothing is put beside it")
    eq(tags_of(w, "citations", byhand, tag), ["ai-validated"])
    eq(tags_of(w, "events", e_seen, tag), ["ai-validated"], "one state is left on the fact")
    eq(tags_of(w, "citations", wed, tag), ["agent-validator", "ai-validated"])
    eq(tags_of(w, "families", fam, tag), ["ai-validated"])
    eq(w.get("families", fam)["father_handle"], fa, "the family is otherwise as it was")
    has(b.run("--undo", name), ": undone")
    eq(tags_of(w, "citations", seen, tag), ["needs-human", "reviewed"]); eq(tags_of(w, "families", fam, tag), ["needs-human", "unreviewed"])
    eq(tags_of(w, "events", e_seen, tag), ["agent-proposed", "needs-human"]); eq(closing_notes(w, left), [])


def test_the_checkers_own_review_is_a_file_the_applier_takes_and_holds(w, b):
    """The checker never takes a flag off: for a flagged citation that it now passes it files a review. That
    file, exactly as export/validator.py writes it, is held, listed and applied like one of Karel's."""
    import types
    sys.path.insert(0, str(HERE.parent / "export"))
    vspec = importlib.util.spec_from_file_location("validator", HERE.parent / "export" / "validator.py")
    v = importlib.util.module_from_spec(vspec); vspec.loader.exec_module(v)
    assert v.REVIEWS_PER_FILE <= ap.MAX_REVIEWS
    eq(v.NOTE_HEAD.pattern, ap.CHECKER_NOTE.pattern, "both read the checker's note the same way")
    tag, citation = flag_kit(w)
    c1, c2 = citation("page 1"), citation("page 2")
    born = w.event("Birth", (1880,), citation_list=[c1, c2], tag_list=[tag["needs-human"]])
    w.person("Anna", "Novak", "F", born=None, died=1950, events=(born,))
    passed = [{"gramps_id": w.gid("citations", c), "checked": "2026-12-27T08:00:00+00:00", "verdict": "consistent",
               "confidence_suggested": 3, "model": "some-model",
               "ordinary": ["record: Anna Smith; tree: Anna Novak, whose married name Smith is in the tree"]} for c in (c1, c2)]
    said = v.propose_reviews(passed, types.SimpleNamespace(proposals=str(ap.ROOT), out=str(b.dir)))
    name = f"{ap.date.today()}-checker-review-01"
    has(said, f"{name}.json"); has(said, "2 flagged citation(s) now pass. Their flags stay until Chris approves:")
    out = b.run()
    eq(b.where(name), "held", out); has(out, f"HOLD {name}.json: closes 2 “needs a look” flags")
    listing = b.run("--held")
    has(listing, "proposed by: validator")
    has(listing, "reason: Read again by the checker on 2026-12-27: consistent, confidence 3/4, and no remark left. What it met is ordinary "
                 "for such a record: record: Anna Smith; tree: Anna Novak, whose married name Smith is in the tree.   [2 sources]")
    out = b.run("--approve", name)
    eq(b.where(name), "applied", out)
    for c in (c1, c2):
        eq(tags_of(w, "citations", c, tag), ["agent-validator", "ai-validated"])
        has(closing_notes(w, c)[0], f"Proposed by validator in {name}.")
    eq(tags_of(w, "events", born, tag), ["ai-validated"])
    again = v.propose_reviews(passed, types.SimpleNamespace(proposals=str(ap.ROOT), out=str(b.dir)))
    has(again, f"{ap.date.today()}-checker-review-02.json")           # a name already used, in any of the folders, is not used again


def test_a_review_made_from_the_readings_is_one_the_applier_takes(w, b):
    """site/flags.py --review turns the readings that say nothing is left to settle into review proposals, signed
    by whoever made the readings. The applier takes such a file from Claude, holds it and applies it like any other."""
    fspec = importlib.util.spec_from_file_location("flags", HERE.parent / "site" / "flags.py")
    flags = importlib.util.module_from_spec(fspec); fspec.loader.exec_module(flags)
    assert flags.PER_FILE <= ap.MAX_REVIEWS and set(flags.REVIEWERS) < ap.REVIEW_AGENTS
    eq(flags.NOTE_HEAD.pattern, ap.CHECKER_NOTE.pattern)
    tag, citation = flag_kit(w)
    c1, c2 = citation("page 1"), citation("page 2", said="contradicts")
    born = w.event("Birth", (1880,), citation_list=[c1], tag_list=[tag["needs-human"]])
    died = w.event("Death", (1950,), citation_list=[c2], tag_list=[tag["needs-human"]])
    w.person("Anna", "Novak", "F", born=None, died=None, events=(born, died))
    g = lambda h: w.gid("citations", h)
    note_of = lambda h: {"id": "N" + g(h), "type": "Research", "text": w.get("notes", w.get("citations", h)["note_list"][0])["text"]["string"]}
    B = {"notes": {n["id"]: n for n in (note_of(c1), note_of(c2))},
         "citations": {g(c): {"id": g(c), "flags": ["needs-human"], "review": "unreviewed", "notes": ["N" + g(c)]} for c in (c1, c2)}}
    R = {"read": "2026-12-26", "by": "claude", "items": {
        g(c1): {"note": "2026-10-28", "kind": "ok", "why": ["m"], "settle": ""},
        g(c2): {"note": "2026-10-28", "kind": "open", "why": [], "settle": "The register and the stone give two dates. A third record would decide."}}}
    paths = flags.write_reviews(flags.review_proposals(B, R), str(ap.ROOT), "2026-12-27")
    eq([Path(p).name for p in paths], ["2026-12-27-readings-review-01.json"])
    name = "2026-12-27-readings-review-01"
    out = b.run()
    eq(b.where(name), "held", out); has(out, f"HOLD {name}.json: closes 1 “needs a look” flag")
    listing = b.run("--held")
    has(listing, "reason: The record uses a married name that the tree already has."); has(listing, "proposed by: claude")
    has(listing, "the checker, 2026-10-28: consistent — surname Smith differs from Novak")
    lacks(listing, g(c2))                                  # an open question is not among them
    out = b.run("--approve", name)
    eq(b.where(name), "applied", out)
    eq(tags_of(w, "citations", c1, tag), ["agent-validator", "ai-validated"]); eq(tags_of(w, "events", born, tag), ["ai-validated"])
    eq(closing_notes(w, c1), [f"Flag closed ({ap.date.today()}, approved by Chris): The record uses a married name that the tree already has. "
                              f"Proposed by claude in {name}."])
    eq(tags_of(w, "citations", c2, tag), ["agent-validator", "needs-human"]); eq(tags_of(w, "events", died, tag), ["needs-human"])


def test_verdicts_and_repair_links_still_work(w, b):
    fa, fa_anc = w.person("Verdict", "Case", "M", born=1850)
    b.file("add_event", subject={"ancestry_id": fa_anc}, event={"type": "Death", "date": "1910"}, citation=cit())
    b.run()
    cit_h = w.events_of(fa, "Death")[0]["citation_list"][0]
    (ap.VALID / "v1.json").write_text(json.dumps({"gramps_handle": cit_h, "verdict": "supports", "flags": [], "confidence_suggested": 3,
                                                  "match_points": 4, "note": "ok"}))
    out = b.run("--verdicts")
    has(out, "ai-validated"); eq(w.get("citations", cit_h)["confidence"], 3)
    p = w.get("people", fa); p["family_list"].append("nosuchfamily"); w.send("PUT", f"people/{fa}", json=p)
    has(b.run("--repair-links"), "1 people")
    eq(w.get("people", fa)["family_list"], [])


def test_private_records_are_invisible_to_a_guest(w, b):
    """Only meaningful against the real API: the public export logs in as a Guest."""
    if not LIVE or not os.environ.get("APPLIER_TEST_GUEST"):
        return "skipped (needs the real API and APPLIER_TEST_GUEST=user:password)"
    gu, gp = os.environ["APPLIER_TEST_GUEST"].split(":", 1)
    fa, fa_anc = w.person("Public", "Father", "M", born=1850)
    kid = anc_id()
    b.file("add_person", person=new_person(kid, "Hidden", "Child", birth={"date": "1990"}, private=True), relations={"father_ancestry_id": fa_anc})
    b.file("add_event", subject={"ancestry_id": fa_anc}, event={"type": "Residence", "date": "1900", "private": True}, citation=cit())
    b.run(); b.approve_all()
    token = requests.post(f"{BASE}/token/", json={"username": gu, "password": gp}).json()["access_token"]
    guest = lambda path: requests.request("GET", f"{BASE}/{path}", headers={"Authorization": f"Bearer {token}"}).json()
    p = w.by_anc(kid)
    eq(guest(f"people/{p['handle']}"), {}, "a guest gets nothing for the private person")
    eq(guest(f"families/{p['parent_family_list'][0]}")["child_ref_list"], [], "nor the link to them")
    eq(len(guest(f"people/{fa}")["event_ref_list"]), 1, "nor the private event (only the birth is left)")


def main():
    global MOCK
    wanted = sys.argv[1:]
    tests = [(n, f) for n, f in globals().items() if n.startswith("test_") and (not wanted or any(x in n for x in wanted))]
    failed = 0
    started = time.time()
    for name, fn in tests:
        MOCK = MockGramps()
        FAULTS.clear()
        try:
            note = fn(World(), Box())
            print(f"ok    {name}" + (f"  — {note}" if note else ""))
        except Exception:
            failed += 1
            print(f"FAIL  {name}")
            traceback.print_exc()
    print(f"\n{len(tests) - failed} passed, {failed} failed ({'real API at ' + LIVE if LIVE else 'imitation API'}, "
          f"applier {ap.VERSION}, {time.time() - started:.0f}s)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
