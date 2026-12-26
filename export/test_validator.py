#!/usr/bin/env python3
"""Tests for export/validator.py, the checker.

    python3 export/test_validator.py              # every test
    python3 export/test_validator.py flag         # only the tests whose names contain a word

No model and no Gramps are needed: the tree is an invented one held in memory behind an imitation of the
calls the checker makes, and the model is a script that answers what each test tells it to. Every name here
is invented. Covers:

  * what the model is told: the other names, the family and the dated events of the people in a claim, and
    nothing about anyone living or private; never its own earlier notes;
  * a first check tags as before, and its note carries the kind of a flag and what would settle it;
  * a flag is never taken off: reading a flagged citation again writes a note only when the verdict changes,
    and for one that now passes it files a review proposal that waits for Chris;
  * the comparison with the readings made by hand (content/research/flags.json).

Standard library only.
"""
import contextlib
import copy
import datetime as dt
import importlib.util
import io
import json
import os
import sys
import tempfile
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
spec = importlib.util.spec_from_file_location("validator", HERE / "validator.py")
v = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v)

TODAY = dt.date.today().isoformat()
PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000001"
                    "e221bc330000000049454e44ae426082")


# ---------------------------------------------------------------- an invented tree, as the Gramps Web API gives it
class World:
    def __init__(self):
        self.db = {t: {} for t in v.TABLES}
        self.n = 0
        self.writes = []                                    # (method, path) of every write the checker made
        self.tag = {n: self.add("tags", {"name": n}) for n in
                    ("unreviewed", "agent-proposed", "ai-validated", "needs-human", "agent-validator", "reviewed")}
        self.src = self.add("sources", {"title": "Census of 1900", "author": "", "pubinfo": ""})

    def add(self, table, obj):
        self.n += 1
        h = f"{table[:2]}{self.n:04d}"
        self.db[table][h] = {"handle": h, "gramps_id": f"{table[0].upper()}{self.n:04d}", "private": False, "tag_list": [],
                             "note_list": [], **obj}
        return h

    def date(self, y, m=0, d=0):
        return {"dateval": [d, m, y, False], "modifier": 0, "quality": 0, "calendar": 0, "sortval": y * 10000 + m * 100 + d, "text": ""}

    def place(self, name):
        return self.add("places", {"name": {"value": name}, "title": name, "placeref_list": []})

    def event(self, etype, ymd=None, place=None, cites=(), tags=(), **kw):
        return self.add("events", {"type": etype, "date": self.date(*ymd) if ymd else None, "place": self.place(place) if place else "",
                                   "description": "", "citation_list": list(cites), "tag_list": [self.tag[t] for t in tags], **kw})

    def person(self, first, surname, gender, events=(), also=(), **kw):
        name = lambda f, s, t: {"first_name": f, "surname_list": [{"surname": s, "primary": True, "prefix": ""}], "suffix": "",
                                "title": "", "type": t, "call": "", "nick": "", "private": False, "citation_list": []}
        return self.add("people", {"gender": {"F": 0, "M": 1}.get(gender, 2), "primary_name": name(first, surname, "Birth Name"),
                                   "alternate_names": [name(f, s, t) for f, s, t in also],
                                   "event_ref_list": [{"ref": e, "role": "Primary", "private": False} for e in events],
                                   "family_list": [], "parent_family_list": [], "citation_list": [], "attribute_list": [], **kw})

    def family(self, father, mother, children=(), events=(), **kw):
        h = self.add("families", {"father_handle": father, "mother_handle": mother, "citation_list": [],
                                  "child_ref_list": [{"ref": c} for c in children],
                                  "event_ref_list": [{"ref": e, "role": "Family"} for e in events], **kw})
        for p in (father, mother):
            if p:
                self.db["people"][p]["family_list"].append(h)
        for c in children:
            self.db["people"][c]["parent_family_list"].append(h)
        return h

    def note(self, text, ntype="Research", **kw):
        return self.add("notes", {"text": {"string": text}, "type": ntype, **kw})

    def citation(self, page, tags=("unreviewed",), notes=(), image=False, **kw):
        media = [{"ref": self.add("media", {"mime": "image/png", "path": "x.png", "desc": "scan"})}] if image else []
        return self.add("citations", {"source_handle": self.src, "page": page, "confidence": 2, "date": None, "attribute_list": [],
                                      "media_list": media, "note_list": list(notes), "tag_list": [self.tag[t] for t in tags], **kw})

    def checker_note(self, verdict, flags="", when="2026-10-28", model="old-model"):
        return self.note(f"Validator ({model}, {when}): {verdict}, confidence 2/4, tier index.\nWhat the old run saw."
                         + (f"\nFlags: {flags}" if flags else ""))

    def names(self, table, handle):
        back = {h: n for n, h in self.tag.items()}
        return sorted(back[t] for t in self.db[table][handle]["tag_list"])

    def notes_of(self, citation):
        return [self.db["notes"][h]["text"]["string"] for h in self.db["citations"][citation]["note_list"]]

    def gid(self, table, handle):
        return self.db[table][handle]["gramps_id"]


