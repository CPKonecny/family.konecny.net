#!/usr/bin/env python3
"""
validator.py — the second AI agent of the operating model (§7): checks each citation
against the claims it is attached to and says whether the record supports them.

Runs on the server next to gramps_export.py. Reads the tree through the loopback API,
fetches the record image through the API's thumbnail endpoint, asks a Claude model
(a different model family from Karel's, as the operating model requires), and writes
one verdict file per citation. With --apply it also swaps the review tags in Gramps:

    supports / consistent, no flags  ->  ai-validated
    anything else                    ->  needs-human
and attaches its reasoning to the citation as a Research note, adds the Tier attribute
when the citation has none, and tags everything it touched agent-validator.

    python3 validator.py --dry-run                      # queue, order, cost estimate; no model calls
    python3 validator.py --limit 20                     # verdict files only (read-only account is enough)
    python3 validator.py --limit 20 --apply             # + tags, notes, tiers in Gramps (Editor account)
    python3 validator.py --all --apply                  # the whole queue

The day in a note (0.6.1). A check is stamped with the server's own time; before, with Greenwich's, so
that a check made in the evening carried the next day's date in its note.

What it is told (0.6.0). Beside the claims and the record, the model is given what the tree already
holds about the people in the claims: their other names (a married name above all), parents, spouses
and children, and their own dated events. A difference that is ordinary for the kind of record, such
as a woman under her married name, a census age within three years or a stamped page number, goes
under "ordinary" and does not flag. A flag carries its kind and one or two sentences on what would
settle it, and the site prints those under the fact. Living and private people are never described
to the model, and its own earlier notes are not shown to it.

A flag is never taken off here. Reading a flagged citation again can only end in a proposal:

    python3 validator.py --flagged --all                # read again what the checker itself flagged; writes
                                                        # verdict files to <out>/recheck and nothing to Gramps,
                                                        # then says how they sit with content/research/flags.json
    python3 validator.py --compare                      # that comparison again (no login, no model)
    python3 validator.py --flagged --reapply --apply    # for those that now pass: the new note on the citation,
                                                        # and a review proposal in the applier's inbox, which
                                                        # waits for Chris (apply_proposals.py --held)

Credentials: --user / GRAMPS_USER + prompt, GRAMPS_PASSWORD or --password-file;
model key: ANTHROPIC_API_KEY or --key-file (chmod 600). Standard library only.
"""
from __future__ import annotations

import argparse
import base64
import collections
import datetime as dt
import getpass
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gramps_export import (Api, ApiError, TABLES, date_obj, name_of, plain_text, tag_names, typestr)  # noqa: E402

VERSION = "0.6.1"
DONE_TAGS = {"reviewed", "ai-validated", "needs-human"}
QUEUE_TAGS = {"unreviewed", "agent-proposed"}
VERDICTS = ("supports", "consistent", "partial", "contradicts", "unreadable", "irrelevant")
TIERS = ("record", "index", "compiled", "tree", "oral", "ai-draft")
TIER_CAP = {"record": 4, "compiled": 3, "index": 2, "oral": 2, "tree": 1, "ai-draft": 0}   # as the applier: the most each tier may claim
API_URL = "https://api.anthropic.com/v1"
# approximate list prices per million tokens, for the running estimate only
# (platform.claude.com/docs/en/about-claude/pricing, read 26 Dec 2026: Sonnet 5.6 $2 / $10, Opus 5.6 $4 / $20, Haiku 5.5 $0.10 / $0.50)
PRICES = {"sonnet": (2.0, 10.0), "haiku": (0.1, 0.5), "opus": (4.0, 20.0), "fable": (8.0, 40.0)}
DEFAULT_MODEL = "claude-sonnet-5-6"
OUT_TOKENS = 1500           # what one answer costs in output tokens, thinking included: for the estimate only
# what a flag is about, as site/flags.py sorts them ("ok" is never the checker's to give: it means no flag)
KINDS = ("open", "fix", "wrong", "part", "detail")
KIND_LABEL = {"ok": "Nothing more to find", "open": "An open question", "fix": "The tree needs correcting",
              "wrong": "The wrong record is attached", "part": "The source covers only part", "detail": "A detail to correct"}
KIND_BY_VERDICT = {"contradicts": "open", "irrelevant": "wrong", "unreadable": "wrong", "partial": "part"}
NOTE_HEAD = re.compile(r"^Validator \((?P<model>[^,)]*),\s*(?P<when>\d{4}-\d{2}-\d{2})\):\s*(?P<verdict>[a-z-]+)\b")
OWN_NOTE = re.compile(r"^\s*(Validator \(|Flag closed \()")     # the checker's own notes, and the notes that close its flags
NOT_A_LIFE_EVENT = re.compile(r"(?i)research|note|^_")           # event types that say nothing about a life
REVIEWS_PER_FILE = 40       # a review proposal of this many citations is still one Chris can read through
PROPOSALS = os.environ.get("PROPOSALS_DIR", "/mnt/bulk8/Archive/Backup/family-history/proposals")
HERE = os.path.dirname(os.path.abspath(__file__))
READINGS = os.path.join(HERE, "..", "content", "research", "flags.json")
# citations whose record image is hard to read — old Czech/German/Latin script — go to the stronger model when --model-hard is set
HARD_SOURCE = re.compile(r"parish|register|matri[kc]|acta publica|porta fontium|kirchenbuch|pfarr|passenger|manifest|"
                         r"hamburg|naturalization record|petition|declaration of intention|drouin", re.I)

SYSTEM = """You are a careful genealogical evidence checker for a family research database.
You receive ONE citation: the source, the citation detail, any transcription or research notes, and
where available an image of the record. You also receive the claim(s) in the database that the citation
is attached to, and what the database already holds about the people in those claims. Decide whether
the record supports each claim.

How to read
- Read what the record actually says. Do not assume facts that are not in the evidence.
- The PEOPLE section is what the tree already holds: other names, parents, spouses, children and each
  person's own dated events. Use it to recognise the person in the record and to tell an ordinary
  difference from a real one. It is not evidence: a claim is supported only by the record.
- If the image does not show the relevant entry, or cannot be read, say so rather than guessing.
- Index entries (no image) can at most be "consistent" unless they state the claim explicitly.
- A record that supports part of a claim and is silent on the rest (a census age for a birth date, a
  nickname for a full name, a residence given in a relative's obituary) is "consistent", with the gap
  under "limits", not under "flags".

Ordinary differences. These are NOT flags. List each one you meet under "ordinary".
- A name in another form. Czech, German, Latin and English forms of one name (Konečný / Konecny,
  Taubr / Tauber / Taubrová, Jan / Johann / John, Františka / Frances / Fannie); another spelling, a
  clerk's spelling by ear, an initial, a middle name used as the first, a familiar form (Mayme for
  Mary, Frank for František).
- A woman under her husband's surname, or under her birth surname, when PEOPLE shows that name or that
  husband. The same goes for any other name PEOPLE lists for the person.
- An age, or a year of birth worked out from an age, within three years of the tree's. Work the age out
  from the date of the record itself (the census day, the sailing date, the date of death), not from the
  year of the claim. Census, passenger-list, death-index and gravestone ages are often a year or two out.
- A page, sheet or line number that differs from the citation detail while the entry is the one cited:
  the stamped and the handwritten number on one page differ.
- An older or a wider name for the same place: Schittna for Štítná nad Vláří, a hamlet given as its
  parish (Svatý Štěpán is a hamlet of Bylnice), Bohemia or Austria for anywhere in the Czech lands,
  Moravia included. A "last residence" or a "nationality" that is not the birthplace, when PEOPLE shows
  that the person lived there or the claim is not about where they were born.
- A slip inside the record itself (it contradicts itself on a point), when the rest of it fits the claim
  and the point is not the one claimed.

Flags. ONLY real problems. Each flag says what the record says and what the tree says.
- The record states a date, a place, a parent, a spouse or a name that differs from the claim and is
  not one of the ordinary differences above. An age more than three years out is a flag. A stated date
  of birth, marriage or death that differs from the tree's, even by a day, is a flag.
- There is a concrete reason to doubt that the record is about this person: other parents, another
  spouse, a place or a date that cannot be theirs.
- The image or the entry is not the one the citation describes.
- The citation is attached to a claim that the record says nothing about at all (a census attached to
  a death): the verdict is then "partial", and the flag names that claim.
- The citation detail, the transcription or a note misstates what the image shows.
When you cannot tell whether a difference is ordinary, flag it.

Answer with JSON only, no prose around it, with exactly these keys:
  "verdict": one of "supports" (the record states the claim), "consistent" (nothing contradicts it but
             the evidence does not fully state it), "partial" (some claims supported, others not),
             "contradicts", "unreadable", "irrelevant" (the record is not about this person)
  "match_points": list of at most six short strings: what in the record matches the claim
  "ordinary": list of short strings: each ordinary difference met, with what the record says and what
              the tree says. Empty list if none.
  "flags": list of short strings: ONLY real problems, as defined above. Empty list if none. Do NOT put
           ordinary differences or limitations here.
  "limits": list of short strings: what this evidence cannot show (no image, index only, compiled
            source, a census gives an age not a date). These are normal and expected.
  "kind": null when "flags" is empty and the verdict is "supports" or "consistent". Otherwise the ONE of
          these that fits best:
          "open"   two records disagree, or nothing ties the record to this person, or a word needs a
                   second reading
          "fix"    the record in hand shows that the tree is wrong on a point
          "wrong"  the image or the entry is not the one cited, cannot be read, or is about someone else
          "part"   nothing is wrong with the record, and it is attached to a claim it says nothing about
          "detail" the fact stands; the citation detail, the transcription or a note differs from the image
  "settle": null when "kind" is null. Otherwise one or two plain sentences that a family member can
            follow: what is wrong, and what would put it right. Name the record that would settle it, or
            the correction to make. No database IDs, and no person who may be living.
  "tier": one of "record" (an image of an original record is present and readable), "index"
          (index entry or abstract without the image), "compiled" (published genealogy, Find a Grave
          memorial, family history), "tree" (member tree, hint, reunion book), "oral", "ai-draft"
  "confidence": integer 0-4 (4 = original record read, matches on name, date and place;
                3 = matches on most points; 2 = consistent but thin; 1 = weak; 0 = no support)
  "note": two to four sentences of reasoning that a person could check against the record
"""


# --------------------------------------------------------------------------- #
# model client (Anthropic Messages API, stdlib only)
# --------------------------------------------------------------------------- #
class Model:
    def __init__(self, key: str, model: str, timeout: int = 180):
        self.key, self.model, self.timeout = key, model, timeout
        self.in_tokens = self.out_tokens = self.calls = 0

    def _headers(self):
        return {"x-api-key": self.key, "anthropic-version": "2023-06-01", "content-type": "application/json"}

    def resolve_model(self) -> str:
        """Use the requested model if the API lists it; otherwise the newest Sonnet it does list."""
        try:
            req = urllib.request.Request(f"{API_URL}/models?limit=100", headers=self._headers())
            with urllib.request.urlopen(req, timeout=30) as r:
                ids = [m["id"] for m in json.loads(r.read().decode()).get("data", [])]
        except (urllib.error.URLError, ValueError, KeyError):
            return self.model
        if self.model in ids:
            return self.model
        sonnets = sorted((i for i in ids if "sonnet" in i), reverse=True)
        if sonnets:
            print(f"model {self.model} not available; using {sonnets[0]}", file=sys.stderr)
            self.model = sonnets[0]
        return self.model

    def ask(self, text: str, images: list[tuple[str, bytes]]) -> dict:
        content = []
        for media_type, data in images:
            content.append({"type": "image", "source": {"type": "base64", "media_type": media_type,
                                                        "data": base64.b64encode(data).decode()}})
        content.append({"type": "text", "text": text})
        body = {"model": self.model, "max_tokens": 8000, "system": SYSTEM,       # room for the model's own thinking before the answer
                "messages": [{"role": "user", "content": content}]}
        req = urllib.request.Request(f"{API_URL}/messages", data=json.dumps(body).encode(), headers=self._headers())
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    out = json.loads(r.read().decode())
                break
            except urllib.error.HTTPError as e:
                if e.code in (429, 500, 502, 503, 529) and attempt < 3:
                    time.sleep(8 * (attempt + 1))
                    continue
                raise ApiError(f"model API: HTTP {e.code} {e.read()[:300]!r}") from None
        self.calls += 1
        usage = out.get("usage", {})
        self.in_tokens += usage.get("input_tokens", 0)
        self.out_tokens += usage.get("output_tokens", 0)
        raw = "".join(c.get("text", "") for c in out.get("content", []) if c.get("type") == "text")
        answer = parse_json(raw)
        if answer is None:                                # cut short, or prose: no verdict, so that the next run asks again
            raise ApiError("model gave no usable JSON" + (" (the answer was cut short)" if out.get("stop_reason") == "max_tokens" else "")
                           + f": {' '.join(raw.split())[:160]!r}")
        return answer

    def cost(self) -> float | None:
        for k, (pi, po) in PRICES.items():
            if k in self.model:
                return self.in_tokens / 1e6 * pi + self.out_tokens / 1e6 * po
        return None

    @staticmethod
    def price_per_m(model_id: str) -> tuple[float, float] | None:
        for k, v in PRICES.items():
            if k in model_id:
                return v
        return None


def sniff_image(data: bytes) -> str | None:
    """media type from the bytes; None for anything the model API does not take (PDF, TIFF, HTML errors)"""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def parse_json(raw: str) -> dict | None:
    """The model's answer as a dict, or None when it is not one JSON object."""
    s = raw.strip()
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s)
    try:
        out = json.loads(s)
    except ValueError:
        m = re.search(r"\{.*\}", s, re.S)
        try:
            out = json.loads(m.group(0)) if m else None
        except ValueError:
            out = None
    return out if isinstance(out, dict) else None


def texts(x) -> list[str]:
    """Short strings, whatever the model gave: a list, one string, or nothing."""
    if isinstance(x, str):
        x = [x]
    return [" ".join(str(s).split()) for s in x if str(s).strip()] if isinstance(x, list) else []


def judge(v: dict) -> dict:
    """The model's answer with every field of the kind it should be, and what follows from it:
    supports or consistent with no flag -> ai-validated; unreadable with no flag -> unchanged (nothing was
    learned); anything else -> needs-human, with its kind and what would settle it."""
    verdict = v.get("verdict") if v.get("verdict") in VERDICTS else "unreadable"
    flags = texts(v.get("flags"))
    try:
        conf = max(0, min(4, int(v.get("confidence", 0))))
    except (TypeError, ValueError):
        conf = 0
    if verdict in ("supports", "consistent") and not flags:
        outcome = "ai-validated"
    elif verdict == "unreadable" and not flags:
        outcome = "unchanged"
    else:
        outcome = "needs-human"
    kind = settle = None
    if outcome == "needs-human":
        kind = v.get("kind") if v.get("kind") in KINDS else KIND_BY_VERDICT.get(verdict)
        settle = " ".join(str(v.get("settle") or "").split()) or None
    return {"verdict": verdict, "match_points": texts(v.get("match_points")), "ordinary": texts(v.get("ordinary")),
            "flags": flags, "limits": texts(v.get("limits")), "kind": kind, "settle": settle,
            "tier_suggested": v.get("tier") if v.get("tier") in TIERS else None, "confidence_suggested": conf,
            "note": " ".join(str(v.get("note") or "").split()), "outcome": outcome}