class FakeApi:
    """The calls the checker makes, answered from a World."""
    world = None

    def __init__(self, base=None):
        self.w = FakeApi.world

    def login(self, user, password):
        pass

    def paged(self, table):
        return iter([copy.deepcopy(o) for o in self.w.db[table].values()])

    def get(self, path, params=None):
        parts = [x for x in path.split("/") if x]
        if len(parts) == 1:
            return [copy.deepcopy(o) for o in self.w.db[parts[0]].values()]
        return copy.deepcopy(self.w.db[parts[0]][parts[1]])

    def get_bytes(self, path, params=None):
        return PNG

    def send(self, method, path, payload=None):
        parts = [x for x in path.split("/") if x]
        self.w.writes.append((method, path.strip("/")))
        if method == "POST":
            h = self.w.add(parts[0], copy.deepcopy(payload))
            return [{"_class": "Note" if parts[0] == "notes" else "Tag", "type": "add", "handle": h}]
        if method == "PUT":
            self.w.db[parts[0]][parts[1]] = copy.deepcopy(payload)
            return []
        raise AssertionError(f"unexpected {method} {path}")


class Script(v.Model):
    """A model that answers from a script: {words found in the citation detail: answer}. Keeps what it was asked."""
    answers, asked, fail = {}, [], set()

    def __init__(self):
        super().__init__("none", "script-model")

    def resolve_model(self):
        return self.model

    def ask(self, text, images):
        self.calls += 1
        Script.asked.append(text)
        page = next(line for line in text.splitlines() if line.startswith("Citation detail: "))[len("Citation detail: "):]
        if page in Script.fail:
            raise v.ApiError("model gave no usable JSON")
        return dict(CLEAN, **Script.answers.get(page, {}))


CLEAN = {"verdict": "consistent", "match_points": ["name and place"], "ordinary": [], "flags": [], "limits": ["an age, not a date"],
         "kind": None, "settle": None, "tier": "index", "confidence": 2, "note": "Fits."}


class Run:
    """One test's folders, and the checker run against a World with a scripted model."""

    def __init__(self, tmp, world):
        self.out, self.proposals = os.path.join(tmp, "validation"), os.path.join(tmp, "proposals")
        os.makedirs(os.path.join(self.proposals, "inbox"))
        self.readings = os.path.join(tmp, "flags.json")
        self.w = world
        FakeApi.world = world
        v.Api, v.MockModel, v.READINGS = FakeApi, Script, self.readings
        Script.answers, Script.asked, Script.fail = {}, [], set()
        os.environ["GRAMPS_PASSWORD"] = "x"

    def __call__(self, *argv, answers=None):
        if answers is not None:
            Script.answers = answers
        Script.asked.clear()
        self.w.writes.clear()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = v.main(["--user", "u", "--mock", "--out", self.out, "--proposals", self.proposals,
                               "--overrides", os.devnull, *argv])
            except SystemExit as ex:
                code = f"exit {ex.code}"
        return code, out.getvalue(), err.getvalue()

    def verdict(self, gid, folder=None):
        with open(os.path.join(folder or self.out, f"{gid}.json"), encoding="utf-8") as f:
            return json.load(f)

    def asked_about(self, page):
        return next(t for t in Script.asked if f"Citation detail: {page}\n" in t + "\n")


def family_world():
    """Anna Novak, married name Smith, with parents, a husband, a child who has died and one who is living."""
    w = World()
    born = w.event("Birth", (1880, 3, 12), "Stitna, Moravia")
    came = w.event("Immigration", (1913, 5, 14), "New York")
    died = w.event("Death", (1950, 5, 4), "Racine, Wisconsin")
    hidden = w.event("Residence", (1949,), "Hidden Street 5", private=True)
    worked = w.event("Research Note", (2026, 12, 1), "Archive desk")
    anna = w.person("Anna", "Novak", "F", events=(born, came, died, hidden, worked), also=[("Anna", "Smith", "Married Name")])
    john = w.person("John", "Smith", "M", events=(w.event("Birth", (1878,)), w.event("Death", (1940,))))
    jan = w.person("Jan", "Novak", "M", events=(w.event("Birth", (1850,)), w.event("Death", (1910,))))
    marie = w.person("Marie", "Vesela", "F", events=(w.event("Birth", (1855,)), w.event("Death", (1920,))))
    mary = w.person("Mary", "Smith", "F", events=(w.event("Birth", (1903,)), w.event("Death", (1980,))))
    tom = w.person("Tomas", "Smith", "M", events=(w.event("Birth", (1960,), "Livingtown"),))
    w.family(jan, marie, children=(anna,))
    w.family(john, anna, children=(mary, tom), events=(w.event("Marriage", (1902, 6, 2), "Racine, Wisconsin"),))
    return w, {"anna": anna, "john": john, "tom": tom, "born": born, "came": came, "died": died}


def eq(got, want, what=""):
    assert got == want, f"{what}: got {got!r}, wanted {want!r}"


def has(text, part):
    assert part in text, f"{part!r} not in:\n{text}"


def lacks(text, part):
    assert part not in text, f"{part!r} unexpectedly in:\n{text}"


# ---------------------------------------------------------------- the tests
def test_the_model_is_told_other_names_family_and_dates_and_nothing_of_the_living(tmp):
    w, h = family_world()
    old = w.checker_note("consistent", "surname Smith differs from Novak")
    closed = w.note("Flag closed (2026-12-01, approved by Chris): her married name. Proposed by karel in x.")
    secret = w.note("Private remark about Hidden Street", private=True)
    seen = w.note("Transcription (as written): Anna Smith, 21, wife", "Transcript")
    c = w.citation("sheet 4", notes=(old, closed, secret, seen))
    w.db["events"][h["born"]]["citation_list"] = [c]
    lena = w.person("Lena", "Smith", "F", events=(w.event("Birth", (1990,)),))
    w.family(h["tom"], lena, events=(w.event("Marriage", (2015,), cites=[w.citation("licence 9")]),))
    run = Run(tmp, w)
    code, out, err = run("--all")
    eq(code, 0, err)
    text = run.asked_about("sheet 4")
    for part in ("CLAIMS this citation is attached to:\n1. Birth — Anna Novak (1880–1950) — date: 12 March 1880 — place: Stitna, Moravia",
                 "PEOPLE in these claims, as the tree has them (to recognise them by; not evidence for the claims):",
                 "- Anna Novak (1880–1950), female",
                 "  Other names in the tree: Anna Smith (married name)",
                 "  Parents: Jan Novak (1850–1910) and Marie Vesela (1855–1920)",
                 "  Spouse: John Smith (1878–1940), married 2 June 1902; children: Mary Smith (1903–1980), 1 living or private (not named here)",
                 "  In the tree: Birth 12 March 1880, Stitna, Moravia; Immigration 14 May 1913, New York; Death 4 May 1950, Racine, Wisconsin",
                 "EVIDENCE:\nSource: Census of 1900", "Note (Transcript): Transcription (as written): Anna Smith, 21, wife",
                 "IMAGES: none"):
        has(text, part)
    for part in ("Tomas", "Livingtown", "Hidden Street", "Archive desk", "Research Note", "Validator (", "surname Smith differs",
                 "Flag closed", "Lena"):
        lacks(text, part)
    eq(len(Script.asked), 1, "the citation about two living people is not sent at all")
    has(err, "about living people only 1")
    for rule in ("within three years", "A woman under her husband's surname", "When you cannot tell whether a difference is ordinary, flag it",
                 '"settle"', '"ordinary"', '"kind"'):
        has(v.SYSTEM, rule)