def note_text(rec: dict) -> str:
    """The checker's note on a citation, as it is kept in Gramps and shown on the site. The site reads the first
    line, and the lines Flags, Kind and To settle (site/flags.py)."""
    lines = [f"Validator ({rec['model']}, {rec['checked'][:10]}): {rec['verdict']}, confidence {rec['confidence_suggested']}/4"
             + (f", tier {rec['tier_suggested']}" if rec.get("tier_suggested") else "") + "."]
    if rec.get("note"):
        lines.append(rec["note"])
    for label, key in (("Matches", "match_points"), ("Ordinary", "ordinary"), ("Flags", "flags"), ("Limits", "limits")):
        if rec.get(key):
            lines.append(f"{label}: " + "; ".join(rec[key]))
    if rec.get("kind"):
        lines.append(f"Kind: {rec['kind']}")
    if rec.get("settle"):
        lines.append(f"To settle: {rec['settle']}")
    return "\n".join(lines)


def last_note(note_texts) -> dict | None:
    """The checker's latest note among a citation's notes: {when, verdict, clean}. clean: it had no flag and
    found that the record supports the claim or is consistent with it."""
    best = None
    for t in note_texts:
        t = (t or "").lstrip()
        m = NOTE_HEAD.match(t)
        if m and (best is None or m["when"] >= best["when"]):
            best = {"when": m["when"], "verdict": m["verdict"],
                    "clean": m["verdict"] in ("supports", "consistent") and not any(ln.startswith("Flags:") for ln in t.splitlines())}
    return best


class MockModel(Model):
    def __init__(self):
        super().__init__("none", "mock")

    def resolve_model(self):
        return "mock"

    def ask(self, text, images):
        self.calls += 1
        return {"verdict": "consistent", "match_points": ["mock run"], "ordinary": [], "flags": [], "limits": [], "kind": None,
                "settle": None, "tier": "index" if not images else "record", "confidence": 2,
                "note": "Mock verdict: no model was called."}


# --------------------------------------------------------------------------- #
# tree access
# --------------------------------------------------------------------------- #
class Tree:
    def __init__(self, api: Api, progress):
        self.api = api
        self.data = {}
        for table in TABLES:
            progress(f"fetching {table} …")
            self.data[table] = list(api.paged(table))
        self.people = {o["handle"]: o for o in self.data["people"]}
        self.families = {o["handle"]: o for o in self.data["families"]}
        self.events = {o["handle"]: o for o in self.data["events"]}
        self.places = {o["handle"]: o for o in self.data["places"]}
        self.citations = {o["handle"]: o for o in self.data["citations"]}
        self.sources = {o["handle"]: o for o in self.data["sources"]}
        self.notes = {o["handle"]: o for o in self.data["notes"]}
        self.media = {o["handle"]: o for o in self.data["media"]}
        self.tags = {o["handle"]: o["name"] for o in self.data["tags"]}
        self.tag_handle = {o["name"]: o["handle"] for o in self.data["tags"]}
        # who cites what
        self.owners = collections.defaultdict(list)   # citation handle -> [(kind, handle, extra)]
        for h, e in self.events.items():
            for c in e.get("citation_list", []):
                self.owners[c].append(("event", h, None))
        for h, p in self.people.items():
            for c in p.get("citation_list", []):
                self.owners[c].append(("person", h, None))
            for c in (p.get("primary_name") or {}).get("citation_list", []):
                self.owners[c].append(("name", h, None))
            for ref in p.get("event_ref_list", []):
                for c in ref.get("citation_list", []):
                    self.owners[c].append(("event", ref["ref"], h))
        for h, f in self.families.items():
            for c in f.get("citation_list", []):
                self.owners[c].append(("family", h, None))
            for ref in f.get("event_ref_list", []):
                for c in ref.get("citation_list", []):
                    self.owners[c].append(("event", ref["ref"], None))
        # event -> participants
        self.participants = collections.defaultdict(list)
        for h, p in self.people.items():
            for ref in p.get("event_ref_list", []):
                self.participants[ref["ref"]].append((h, typestr(ref.get("role")) or "Primary"))
        self.event_family = {}
        for h, f in self.families.items():
            for ref in f.get("event_ref_list", []):
                self.event_family[ref["ref"]] = h

    def tags_of(self, obj) -> list[str]:
        return tag_names(obj, self.tags)

    def pname(self, h) -> str:
        p = self.people.get(h)
        if not p:
            return "?"
        n = name_of(p)["display"]
        b = self.year_of(p, ("Birth", "Baptism", "Christening"))
        d = self.year_of(p, ("Death", "Burial", "Cremation"))
        span = f"{b or '?'}–{d or '?'}" if (b or d) else ""
        return f"{n} ({span})" if span else n

    def year_of(self, p, types):
        for ref in p.get("event_ref_list", []):
            e = self.events.get(ref["ref"])
            if e and typestr(e.get("type")) in types and typestr(ref.get("role")) == "Primary":
                d = date_obj(e.get("date"))
                if d and d.get("year"):
                    return d["year"]
        return None

    def place_text(self, h) -> str:
        pl = self.places.get(h)
        if not pl:
            return ""
        parts = []
        seen = set()
        while pl and pl["handle"] not in seen and len(parts) < 8:
            seen.add(pl["handle"])
            parts.append((pl.get("name") or {}).get("value") or pl.get("title") or "")
            refs = pl.get("placeref_list") or []
            pl = self.places.get(refs[0]["ref"]) if refs else None
        return ", ".join(x for x in parts if x)

    def ancestors(self, root_handle: str) -> dict:
        depth, queue = {root_handle: 0}, collections.deque([root_handle])
        while queue:
            cur = queue.popleft()
            for fid in self.people.get(cur, {}).get("parent_family_list", []):
                f = self.families.get(fid) or {}
                for key in ("father_handle", "mother_handle"):
                    par = f.get(key)
                    if par and par in self.people and par not in depth:
                        depth[par] = depth[cur] + 1
                        queue.append(par)
        return depth

    # ---- claims ---------------------------------------------------------- #
    def claims_for(self, ch: str) -> list[dict]:
        out, seen = [], set()
        for kind, h, extra in self.owners.get(ch, []):
            key = (kind, h)
            if key in seen:
                continue
            seen.add(key)
            if kind == "event":
                e = self.events.get(h)
                if not e:
                    continue
                d = date_obj(e.get("date"))
                who = [ph for ph, role in self.participants.get(h, []) if role == "Primary"]
                fam = self.event_family.get(h)
                if fam:
                    f = self.families[fam]
                    who = [x for x in (f.get("father_handle"), f.get("mother_handle")) if x] + who
                text = f"{typestr(e.get('type'))} — " + "; ".join(self.pname(x) for x in dict.fromkeys(who)) \
                    + (f" — date: {d['text']}" if d and d.get("text") else " — date: none recorded") \
                    + (f" — place: {self.place_text(e['place'])}" if e.get("place") else "") \
                    + (f" — note: {e['description']}" if e.get("description") else "")
                out.append({"kind": "event", "id": e.get("gramps_id"), "handle": h, "people": [self.people[x].get("gramps_id") for x in who if x in self.people],
                            "who": [x for x in dict.fromkeys(who) if x in self.people], "text": text})
            elif kind in ("person", "name"):
                p = self.people.get(h)
                if p:
                    label = "This record is about" if kind == "person" else "The name of"
                    out.append({"kind": kind, "id": p.get("gramps_id"), "handle": h, "people": [p.get("gramps_id")], "who": [h],
                                "text": f"{label} {self.pname(h)}"})
            elif kind == "family":
                f = self.families.get(h)
                if f:
                    who = [x for x in (f.get("father_handle"), f.get("mother_handle")) if x]
                    out.append({"kind": "family", "id": f.get("gramps_id"), "handle": h, "people": [self.people[x].get("gramps_id") for x in who if x in self.people],
                                "who": [x for x in who if x in self.people], "text": "The family of " + " and ".join(self.pname(x) for x in who)})
        return out

    # ---- what the tree already holds about the people in the claims ----- #
    def other_names(self, p: dict) -> list[str]:
        """The names a person goes by besides the main one: married name, also known as, call name, nickname."""
        main = name_of(p)
        out = []
        for n in p.get("alternate_names") or []:
            if n.get("private"):
                continue
            d = name_of({"primary_name": n, "gramps_id": p.get("gramps_id")})
            kind = (typestr(n.get("type")) or "").lower()
            if d["display"] and d["display"] != "(unnamed)" and d["display"] != main["display"]:
                out.append(d["display"] + (f" ({kind})" if kind and kind != "birth name" else ""))
        out += [f"{word} {main[k]}" for k, word in (("call", "called"), ("nick", "known as")) if main.get(k)]
        return list(dict.fromkeys(out))

    def life(self, p: dict, limit: int = 30) -> list[str]:
        """A person's own dated events, oldest first: "Immigration 14 May 1913, New York". Private events are left out."""
        rows = []
        for ref in p.get("event_ref_list", []):
            e = self.events.get(ref["ref"])
            etype = typestr((e or {}).get("type"))
            if not e or e.get("private") or ref.get("private") or typestr(ref.get("role")) not in ("", "Primary") \
                    or NOT_A_LIFE_EVENT.search(etype):
                continue
            d = date_obj(e.get("date"))
            when = d["text"] if d and d.get("text") else ""
            where = self.place_text(e["place"]) if e.get("place") else ""
            if when or where:
                rows.append(((d or {}).get("sort") or 0, " ".join(x for x in (etype, when) if x) + (f", {where}" if where else "")))
        rows.sort(key=lambda r: r[0])
        return [t for _s, t in rows[:limit]]

    def kin(self, p: dict, withheld: set) -> list[str]:
        """Parents, and each spouse with the children: names and years only. A living or private relative is
        counted and not named; a private family is left out."""
        def named(handles):
            shown = [self.pname(h) for h in handles if h in self.people and h not in withheld]
            hidden = sum(1 for h in handles if h in self.people and h in withheld)
            if hidden:
                shown.append(f"{hidden} living or private (not named here)")
            return shown
        lines = []
        for fh in p.get("parent_family_list", []):
            f = self.families.get(fh) or {}
            par = named([x for x in (f.get("father_handle"), f.get("mother_handle")) if x])
            if par and not f.get("private"):
                lines.append("Parents: " + " and ".join(par))
        for fh in p.get("family_list", []):
            f = self.families.get(fh) or {}
            if not f or f.get("private"):
                continue
            spouse = named([x for x in (f.get("father_handle"), f.get("mother_handle")) if x and x != p.get("handle")])
            wed = ""
            for ref in f.get("event_ref_list", []):
                e = self.events.get(ref["ref"])
                d = date_obj(e.get("date")) if e and typestr(e.get("type")) == "Marriage" and not e.get("private") else None
                if d and d.get("text"):
                    wed = f", married {d['text']}"
                    break
            kids = named([c["ref"] for c in f.get("child_ref_list", [])])
            if spouse or kids:
                lines.append("Spouse: " + (" and ".join(spouse) or "not in the tree") + wed + ("; children: " + ", ".join(kids) if kids else ""))
        return lines

    def context(self, claims: list, withheld: set) -> str:
        """What the tree holds about the people the claims name, for the model to recognise them by. Someone who
        is living or private gets their name and nothing more."""
        out = []
        for h in dict.fromkeys(x for cl in claims for x in cl.get("who") or []):
            p = self.people.get(h)
            if not p:
                continue
            if h in withheld:
                out.append(f"- {name_of(p)['display']}: living or private; nothing more is given here.")
                continue
            sex = {0: "female", 1: "male"}.get(p.get("gender"))
            out.append(f"- {self.pname(h)}" + (f", {sex}" if sex else ""))
            names = self.other_names(p)
            if names:
                out.append("  Other names in the tree: " + "; ".join(names))
            out += ["  " + line for line in self.kin(p, withheld)]
            life = self.life(p)
            if life:
                out.append("  In the tree: " + "; ".join(life))
        return "\n".join(out)

    def note_texts(self, c: dict) -> list[str]:
        return [plain_text(self.notes[nh].get("text")) for nh in c.get("note_list") or [] if nh in self.notes]

    def evidence_text(self, c: dict) -> str:
        src = self.sources.get(c.get("source_handle")) or {}
        lines = [f"Source: {re.sub(r'</?i>', '', src.get('title') or '', flags=re.I).strip(' ,')}"]
        if src.get("author"):
            lines.append(f"Author: {src['author']}")
        if src.get("pubinfo"):
            lines.append(f"Publication: {src['pubinfo']}")
        if c.get("page"):
            lines.append(f"Citation detail: {c['page']}")
        d = date_obj(c.get("date"))
        if d and d.get("text"):
            lines.append(f"Citation date: {d['text']}")
        for a in c.get("attribute_list") or []:
            lines.append(f"Attribute {typestr(a.get('type'))}: {a.get('value')}")
        for nh in c.get("note_list") or []:
            n = self.notes.get(nh)
            if n and not n.get("private") and not OWN_NOTE.match(plain_text(n.get("text"))):   # never its own earlier verdict
                lines.append(f"Note ({typestr(n.get('type'))}): {plain_text(n.get('text'))[:3000]}")
        return "\n".join(lines)


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--api", default=os.environ.get("GRAMPS_API", "http://127.0.0.1:5055/api"))
    ap.add_argument("--user", default=os.environ.get("GRAMPS_USER"))
    ap.add_argument("--password-file")
    ap.add_argument("--key-file", default=os.path.expanduser("~/.config/family-site/anthropic.key"))
    ap.add_argument("--model", default=DEFAULT_MODEL, help=f"default {DEFAULT_MODEL}; if the API does not list it, the newest Sonnet it does")
    ap.add_argument("--model-hard", default=None, help="stronger model for citations with a register/manifest image, e.g. an Opus model (default: same as --model)")
    ap.add_argument("--out", default=None, help="verdict files (default ~/gramps-tools/validation); --flagged and --compare use its recheck/ folder")
    ap.add_argument("--config", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "site", "config.json"),
                    help="site config, for root_person (direct lines first)")
    ap.add_argument("--dry-run", action="store_true", help="show the queue and estimate; call no model")
    ap.add_argument("--limit", type=int, default=25, help="citations per run (default 25)")
    ap.add_argument("--all", action="store_true", help="no limit")
    ap.add_argument("--only-direct", action="store_true", help="only citations on the direct lines")
    ap.add_argument("--ids", help="comma-separated citation Gramps IDs to check (ignores the queue order)")
    ap.add_argument("--redo", action="store_true", help="re-check citations that already have a verdict file")
    ap.add_argument("--apply", action="store_true", help="write tags, notes and tiers to Gramps (needs an Editor account)")
    ap.add_argument("--max-images", type=int, default=2)
    ap.add_argument("--image-px", type=int, default=2200, help="longest side of the image sent to the model")
    ap.add_argument("--mock", action="store_true", help="no model: fake verdicts (to test the pipeline)")
    ap.add_argument("--include-living", action="store_true", help="also check citations about living people (off: they never reach the site)")
    ap.add_argument("--include-bare", action="store_true",
                    help="also check citations with no image and no transcription (off: there is nothing to check them against)")
    ap.add_argument("--overrides", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "overrides.json"))
    ap.add_argument("--reapply", action="store_true",
                    help="write verdicts whose apply failed (verdict file says applied: false) — no model calls")
    ap.add_argument("--revert", help="comma-separated citation IDs: put them (and their facts) back to 'unreviewed'")
    ap.add_argument("--flagged", action="store_true",
                    help="read again the citations the checker itself flagged; verdict files go to <out>/recheck, and nothing is "
                         "written to Gramps until --flagged --reapply --apply")
    ap.add_argument("--compare", nargs="?", const=READINGS, default=None, metavar="FLAGS_JSON",
                    help="say how the verdict files of the last --flagged run sit with the readings in content/research/flags.json "
                         "(no login, no model), and stop")
    ap.add_argument("--proposals", default=PROPOSALS, help="the applier's proposals folder: review proposals go to its inbox/")
    ap.add_argument("--max-age", type=int, default=110)
    args = ap.parse_args(argv)
    base_out = args.out or os.path.expanduser("~/gramps-tools/validation")
    args.out = os.path.join(base_out, "recheck") if (args.flagged or args.compare) else base_out   # a re-read never mixes with first verdicts
    if args.flagged and (args.ids or args.revert):
        ap.error("--flagged chooses its own citations: leave out --ids and --revert")
    if args.flagged and args.apply and not args.reapply:
        ap.error("--flagged reads first and writes afterwards: run it without --apply, look at what it says, "
                 "then run --flagged --reapply --apply")

    def progress(msg):
        print(msg, file=sys.stderr, flush=True)

    if args.compare:
        print(compare(load_verdicts(args.out), args.compare))
        return 0

    # model
    if args.mock:
        model = MockModel()
    elif not args.dry_run and not args.revert and not args.reapply:
        key = os.environ.get("ANTHROPIC_API_KEY")
        if not key and os.path.exists(args.key_file):
            with open(args.key_file, encoding="utf-8") as f:
                key = f.read().strip()
        if not key:
            print(f"ERROR: no model key — set ANTHROPIC_API_KEY or put the key in {args.key_file} (chmod 600)", file=sys.stderr)
            return 2
        model = Model(key, args.model)
        model.resolve_model()
        hard_model = Model(key, args.model_hard) if args.model_hard else None
        if hard_model:
            hard_model.resolve_model()
    else:
        model = None
        hard_model = None
    if args.mock:
        hard_model = None

    # gramps
    user = args.user or input("Gramps user: ")
    if args.password_file:
        with open(args.password_file, encoding="utf-8") as f:
            password = f.read().strip()
    else:
        password = os.environ.get("GRAMPS_PASSWORD") or getpass.getpass("Gramps password: ")
    api = Api(args.api)
    try:
        api.login(user, password)
        tree = Tree(api, progress)
    except ApiError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2

    # direct lines
    root = None
    try:
        with open(args.config, encoding="utf-8") as f:
            cfg = json.load(f)
        rp = str(cfg.get("root_person", ""))
        if rp.startswith("name:"):
            root = next((h for h, p in tree.people.items() if name_of(p)["display"].lower() == rp[5:].lower()), None)
        elif rp.startswith("ancestry:"):
            root = next((h for h, p in tree.people.items() if any(typestr(a.get("type")) == "Ancestry ID" and a.get("value") == rp[9:]
                                                                   for a in p.get("attribute_list") or [])), None)
        else:
            root = next((h for h, p in tree.people.items() if p.get("gramps_id") == rp), None)
    except (OSError, ValueError):
        pass
    depth = tree.ancestors(root) if root else {}
    direct_people = set(depth)
    direct_families = {h for h, f in tree.families.items()
                       if f.get("father_handle") in direct_people or f.get("mother_handle") in direct_people}

    def is_direct(ch) -> tuple[bool, int]:
        best = None
        for kind, h, extra in tree.owners.get(ch, []):
            if kind == "event":
                people = [ph for ph, _r in tree.participants.get(h, [])]
                if tree.event_family.get(h) in direct_families:
                    people += [x for x in (tree.families[tree.event_family[h]].get("father_handle"), tree.families[tree.event_family[h]].get("mother_handle")) if x]
            elif kind == "family":
                f = tree.families.get(h) or {}
                people = [x for x in (f.get("father_handle"), f.get("mother_handle")) if x]
            else:
                people = [h]
            for ph in people:
                if ph in depth and (best is None or depth[ph] < best):
                    best = depth[ph]
        return (best is not None, best if best is not None else 999)

    def is_hard(c: dict) -> bool:
        if not c.get("media_list"):
            return False
        src = tree.sources.get(c.get("source_handle")) or {}
        return bool(HARD_SOURCE.search(src.get("title") or "")) or any(
            HARD_SOURCE.search(typestr(a.get("type")) + " " + str(a.get("value"))) for a in c.get("attribute_list") or [])

    # living people (local rule + overrides.json), so their records are not sent anywhere
    ov_living, ov_dead = set(), set()
    try:
        with open(args.overrides, encoding="utf-8") as f:
            ov = json.load(f)
        ov_living = set(ov.get("living", {})) | set(ov.get("exclude", {}))
        ov_dead = set(ov.get("deceased", {}))
    except (OSError, ValueError):
        pass
    cutoff = dt.date.today().year - args.max_age

    def is_living(ph: str) -> bool:
        p = tree.people.get(ph) or {}
        gid = p.get("gramps_id")
        if gid in ov_dead:
            return False
        if gid in ov_living:
            return True
        for ref in p.get("event_ref_list", []):
            e = tree.events.get(ref["ref"])
            if e and typestr(e.get("type")) in ("Death", "Burial", "Cremation", "Probate") and typestr(ref.get("role")) == "Primary":
                return False
        b = tree.year_of(p, ("Birth", "Baptism", "Christening"))
        return b is None or b > cutoff

    def claim_people(ch: str) -> set:
        out = set()
        for kind, h, extra in tree.owners.get(ch, []):
            if kind == "event":
                out.update(ph for ph, _r in tree.participants.get(h, []))
                fam = tree.event_family.get(h)
                if fam:
                    out.update(x for x in (tree.families[fam].get("father_handle"), tree.families[fam].get("mother_handle")) if x)
            elif kind == "family":
                f = tree.families.get(h) or {}
                out.update(x for x in (f.get("father_handle"), f.get("mother_handle")) if x)
            else:
                out.add(h)
        return out

    def is_bare(c: dict) -> bool:
        return not c.get("media_list") and not c.get("note_list")

    # living people and private records: named in a claim as before, and never described to the model
    withheld = {h for h, p in tree.people.items() if p.get("private") or is_living(h)}

    # revert
    if args.revert:
        ids = [x.strip() for x in args.revert.split(",") if x.strip()]
        drop = {tree.tag_handle.get(n) for n in ("ai-validated", "needs-human", "agent-validator")} - {None}
        un = tree.tag_handle.get("unreviewed")
        n = 0
        for ch, c in tree.citations.items():
            if c.get("gramps_id") not in ids:
                continue
            for kind, h, cl in [("citations", ch, None)] + [("events" if k == "event" else "families", hh, None)
                                                           for k, hh, _x in tree.owners.get(ch, []) if k in ("event", "family")]:
                obj = api.get(f"{kind}/{h}")
                tl = [t for t in obj.get("tag_list", []) if t not in drop]
                if un and un not in tl and tree.tag_handle.get("reviewed") not in tl:
                    tl.append(un)
                if tl != obj.get("tag_list"):
                    obj["tag_list"] = tl
                    api.send("PUT", f"{kind}/{h}", obj)
            try:
                os.remove(os.path.join(args.out, f"{c.get('gramps_id')}.json"))
            except OSError:
                pass
            n += 1
        print(f"reverted {n} citations (and their facts) to unreviewed; validator notes stay on the citations")
        return 0

    # queue
    os.makedirs(args.out, exist_ok=True)
    done_files = {fn[:-5] for fn in os.listdir(args.out) if fn.endswith(".json")}
    recheck = load_verdicts(args.out) if args.flagged else {}
    its_own = set()                                         # the citations that carry the checker's own flag now
    queue = []
    skipped = collections.Counter()
    wanted = set(x.strip() for x in args.ids.split(",")) if args.ids else None
    for ch, c in tree.citations.items():
        gid = c.get("gramps_id") or ch
        if wanted is not None and gid not in wanted:
            continue
        tags = set(tree.tags_of(c))
        if args.flagged and "needs-human" not in tags:
            continue
        if c.get("private"):
            skipped["private"] += 1
            continue
        if args.flagged:                                    # its own flags only: one with no checker's note was set by hand
            if "reviewed" in tags:
                skipped["reviewed by a person"] += 1
                continue
            before = last_note(tree.note_texts(c))
            if not before:
                skipped["flagged by hand (no checker's note)"] += 1
                continue
            its_own.add(gid)
            if before["clean"]:                             # read again before, and found in order: Chris has the proposal
                skipped["passes already, and waits for Chris"] += 1
                continue
            had = recheck.get(gid) or {}
            if had and not args.redo and ((had.get("was") or {}).get("when") == before["when"]            # read, and nothing written since
                                          or (str(had.get("checked"))[:10], had.get("verdict")) == (before["when"], before["verdict"])):
                skipped["read again already (--redo reads it once more)"] += 1                          # ... or its note is that reading's
                continue
        elif wanted is None and tags & DONE_TAGS:
            skipped["already reviewed / validated / flagged"] += 1
            continue
        if not tree.owners.get(ch):
            skipped["not attached to anything"] += 1
            continue
        if not args.include_living and wanted is None:
            people = claim_people(ch)
            if people and all(is_living(ph) for ph in people):
                skipped["about living people only"] += 1
                continue
        if not args.include_bare and wanted is None and not args.flagged and is_bare(c):
            skipped["no image and no transcription (nothing to check)"] += 1
            continue
        if gid in done_files and not args.redo and wanted is None and not args.flagged:
            skipped["verdict file exists (use --redo)"] += 1
            continue
        direct, gen = is_direct(ch)
        if args.only_direct and not direct:
            skipped["not on a direct line (--only-direct)"] += 1
            continue
        queue.append((0 if direct else 1, gen, gid, ch))
    queue.sort()
    total_queue = len(queue)
    if not args.all and wanted is None:
        queue = queue[:args.limit]

    progress(f"queue: {total_queue} citations to check ({sum(1 for q in queue if q[0] == 0)} on direct lines in this run); "
             f"skipped: " + ", ".join(f"{k} {v}" for k, v in skipped.items()))
    if args.flagged and not args.dry_run and not args.reapply:
        stale = [gid for gid in recheck if gid not in its_own]       # closed, or gone, since an earlier re-read
        for gid in stale:
            os.remove(os.path.join(args.out, f"{gid}.json"))
        if stale:
            progress(f"removed {len(stale)} verdict file(s) of citations that are no longer flagged")
    if args.dry_run:
        with_img = sum(1 for _d, _g, _gid, ch in queue if tree.citations[ch].get("media_list"))
        print(f"\nDry run — would check {len(queue)} citations now ({with_img} with a record image), {total_queue} in the whole queue.")
        print("Order (direct lines first, closest generations first):")
        for _d, gen, gid, ch in queue[:60]:
            c = tree.citations[ch]
            src = tree.sources.get(c.get("source_handle")) or {}
            claims = tree.claims_for(ch)
            print(f"  {gid}  gen {gen if gen < 999 else '-'}  {'img' if c.get('media_list') else '   '}  "
                  f"{re.sub(r'</?i>', '', src.get('title') or '')[:60]} | {claims[0]['text'][:90] if claims else '(no claim)'}")
        def est(model_id, items):
            tok_in = sum((6500 if tree.citations[ch].get("media_list") else 2400) for ch in items)
            price = Model.price_per_m(model_id)
            if price is None:
                return f"{len(items)} citations on {model_id}: ~{tok_in:,} input tokens (no price on file for this model)"
            usd = tok_in / 1e6 * price[0] + len(items) * OUT_TOKENS / 1e6 * price[1]
            return f"{len(items)} citations on {model_id}: ~{usd:.2f} USD"
        chs = [ch for _d, _g, _gid, ch in queue]
        hard = [ch for ch in chs if is_hard(tree.citations[ch])]
        print(f"\nRecord images with old handwriting (registers, manifests): {len(hard)} of {len(queue)} in this run.")
        if args.model_hard:
            print("Estimate — " + est(args.model, [ch for ch in chs if ch not in set(hard)]) + "; " + est(args.model_hard, hard))
        else:
            print("Estimate — " + est(args.model, chs) + "  (add --model-hard <opus model> to send the "
                  f"{len(hard)} hard ones to a stronger model)")
        all_hard = sum(1 for _d, _g, _gid, ch in sorted(queue) if is_hard(tree.citations[ch]))
        print(f"Whole queue: {total_queue} citations, of which {all_hard if args.all else '?'} hard (run --dry-run --all for the full split).")
        return 0

    # tags needed for --apply
    needed = {}
    if args.apply:
        for name, color in (("ai-validated", "#4caf50"), ("needs-human", "#f44336"), ("agent-validator", "#9c27b0")):
            if name not in tree.tag_handle:
                try:
                    api.send("POST", "tags/", {"name": name, "color": color, "priority": 0})
                except ApiError as e:
                    print(f"ERROR: cannot create tag {name}: {e}", file=sys.stderr)
                    return 2
                tree.tag_handle = {t["name"]: t["handle"] for t in api.get("tags/")}
            needed[name] = tree.tag_handle[name]

    if args.reapply:
        return reapply(api, tree, args, needed, progress)

    # run
    results = collections.Counter()
    errors_in_a_row = 0
    flagged, passed = [], []
    t0 = time.time()
    for i, (_d, gen, gid, ch) in enumerate(queue, 1):
        c = tree.citations[ch]
        claims = tree.claims_for(ch)
        images = []
        for m in (c.get("media_list") or [])[:args.max_images]:
            med = tree.media.get(m.get("ref"))
            if not med or med.get("private"):
                continue
            try:
                data = api.get_bytes(f"media/{med['handle']}/thumbnail/{args.image_px}", {"square": "0"})
                kind = sniff_image(data)
                if not kind:                                   # thumbnail not an image: try the original file
                    first = data[:16]
                    data = api.get_bytes(f"media/{med['handle']}/file")
                    kind = sniff_image(data) if len(data) < 4_500_000 else None
                    if not kind:
                        progress(f"  {gid}: image {med.get('gramps_id')} unusable ({med.get('mime')}; thumbnail starts {first!r}, "
                                 f"file starts {data[:16]!r}, {len(data):,} bytes); skipped")
                if kind:
                    images.append((kind, data))
            except ApiError as e:
                progress(f"  {gid}: image {med.get('gramps_id')} not fetched ({e})")
        people = tree.context(claims, withheld)
        text = "CLAIMS this citation is attached to:\n" + "\n".join(f"{k + 1}. {cl['text']}" for k, cl in enumerate(claims)) \
            + ("\n\nPEOPLE in these claims, as the tree has them (to recognise them by; not evidence for the claims):\n" + people
               if people else "") \
            + "\n\nEVIDENCE:\n" + tree.evidence_text(c) \
            + (f"\n\nIMAGES: {len(images)} attached" if images else "\n\nIMAGES: none (no record image attached; judge the text only)")
        use = hard_model if (hard_model and images and is_hard(c)) else model
        try:
            v = use.ask(text, images)
            errors_in_a_row = 0
        except ApiError as e:
            errors_in_a_row += 1
            progress(f"  {gid}: model error — {e}")
            results["error"] += 1
            if errors_in_a_row >= 3:
                progress("  three errors in a row; stopping")
                break
            continue
        j = judge(v)
        verdict, outcome, conf, flags = j["verdict"], j["outcome"], j["confidence_suggested"], j["flags"]
        tier = j["tier_suggested"]
        before = last_note(tree.note_texts(c))
        rec = {
            "gramps_handle": ch, "gramps_id": gid, "object": "citation", "verdict": verdict,
            "match_points": j["match_points"], "ordinary": j["ordinary"], "flags": flags, "limits": j["limits"],
            "kind": j["kind"], "settle": j["settle"],
            "tier_suggested": tier, "tier_ok": (tier is None) or (next((a.get("value") for a in c.get("attribute_list") or [] if typestr(a.get("type")) == "Tier"), tier) == tier),
            "confidence_suggested": conf, "note": j["note"],
            "claims": [{"kind": cl["kind"], "id": cl["id"], "people": cl["people"], "text": cl["text"]} for cl in claims],
            "images_seen": len(images), "outcome": outcome, "applied": False,
            # what the citation carried when it was read: a flagged one is never unflagged here (see apply_verdict)
            "was": {"flagged": "needs-human" in tree.tags_of(c), "verdict": before["verdict"] if before else None,
                    "when": before["when"] if before else None},
            # the server's own time, with its offset: the day in a note is then the day it was written there, not
            # the day it was in Greenwich (an evening's check used to be dated the next day)
            "model": use.model, "checked": dt.datetime.now().astimezone().replace(microsecond=0).isoformat(),
        }
        results[verdict] += 1
        if outcome == "needs-human":
            flagged.append(f"{gid}: {verdict} — {'; '.join(flags) or rec['note'][:120]}")
        if args.apply and outcome != "unchanged":
            try:
                if apply_verdict(api, tree, c, claims, rec, needed) == "passes":
                    passed.append(rec)
                rec["applied"] = True
            except ApiError as e:
                progress(f"  {gid}: apply failed — {e}")
                rec["apply_error"] = str(e)
        with open(os.path.join(args.out, f"{gid}.json"), "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False, indent=1)
        progress(f"  {i}/{len(queue)} {gid} {verdict:11s} conf {conf} {'img' if images else '   '} -> "
                 + ("passes; the flag waits for Chris" if rec["was"]["flagged"] and outcome == "ai-validated" else outcome))

    print(f"\nChecked {sum(results.values())} citations in {time.time() - t0:.0f}s: "
          + ", ".join(f"{k} {n}" for k, n in results.most_common()))
    for m in [x for x in (model, hard_model) if x and x.calls]:
        cost = m.cost()
        print(f"Model {m.model}: {m.calls} calls, {m.in_tokens:,} in / {m.out_tokens:,} out tokens"
              + (f" ≈ {cost:.2f} USD" if cost is not None else " (no price on file)"))
    if flagged:
        print(f"\n{'Still flagged' if args.flagged else 'Needs a human'} ({len(flagged)}):")
        for line in flagged:
            print("  - " + line)
    if passed:
        print("\n" + propose_reviews(passed, args))
    if args.flagged:
        print(f"\nVerdict files: {args.out}  ·  nothing written to Gramps")
        if os.path.exists(READINGS):
            print("\n" + compare(load_verdicts(args.out), READINGS))
        print("\nTo write the new notes for those that now pass, and to propose closing their flags (Chris approves it in the\n"
              "applier):  python3 validator.py --flagged --reapply --apply --user <you>")
    else:
        print(f"\nVerdict files: {args.out}  ·  {'tags written to Gramps' if args.apply else 'nothing written to Gramps (add --apply)'}")
    return 0


def reapply(api: Api, tree: Tree, args, needed: dict, progress) -> int:
    """Write verdict files that were decided and never landed in Gramps: after a server error during --apply,
    or, with --flagged, after a re-read that wrote nothing on purpose. No model is called."""
    if not args.apply:
        print("ERROR: --reapply writes to Gramps; add --apply", file=sys.stderr)
        return 2
    by_id = {c.get("gramps_id"): c for c in tree.citations.values()}
    todo = []
    for path, rec in load_verdicts(args.out, with_paths=True):
        if rec.get("applied") or rec.get("outcome") == "unchanged":
            continue
        todo.append((path, rec))
    progress(f"reapply: {len(todo)} verdict files not yet in Gramps")
    ok = failed = gone = left = 0
    passed = []
    for path, rec in todo:
        c = by_id.get(rec.get("gramps_id"))
        if not c:
            gone += 1
            continue
        if args.flagged and "needs-human" not in tree.tags_of(c):
            left += 1                                   # closed since it was read: a re-read never flags it again
            continue
        try:
            if apply_verdict(api, tree, c, tree.claims_for(c["handle"]), rec, needed) == "passes":
                passed.append(rec)
        except ApiError as e:
            failed += 1
            progress(f"  {rec['gramps_id']}: still failing — {e}")
            continue
        rec["applied"] = True
        rec.pop("apply_error", None)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False, indent=1)
        ok += 1
        if ok % 25 == 0:
            progress(f"  {ok}/{len(todo)} written")
    print(f"reapplied {ok}; still failing {failed}; citation no longer in Gramps {gone}"
          + (f"; no longer flagged, left alone {left}" if left else ""))
    if passed:
        print("\n" + propose_reviews(passed, args))
    return 0 if not failed else 1