def test_a_first_check_tags_as_before_and_says_what_would_settle_a_flag(tmp):
    w, h = family_world()
    good, bad, part = w.citation("sheet 4", image=True), w.citation("entry 9", tags=("agent-proposed",), image=True), w.citation("page 2")
    also = w.citation("stone 3", image=True)             # a second source for the death, and nothing wrong with it
    for c in (part,):                                     # no image: it needs something to read
        w.db["citations"][c]["note_list"] = [w.note("Transcription (as written): Anna Smith", "Transcript")]
    w.db["events"][h["born"]]["citation_list"] = [good]
    w.db["events"][h["died"]]["citation_list"] = [bad, also]
    w.db["events"][h["came"]]["citation_list"] = [part]
    w.db["events"][h["came"]]["tag_list"] = [w.tag["reviewed"]]
    run = Run(tmp, w)
    code, out, err = run("--all", "--apply", answers={
        "sheet 4": {"verdict": "supports", "ordinary": ["record: Anna Smith; tree: Anna Novak (married name Smith is in the tree)"],
                    "tier": "record", "confidence": 4, "kind": "open", "settle": "ignored: nothing is flagged"},
        "entry 9": {"verdict": "contradicts", "flags": ["record: died 3 May 1950; tree: 4 May 1950"], "kind": "fix",
                    "settle": "The death register gives 3 May 1950.\n Correct the date in the tree.", "tier": "record", "confidence": 3},
        "page 2": {"verdict": "partial", "flags": [], "kind": "nonsense", "settle": ""}})
    eq(code, 0, err)
    eq(w.names("citations", good), ["agent-validator", "ai-validated"]); eq(w.names("events", h["born"]), ["agent-validator", "ai-validated"])
    eq(w.names("citations", bad), ["agent-validator", "needs-human"]); eq(w.names("events", h["died"]), ["agent-validator", "needs-human"])
    eq(w.names("citations", also), ["agent-validator", "ai-validated"], "the second source is in order ...")
    assert w.gid("citations", also) > w.gid("citations", bad), "... and was read after the first: it must not hide what the first one raised"
    eq(w.names("citations", part), ["agent-validator", "needs-human"])
    eq(w.names("events", h["came"]), ["reviewed"], "a fact a person has reviewed is never touched")
    note = w.notes_of(good)[-1]
    has(note, f"Validator (script-model, {TODAY}): supports, confidence 4/4, tier record.\nFits.\nMatches: name and place\n"
              "Ordinary: record: Anna Smith; tree: Anna Novak (married name Smith is in the tree)\nLimits: an age, not a date")
    lacks(note, "Kind:"); lacks(note, "To settle:"); lacks(note, "Flags:")
    has(w.notes_of(bad)[-1], "Flags: record: died 3 May 1950; tree: 4 May 1950\nLimits: an age, not a date\nKind: fix\n"
                             "To settle: The death register gives 3 May 1950. Correct the date in the tree.")
    last = w.notes_of(part)[-1]
    has(last, "Kind: part"); lacks(last, "To settle:")            # no kind it knows: the verdict's own; and no sentence made up
    rec = run.verdict(w.gid("citations", bad))
    eq((rec["outcome"], rec["kind"], rec["applied"], rec["was"]), ("needs-human", "fix", True, {"flagged": False, "verdict": None, "when": None}))
    eq([a["value"] for a in w.db["citations"][good]["attribute_list"] if a["type"] == "Tier"], ["record"])
    eq(w.db["citations"][good]["confidence"], 4)
    eq(os.listdir(os.path.join(run.proposals, "inbox")), [], "a first check proposes nothing")
    has(out, "Needs a human (2):")
    code, out, err = run("--all", "--apply")
    eq((code, len(Script.asked), w.writes), (0, 0, []), "a second run has nothing left to do")