def apply_verdict(api: Api, tree: Tree, c: dict, claims: list, rec: dict, tags: dict, post_note: bool = True) -> str:
    """Write one verdict to Gramps: the review tags on the citation and its claims, the Tier when missing, and the
    reasoning as a note. Returns what became of the citation's own state:

      "tagged"    it carries the tag the verdict gives (ai-validated or needs-human)
      "reviewed"  a person has reviewed it: its tags are never touched
      "passes"    it is flagged, and this verdict has no remark. The flag STAYS: the checker never takes one off,
                  from a citation or from a fact. The note says what it now finds, and propose_reviews asks Chris.

    A note is written only when it says something new: the first verdict, another verdict than the last note's,
    or a remark come or gone. Reading a flagged citation again and finding the same leaves its note, and whatever
    was sorted from it, as they are."""
    outcome = rec["outcome"]
    clean = outcome == "ai-validated"
    review_handles = {tree.tag_handle.get(n) for n in ("unreviewed", "agent-proposed", "ai-validated", "needs-human")} - {None}
    human = tree.tag_handle.get("reviewed")
    cit = api.get(f"citations/{c['handle']}")
    was = json.dumps(cit, sort_keys=True)
    current = list(cit.get("tag_list", []))
    if human and human in current:
        state = "reviewed"
    elif clean and tags["needs-human"] in current:
        state = "passes"
    else:
        state = "tagged"
        cit["tag_list"] = [t for t in current if t not in review_handles]
        cit["tag_list"] += [t for t in (tags[outcome], tags["agent-validator"]) if t not in cit["tag_list"]]

    def retag(obj: dict) -> bool:
        """exactly one review tag per fact; never touch a human-reviewed one; needs-human on a fact is sticky
        (another citation's 'supports' must not hide a conflict): only an approved review takes it off"""
        now = list(obj.get("tag_list", []))
        if (human and human in now) or (clean and tags["needs-human"] in now):
            return False
        tl = [t for t in now if t not in review_handles]
        tl += [t for t in (tags[outcome], tags["agent-validator"]) if t not in tl]
        obj["tag_list"] = tl
        return tl != now

    # the reasoning, as a Research note on the citation
    notes = [plain_text((tree.notes.get(h) or {}).get("text")) for h in cit.get("note_list") or []]
    prev = last_note(notes)
    stamp = f"Validator ({rec['model']}, {rec['checked'][:10]})"
    new = prev is None or prev["verdict"] != rec["verdict"] or prev["clean"] != clean
    note_handle = None
    if post_note and new and not any(t.lstrip().startswith(stamp) for t in notes):
        body = {"text": {"string": note_text(rec), "tags": []}, "type": "Research", "format": 0,
                "private": False, "tag_list": [tags["agent-validator"]]}
        created = api.send("POST", "notes/", body)
        for tr in created or []:
            if tr.get("_class") == "Note" or tr.get("type") == "add" and tr.get("handle"):
                note_handle = tr.get("handle")
        if not note_handle and isinstance(created, list) and created:
            note_handle = created[0].get("handle")
        if note_handle:
            cit.setdefault("note_list", []).append(note_handle)
            tree.notes[note_handle] = {"handle": note_handle, **body}
    has_tier = any(typestr(a.get("type")) == "Tier" for a in cit.get("attribute_list") or [])
    if rec["tier_suggested"] and not has_tier and state != "passes":
        cit.setdefault("attribute_list", []).append({"type": "Tier", "value": rec["tier_suggested"], "private": False})
        if rec.get("confidence_suggested") is not None:
            # nobody had rated it (no tier: an import with Gramps' default confidence), so the validator's rating stands;
            # a citation Karel rated keeps his rating, and the validator's view of it is in the note above
            cit["confidence"] = min(int(rec["confidence_suggested"]), TIER_CAP.get(rec["tier_suggested"], 4))
    if json.dumps(cit, sort_keys=True) != was:
        api.send("PUT", f"citations/{c['handle']}", cit)
        c.update(cit)                                   # our copy, so that a later look in this run sees it as it now is
    if state == "passes":
        return state                                    # its facts wait with it
    for cl in claims:
        if cl["kind"] == "event":
            obj = api.get(f"events/{cl['handle']}")
            if retag(obj):
                api.send("PUT", f"events/{cl['handle']}", obj)
        elif cl["kind"] == "family":
            obj = api.get(f"families/{cl['handle']}")
            if retag(obj):
                api.send("PUT", f"families/{cl['handle']}", obj)
    return state


def propose_reviews(passed: list, args) -> str:
    """For flagged citations that the checker now passes: review proposals in the applier's inbox, at most
    REVIEWS_PER_FILE citations in each. They wait for Chris there; nothing is unflagged here. Returns what to say."""
    day = dt.date.today().isoformat()
    inbox = os.path.join(args.proposals, "inbox")
    where = inbox if os.path.isdir(inbox) else args.out
    paths = []
    for k in range(0, len(passed), REVIEWS_PER_FILE):
        items = []
        for rec in passed[k:k + REVIEWS_PER_FILE]:
            why = (f"Read again by the checker on {rec['checked'][:10]}: {rec['verdict']}, confidence "
                   f"{rec['confidence_suggested']}/4, and no remark left.")
            if rec.get("ordinary"):
                why += " What it met is ordinary for such a record: " + "; ".join(rec["ordinary"])
            items.append({"citation": rec["gramps_id"], "why": why[:700].rstrip(" ;") + ("" if why[:700].rstrip(" ;").endswith(".") else ".")})
        n = 1
        while os.path.exists(os.path.join(where, f"{day}-checker-review-{n:02d}.json")) or \
                any(os.path.exists(os.path.join(args.proposals, d, f"{day}-checker-review-{n:02d}.json")) for d in ("held", "applied", "rejected")):
            n += 1
        path = os.path.join(where, f"{day}-checker-review-{n:02d}.json")
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"proposal_version": 1, "agent": "validator", "action": "review",
                       "reasoning": f"The checker ({passed[0]['model']}) read these flagged records again on {day}, with the tree's "
                                    "other names, families and dates before it, and has no remark left on them.",
                       "reviews": items}, f, ensure_ascii=False, indent=1)
        os.replace(path + ".tmp", path)                 # whole, or not there: the applier may be reading the inbox
        paths.append(path)
    out = [f"{len(passed)} flagged citation(s) now pass. Their flags stay until Chris approves:"]
    out += [f"  {p}" for p in paths]
    if where == inbox:
        out.append("  see them:  python3 ~/gramps-tools/apply_proposals.py --held     approve:  ... --approve NAME")
    else:
        out.append(f"  ({inbox} is not there: copy the file(s) into the applier's inbox)")
    return "\n".join(out)