def flagged_world():
    """Four citations the checker flagged, one flagged by hand, one a person reviewed."""
    w, h = family_world()
    transcript = lambda: w.note("Transcription (as written): Anna Smith", "Transcript")
    c = {
        "passes": w.citation("sheet 4", ("needs-human", "agent-validator"), (transcript(), w.checker_note("consistent", "surname Smith differs from Novak"))),
        "same": w.citation("entry 9", ("needs-human", "agent-validator"), (transcript(), w.checker_note("contradicts", "died 3 May; tree 4 May"))),
        "worse": w.citation("page 2", ("needs-human", "agent-proposed"), (transcript(), w.checker_note("consistent", "age a year out"))),
        "shared": w.citation("page 3", ("needs-human", "agent-validator"), (transcript(), w.checker_note("supports", "page number differs"))),
        "byhand": w.citation("page 5", ("needs-human",), (transcript(),)),
        "seen": w.citation("page 6", ("needs-human", "reviewed"), (transcript(), w.checker_note("consistent", "x"))),
    }
    w.db["events"][h["born"]].update(citation_list=[c["passes"], c["byhand"]], tag_list=[w.tag["needs-human"]])
    w.db["events"][h["died"]].update(citation_list=[c["same"], c["shared"]], tag_list=[w.tag["needs-human"], w.tag["agent-validator"]])
    w.db["events"][h["came"]].update(citation_list=[c["worse"], c["seen"]], tag_list=[w.tag["needs-human"]])
    answers = {"sheet 4": {"ordinary": ["record: Anna Smith; tree: Anna Novak, whose married name Smith is in the tree"]},
               "entry 9": {"verdict": "contradicts", "flags": ["record: died 3 May 1950; tree: 4 May 1950"], "kind": "fix",
                           "settle": "Correct the date of death to 3 May 1950."},
               "page 2": {"verdict": "irrelevant", "flags": ["the page shows another Anna Smith, born in Ohio"], "kind": "wrong",
                          "settle": "This is another woman of the same name. Take the source off, or attach the right page."},
               "page 3": {"verdict": "supports"}}
    return w, h, c, answers