def load_verdicts(folder: str, with_paths: bool = False):
    """The verdict files of a folder: {citation id: verdict}, or [(path, verdict)] in name order."""
    found = []
    if os.path.isdir(folder):
        for fn in sorted(os.listdir(folder)):
            if not fn.endswith(".json"):
                continue
            try:
                with open(os.path.join(folder, fn), encoding="utf-8") as f:
                    rec = json.load(f)
            except (OSError, ValueError):
                continue
            if isinstance(rec, dict) and rec.get("gramps_id") and rec.get("outcome"):
                found.append((os.path.join(folder, fn), rec))
    return found if with_paths else {rec["gramps_id"]: rec for _p, rec in found}


def compare(verdicts: dict, readings_path: str) -> str:
    """How a re-read of the flagged citations sits with the readings made by hand (content/research/flags.json).
    The lines to look at first are the ones where the two disagree: a reading that found something wrong and a
    checker that now passes it, and the other way round."""
    try:
        with open(readings_path, encoding="utf-8") as f:
            raw = json.load(f)
        readings = {str(x.get("id")): x for x in raw.get("items") or [] if isinstance(x, dict)}
    except (OSError, ValueError, AttributeError):
        return f"No comparison: {readings_path} cannot be read."
    if not verdicts:
        return "No comparison: there are no verdict files of a --flagged run yet."

    def short(text, n=150):
        text = " ".join(str(text or "").split())
        return text if len(text) <= n else text[:n - 1] + "…"
    rows = collections.OrderedDict((k, collections.Counter()) for k in ("ok",) + KINDS + ("none",))
    passes_but_wrong, flagged_but_ok, other = [], [], []
    for cid in sorted(verdicts):
        rec = verdicts[cid]
        r = readings.get(cid)
        kind = r.get("kind") if r and r.get("kind") in rows else "none"
        now = {"ai-validated": "passes", "needs-human": "flagged"}.get(rec.get("outcome"), "unread")
        rows[kind][now] += 1
        if now == "passes" and kind in KINDS:
            passes_but_wrong.append(f"  {cid}  the reading: {KIND_LABEL[kind].lower()} — {short(r.get('settle'))}")
        elif now == "flagged" and kind == "ok":
            flagged_but_ok.append(f"  {cid}  {rec.get('verdict')} — {short('; '.join(rec.get('flags') or []) or rec.get('note'))}")
        elif now == "flagged" and kind in KINDS and rec.get("kind") and rec["kind"] != kind:
            other.append(f"  {cid}  the reading: {KIND_LABEL[kind].lower()}; the checker: {KIND_LABEL[rec['kind']].lower()} — {short(rec.get('settle'))}")
    out = [f"{len(verdicts)} flagged citation(s) read again, beside the readings of {raw.get('read') or '?'} by {raw.get('by') or '?'}:", "",
           f"  {'the reading says':34s}{'now passes':>12s}{'still flagged':>15s}{'could not read':>16s}"]
    for kind, n in rows.items():
        if sum(n.values()):
            label = KIND_LABEL.get(kind, "(no reading)")
            out.append(f"  {label:34s}{n['passes']:12d}{n['flagged']:15d}{n['unread']:16d}")
    if passes_but_wrong:
        out += ["", f"LOOK AT THESE FIRST. The reading found something wrong, and the checker now passes them ({len(passes_but_wrong)}):"]
        out += passes_but_wrong
        out.append("  Refuse the review proposal that names any of these, unless the tree has been corrected since the reading.")
    if flagged_but_ok:
        out += ["", f"Still flagged, though the reading found nothing more to find ({len(flagged_but_ok)}):"] + flagged_but_ok
    if other:
        out += ["", f"Still flagged, and of another kind than the reading says ({len(other)}):"] + other
    missing = sorted(set(readings) - set(verdicts))
    if missing:
        out += ["", f"With a reading and not read again ({len(missing)}): " + ", ".join(missing[:40]) + (" …" if len(missing) > 40 else "")]
    return "\n".join(out)


if __name__ == "__main__":
    sys.exit(main())