def test_a_flag_is_never_taken_off_and_a_review_is_proposed_instead(tmp):
    w, h, c, answers = flagged_world()
    g = lambda k: w.gid("citations", c[k])
    run = Run(tmp, w)
    with open(run.readings, "w", encoding="utf-8") as f:
        json.dump({"read": "2026-12-26", "by": "claude", "items": [
            {"id": g("passes"), "note": "2026-10-28", "kind": "ok", "why": ["m"]},
            {"id": g("same"), "note": "2026-10-28", "kind": "fix", "settle": "The register gives 3 May 1950."},
            {"id": g("worse"), "note": "2026-10-28", "kind": "ok", "why": ["a"]},
            {"id": g("shared"), "note": "2026-10-28", "kind": "open", "settle": "Two registers give two page numbers."}]}, f)
    before = copy.deepcopy(w.db)
    eq(run("--flagged", "--all", "--apply")[0], "exit 2", "reading again and writing are two steps")
    code, out, err = run("--flagged", "--all", "--dry-run")
    eq((code, len(Script.asked), w.writes, os.path.exists(os.path.join(run.proposals, "inbox", "x"))), (0, 0, [], False), err)
    has(out, "Dry run — would check 4 citations now"); has(out, "Estimate — 4 citations on claude-sonnet-5-6: ~")
    eq(os.listdir(os.path.join(run.out, "recheck")), [], "a dry run leaves no verdict")
    code, out, err = run("--flagged", "--all", answers=answers)
    eq(code, 0, err)
    eq((w.writes, w.db), ([], before), "reading again writes nothing to the tree")
    eq(len(Script.asked), 4, "its own four: not the one flagged by hand, nor the one a person reviewed")
    has(err, "flagged by hand (no checker's note) 1"); has(err, "reviewed by a person 1")
    recheck = os.path.join(run.out, "recheck")
    eq(sorted(os.listdir(recheck)), sorted(f"{g(k)}.json" for k in ("passes", "same", "worse", "shared")))
    eq(run.verdict(g("passes"), recheck)["was"], {"flagged": True, "verdict": "consistent", "when": "2026-10-28"})
    for part in ("4 flagged citation(s) read again, beside the readings of 2026-12-26 by claude:",
                 "Nothing more to find                         1              1               0",
                 "The tree needs correcting                    0              1               0",
                 "An open question                             1              0               0",
                 f"LOOK AT THESE FIRST. The reading found something wrong, and the checker now passes them (1):\n  {g('shared')}  the reading: an open question",
                 f"Still flagged, though the reading found nothing more to find (1):\n  {g('worse')}  irrelevant — the page shows another Anna Smith",
                 "python3 validator.py --flagged --reapply --apply"):
        has(out, part)
    lacks(out, "now pass. Their flags stay")
    for text in Script.asked:
        lacks(text, "Validator (")                       # it reads the record afresh, not its own earlier verdict

    code, out, err = run("--flagged", "--reapply", "--apply")
    eq((code, len(Script.asked)), (0, 0), err)
    for k in ("passes", "same", "shared"):
        eq(w.names("citations", c[k]), ["agent-validator", "needs-human"], f"{k}: the flag stays on the citation")
    eq(w.names("citations", c["worse"]), ["agent-validator", "needs-human"], "one review state: needs-human")
    for e in ("born", "died", "came"):
        assert "needs-human" in w.names("events", h[e]), f"{e}: the flag stays on the fact"
    has(w.notes_of(c["passes"])[-1], f"Validator (script-model, {TODAY}): consistent, confidence 2/4, tier index.")
    lacks(w.notes_of(c["passes"])[-1], "Flags:")
    eq(len(w.notes_of(c["same"])), 2, "the same verdict as last time: its note is left as it is")
    has(w.notes_of(c["worse"])[-1], "Kind: wrong\nTo settle: This is another woman of the same name.")
    eq(w.db["citations"][c["passes"]]["attribute_list"], [], "a citation that waits for Chris is not rated on the way")
    files = sorted(os.listdir(os.path.join(run.proposals, "inbox")))
    eq(files, [f"{TODAY}-checker-review-01.json"])
    with open(os.path.join(run.proposals, "inbox", files[0]), encoding="utf-8") as f:
        p = json.load(f)
    eq((p["proposal_version"], p["agent"], p["action"], sorted(p)), (1, "validator", "review",
                                                                    ["action", "agent", "proposal_version", "reasoning", "reviews"]))
    eq([r["citation"] for r in p["reviews"]], sorted([g("passes"), g("shared")]))
    eq(p["reviews"][0], {"citation": g("passes"), "why": f"Read again by the checker on {TODAY}: consistent, confidence 2/4, and no remark left. "
                         "What it met is ordinary for such a record: record: Anna Smith; tree: Anna Novak, whose married name Smith is in the tree."})
    has(out, "2 flagged citation(s) now pass. Their flags stay until Chris approves:")
    has(out, "apply_proposals.py --held")
    for k in ("passes", "same", "worse", "shared"):
        eq(run.verdict(g(k), recheck)["applied"], True)

    code, out, err = run("--flagged", "--all", answers=answers)                       # again: nothing is read twice
    eq((code, len(Script.asked), w.writes), (0, 0, []), err)
    has(err, "passes already, and waits for Chris 2"); has(err, "read again already (--redo reads it once more) 2")
    code, out, err = run("--flagged", "--reapply", "--apply")
    eq(w.writes, [], "and nothing is written or proposed twice")
    eq(sorted(os.listdir(os.path.join(run.proposals, "inbox"))), files)


def test_what_was_closed_since_is_left_alone(tmp):
    w, h, c, answers = flagged_world()
    g = lambda k: w.gid("citations", c[k])
    run = Run(tmp, w)
    run("--flagged", "--all", answers=answers)
    # Chris approves a review for two of them before the saved verdicts are written
    for k in ("same", "worse"):
        w.db["citations"][c[k]]["tag_list"] = [w.tag["ai-validated"], w.tag["agent-validator"]]
    code, out, err = run("--flagged", "--reapply", "--apply")
    eq(code, 0, err)
    has(out, "no longer flagged, left alone 2")
    for k in ("same", "worse"):
        eq(w.names("citations", c[k]), ["agent-validator", "ai-validated"], "a saved verdict never flags again what Chris closed")
        eq(len(w.notes_of(c[k])), 2)
    code, out, err = run("--flagged", "--all", answers=answers)
    has(err, "removed 2 verdict file(s) of citations that are no longer flagged")
    eq(sorted(os.listdir(os.path.join(run.out, "recheck"))), sorted(f"{g(k)}.json" for k in ("passes", "shared")))


def test_checking_one_flagged_citation_by_name_cannot_unflag_it_either(tmp):
    w, h, c, answers = flagged_world()
    since = w.event("Residence", (1900,), cites=[c["passes"]], tags=("agent-proposed",))    # cited there since it was flagged
    run = Run(tmp, w)
    code, out, err = run("--ids", w.gid("citations", c["passes"]), "--apply", answers=answers)
    eq(code, 0, err)
    eq(w.names("citations", c["passes"]), ["agent-validator", "needs-human"])
    eq(w.names("events", h["born"]), ["needs-human"])
    eq(w.names("events", since), ["agent-proposed"], "nothing is marked checked on the strength of a source that still waits for Chris")
    eq(len(os.listdir(os.path.join(run.proposals, "inbox"))), 1)
    has(out, "1 flagged citation(s) now pass. Their flags stay until Chris approves:")
    # and with no inbox to write to, the proposal is kept beside the verdicts and the run says so
    os.rename(os.path.join(run.proposals, "inbox"), os.path.join(run.proposals, "gone"))
    code, out, err = run("--ids", w.gid("citations", c["shared"]), "--apply", answers=answers)
    has(out, "is not there: copy the file(s) into the applier's inbox")
    assert os.path.exists(os.path.join(run.out, f"{TODAY}-checker-review-01.json"))


def test_a_model_that_gives_no_answer_leaves_no_verdict(tmp):
    w, h = family_world()
    a, b = w.citation("sheet 4", image=True), w.citation("entry 9", image=True)
    w.db["events"][h["born"]]["citation_list"] = [a]
    w.db["events"][h["died"]]["citation_list"] = [b]
    run = Run(tmp, w)
    Script.fail = {"sheet 4"}
    code, out, err = run("--all", "--apply")
    eq(code, 0, err)
    has(err, "model error"); has(out, "error 1")
    eq(sorted(os.listdir(run.out)), [f"{w.gid('citations', b)}.json"], "no verdict file: the next run asks again")
    eq(w.names("citations", a), ["unreviewed"]); eq(w.names("citations", b), ["agent-validator", "ai-validated"])
    eq(v.parse_json('Here it is: {"verdict": "supports"} thanks'), {"verdict": "supports"})
    eq((v.parse_json('{"verdict": "supp'), v.parse_json("[1, 2]"), v.parse_json("")), (None, None, None))


def test_the_answer_is_tidied_and_the_note_can_be_read_back(tmp):
    j = v.judge({"verdict": "supports", "flags": "one string", "ordinary": None, "confidence": "7", "tier": "guess", "note": " a\n b "})
    eq((j["outcome"], j["flags"], j["ordinary"], j["confidence_suggested"], j["tier_suggested"], j["note"], j["kind"]),
       ("needs-human", ["one string"], [], 4, None, "a b", None))
    eq(v.judge({"verdict": "sideways"})["verdict"], "unreadable"); eq(v.judge({"verdict": "unreadable"})["outcome"], "unchanged")
    eq(v.judge({"verdict": "unreadable", "flags": ["not the page cited"]})["kind"], "wrong")
    eq(v.judge({"verdict": "consistent", "kind": "open", "settle": "x"})["kind"], None)
    eq([v.judge({"verdict": k, "flags": ["f"]})["kind"] for k in ("contradicts", "irrelevant", "partial", "supports")], ["open", "wrong", "part", None])
    rec = dict(v.judge({"verdict": "partial", "flags": ["silent on the death"], "kind": "part", "settle": "Take it off the death."}),
               model="m", checked="2026-12-27T08:00:00+00:00")
    text = v.note_text(rec)
    eq(text, "Validator (m, 2026-12-27): partial, confidence 0/4.\nFlags: silent on the death\nKind: part\nTo settle: Take it off the death.")
    eq(v.last_note(["A transcript", text, "Validator (m, 2026-10-28): supports, confidence 3/4."]),
       {"when": "2026-12-27", "verdict": "partial", "clean": False})
    eq(v.last_note(["Validator (m, 2026-10-28): supports, confidence 3/4.\nFlags: x"])["clean"], False)
    eq(v.last_note(["Validator (m, 2026-10-28): consistent, confidence 3/4.\nLimits: x"])["clean"], True)
    eq(v.last_note(["2026-12-01 (karel): rated record, 3 (high)."]), None)
    assert v.REVIEWS_PER_FILE <= 100, "a review proposal must fit in one file of the applier's (MAX_REVIEWS)"
    spec = importlib.util.spec_from_file_location("flags", HERE.parent / "site" / "flags.py")
    flags = importlib.util.module_from_spec(spec); spec.loader.exec_module(flags)
    eq(v.KIND_LABEL, {k: flags.KINDS[k]["label"] for k in v.KIND_LABEL}, "the kinds are the site's")
    eq(set(v.KINDS), set(flags.KINDS) - {"ok", "unsorted"})
    eq(flags.NOTE_HEAD.pattern, v.NOTE_HEAD.pattern)


def test_the_comparison_points_at_where_reading_and_checker_disagree(tmp):
    path = os.path.join(tmp, "flags.json")
    os.makedirs(tmp, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"read": "2026-12-26", "by": "claude", "items": [
            {"id": "C1", "kind": "ok"}, {"id": "C2", "kind": "ok"}, {"id": "C3", "kind": "open", "settle": "Find the baptism."},
            {"id": "C4", "kind": "detail", "settle": "The page number is 14."}, {"id": "C5", "kind": "fix", "settle": "x"},
            {"id": "C9", "kind": "ok"}]}, f)
    verdicts = {"C1": {"outcome": "ai-validated"}, "C2": {"outcome": "needs-human", "verdict": "consistent", "flags": ["aged 30; the tree makes her 41"]},
                "C3": {"outcome": "ai-validated"}, "C4": {"outcome": "needs-human", "kind": "open", "settle": "Two pages."},
                "C5": {"outcome": "unchanged"}, "C6": {"outcome": "needs-human", "kind": "wrong"}}
    out = v.compare(verdicts, path)
    for part in ("6 flagged citation(s) read again", "Nothing more to find                         1              1               0",
                 "The tree needs correcting                    0              0               1",
                 "(no reading)                                 0              1               0",
                 "LOOK AT THESE FIRST. The reading found something wrong, and the checker now passes them (1):\n  C3  the reading: an open question — Find the baptism.",
                 "Still flagged, though the reading found nothing more to find (1):\n  C2  consistent — aged 30; the tree makes her 41",
                 "Still flagged, and of another kind than the reading says (1):\n  C4  the reading: a detail to correct; the checker: an open question — Two pages.",
                 "With a reading and not read again (1): C9"):
        has(out, part)
    has(v.compare({}, path), "no verdict files"); has(v.compare(verdicts, path + ".none"), "cannot be read")


TESTS = [fn for name, fn in list(globals().items()) if name.startswith("test_")]

if __name__ == "__main__":
    want = sys.argv[1:]
    failed = ran = 0
    with tempfile.TemporaryDirectory() as tmp:
        for i, fn in enumerate(TESTS):
            if want and not any(x in fn.__name__ for x in want):
                continue
            ran += 1
            try:
                fn(os.path.join(tmp, f"t{i}"))
                print(f"ok    {fn.__name__}")
            except Exception:
                failed += 1
                print(f"FAIL  {fn.__name__}")
                traceback.print_exc()
    print(f"\n{ran - failed} passed, {failed} failed (checker {v.VERSION})")
    sys.exit(1 if failed else 0)
