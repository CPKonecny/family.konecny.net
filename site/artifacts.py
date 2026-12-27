#!/usr/bin/env python3
"""
artifacts.py — the family archive: every record the research holds, as one "artifact" each, and the readings
(sidecars) that researchers add to them.

    collect(site, content_dir, media_dir, …)   what /artifacts/ and /artifact/<id>/ are built from
    load_sidecars(content_dir)                 content/artifacts/<id>.json, as read
    check_sidecar(aid, data, bundle, …)        everything wrong with one sidecar, by kind of problem
    python3 site/artifacts.py                  the same check tools/check_artifacts.py runs

What an artifact is. The research database keeps a record image as a media object and what was read from it as a
Transcript note on a citation. One artifact is one record:

  * every media object with the same file (the same checksum: a census page imported for three people is one page),
    with all the citations that carry it;
  * a citation with a transcription and no image, together with the other citations of the same source and page;
  * a document a researcher commits under content/artifacts/files/ with a sidecar of its own ("A-…").

Everything shown is in the nightly bundle already, so the privacy rules are the bundle's: it holds no citation, event
or image of a living person. On top of that this module lists a person only if they are shown in full, and a sidecar
that names anyone else, by id or in its text, is left out whole (see check_sidecar).

A sidecar never changes the research database and the build never needs one: with none at all, every artifact still
has its page, with the transcription the citation page shows.

Needs only the standard library, so the check can run before the site's own requirements are installed.
"""
from __future__ import annotations

import collections
import json
import os
import re
import struct
import sys
import unicodedata

SCHEMA = "artifact-1"
ID_RE = re.compile(r"^(?:O\d{3,}|C\d{3,}|A-[a-z0-9]+(?:-[a-z0-9]+)*)$")
CERTAINTY = ("certain", "probable", "unclear")
DATE_RE = re.compile(r"^\d{4}(?:-\d{2}(?:-\d{2})?)?$")

# the kinds of record, in the order the filter shows them
KINDS = collections.OrderedDict([
    ("parish-register", "Parish register"), ("civil", "Civil record"), ("census", "Census"),
    ("military", "Draft and military"), ("naturalization", "Naturalization"), ("passenger", "Passenger list"),
    ("newspaper", "Newspaper"), ("gravestone", "Gravestone"), ("directory", "Directory"),
    ("probate", "Will, probate and land"), ("family-papers", "Family papers"), ("letter", "Letter"),
    ("photo", "Photograph"), ("compiled", "Published history"), ("other", "Other record"),
])
# read from the source's title, the citation's page and the image's description, first match wins
_KIND_RULES = [
    ("gravestone", r"find a ?grave|grave ?stone|headstone|cemeter|billiongraves|tombstone|interment"),
    ("newspaper", r"newspaper|obituar|tribune|gazette|herald|journal\b|\btimes\b|\bpress\b|chronicle|\bpilot\b|reporter|"
                  r"sentinel|\bnews\b|\bdaily\b|\bclip\b|courier|\bpost\b|\bstar\b|\bglobe\b"),
    ("census", r"\bcensus\b|population schedule|enumeration"),
    ("military", r"\bdraft\b|world war|civil war|military|soldier|\barmy\b|\bnavy\b|veteran|muster|pension|regiment|"
                 r"service (?:record|index)|battle monuments|revolutionary war"),
    ("naturalization", r"naturali[sz]ation|declaration of intention|petition for (?:naturali|citizen)|citizenship"),
    ("passenger", r"passenger|crew list|manifest|hamburg|bremen|border crossing|immigration|arriving"),
    ("parish-register", r"parish|church|matrik|drouin|anglican|catholic|lutheran|episcopal|kirkebo|baptis|christening|"
                        r"\bro ?\d+\b|register of (?:births|marriages|deaths|burials)"),
    ("civil", r"\bvital\b|certificate|civil registration|social security|numident|death index|marriage index|"
              r"birth index|\b(?:birth|death|marriage)s?\b.{0,40}\b(?:record|index|register|licen[cs]e)|\blicen[cs]e\b|"
              r"\b(?:births|deaths|marriages)\b"),
    ("directory", r"director(?:y|ies)|yearbook|telephone|voter|phone book|almanack?|kalendar"),
    ("probate", r"\bwills?\b|probate|\bland\b|\bdeed|notarial|estate|\btax\b|orphan"),
    ("family-papers", r"reunion book|family (?:papers|bible|sheet|record)|memoir|scrapbook|handwritten|kept by the family|"
                      r"oral account|recollection|interview"),
    ("letter", r"\bletter\b|correspondence|postcard"),
    ("photo", r"photograph|\bphoto\b|portrait|snapshot"),
    ("compiled", r"famil(?:y|ies) histor|genealog|mayflower|great migration|colonial families|biograph|history of|"
                 r"\bannals\b|dictionary|membership applic|lineage|assembl[ée]e nationale|\bgmb\b|published"),
]
_KIND_RX = [(k, re.compile(rx, re.I)) for k, rx in _KIND_RULES]

LANGS = collections.OrderedDict([
    ("cs", "Czech"), ("la", "Latin"), ("de", "German"), ("fr", "French"), ("da", "Danish"), ("en", "English"),
])
_LANG_HINTS = [
    ("cs", re.compile(r"[ěščřžýůňťď]|\b(?:syn|dcera|rozen[áé]|manželsk|domkář|havíř|čp\.|pokřtěn|zemřel)\b", re.I)),
    ("la", re.compile(r"\b(?:baptizat|baptisat|filius|filia|legitim|parentes|patrini|sepult|copulat|obiit|natus|nata|"
                      r"anno domini|levantes)\w*", re.I)),
    ("de", re.compile(r"\b(?:geboren|getauft|gestorben|ehelich|Tochter|Sohn des|Pathen|Taufpath|wohnhaft|Häusler|"
                      r"Hebamme|verehelicht)\b")),
    ("fr", re.compile(r"\b(?:baptisé|né le|née le|fils de|fille de|inhumé|épouse|époux|paroisse|soussigné)\b", re.I)),
    ("da", re.compile(r"\b(?:født|døbt|gaardmand|husmand|datter af|søn af)\b", re.I)),
]
# a year on its own: not an end of a span ("1861–1888"), and not four digits inside a roll, film or record number
# ("NARA M1509", "citation C1707", "Roll: T625_1994"), which a letter or an underscore touches
_YEAR = re.compile(r"(?<![\w\-–—/])(1[5-9]\d\d|20[0-2]\d)(?![\w\-–—/])")
_YEAR_ANY = re.compile(r"(?<!\d)(1[5-9]\d\d|20[0-2]\d)(?!\d)")
_ACCESSED = re.compile(r"\b(?:accessed|retrieved|viewed|downloaded|saved|harvested|captured)\b[^;.)]*", re.I)
_PATHLIKE = re.compile(r"_media/|\.(?:jpe?g|png|tiff?|pdf)$", re.I)
_WORDS = re.compile(r"[^\W\d_]{3,}")


def descriptive(desc: str) -> bool:
    """A media description someone wrote ('Granby St George's Anglican, marriages 1866, folio 14'), as against the
    file name or number the import left there ('…_media/M-T0627-04495-00403.jpg', '8721404393_491f75acf7_b')."""
    return bool(desc) and not _PATHLIKE.search(desc) and " " in desc.strip() and len(_WORDS.findall(desc)) >= 2
_TRANSCRIPT_LEAD = re.compile(r"^\s*(?:transcription|transcript)\s*(?:\([^)]{0,40}\))?\s*[:.—-]\s*", re.I)


def fold(s: str) -> str:
    """lower case, diacritics stripped: 'Konečný' and 'Konecny' are the same word here"""
    return "".join(ch for ch in unicodedata.normalize("NFKD", s or "") if not unicodedata.combining(ch)).lower()


def strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from strings(v)


# ----------------------------------------------------------------------------- #
# reading a record's kind, year and language from what the database says about it
# ----------------------------------------------------------------------------- #
def record_kind(*texts: str) -> str:
    """'1940 United States Federal Census' -> census; 'Radnice Roman Catholic parish registers' -> parish-register.
    The first text that matches any rule decides, so a source's title outranks the wording of a citation's page."""
    for t in texts:
        if not t:
            continue
        for kind, rx in _KIND_RX:
            if rx.search(t):
                return kind
    return "other"


def record_year(citation_date: dict | None, *texts: str, known=(), within=None):
    """-> (year, exact). The record's own date if the citation has one. Otherwise a year written in the citation's
    page or the image's description: one that a fact the record is cited for also carries if there is one (`known`),
    else the first. Never a span ('deaths 1861–1888' dates nothing), nor the day someone looked the record up, nor
    a year outside the years the source's own title sets for it (`within`, from title_range)."""
    if citation_date and citation_date.get("year"):
        return int(citation_date["year"]), True
    ok = (lambda y: within[0] <= y <= within[1]) if within else (lambda y: True)
    found = []
    for t in texts:
        if not t:
            continue
        t = _ACCESSED.sub(" ", t)
        m = re.search(r"\bYear:\s*(\d{4})\b", t)
        if m and 1500 <= int(m.group(1)) <= 2029 and ok(int(m.group(1))):
            return int(m.group(1)), False
        found += [int(y) for y in _YEAR.findall(t) if ok(int(y))]
    hit = [y for y in found if y in known]
    return (hit[0] if hit else found[0], False) if found else (None, False)


_TITLE_SPAN = re.compile(r"(?<!\d)(1[5-9]\d\d|20[0-2]\d)\s*[-–—]\s*(1[5-9]\d\d|20[0-2]\d)(?!\d)")
_TITLE_OPEN = re.compile(r"(?i)(?:\b(?:pre|before|until|to|since|from|after|ca?|circa|about)[-–—.\s]+|[-–—]\s*)$")


def title_range(title: str):
    """The years a source's own title sets for its records: (1940, 1940) for '1940 United States Federal Census',
    (1917, 1918) for 'World War I Draft Registration Cards, 1917-1918', (1907, 2017) for 'Death Records, 1907-2017'.
    None when the title gives no year, several, or only a limit ('pre-1870', '1600s-Current')."""
    title = title or ""
    spans = _TITLE_SPAN.findall(title)
    rest = _TITLE_SPAN.sub(" ", title)
    singles = []
    for m in _YEAR_ANY.finditer(rest):
        if rest[m.end():m.end() + 1].lower() == "s" or _TITLE_OPEN.search(rest[:m.start()]) or re.match(r"\s*[-–—]", rest[m.end():]):
            return None                                           # '1600s', 'pre-1870', '1908-': a limit, not a date
        singles.append(int(m.group(1)))
    if len(spans) == 1 and not singles and int(spans[0][0]) <= int(spans[0][1]):
        return int(spans[0][0]), int(spans[0][1])
    if not spans and len(set(singles)) == 1:
        return singles[0], singles[0]
    return None


def title_year(title: str):
    """A year the source's own title gives, when it gives exactly one ('1940 United States Federal Census')."""
    r = title_range(title)
    return r[0] if r and r[0] == r[1] else None


def detect_languages(text: str) -> list[str]:
    """The languages a transcription shows its record to be written in, where its own words show one. Nothing is
    said where they do not: many transcriptions are English summaries of a Czech or Latin entry, so "no Czech word
    here" is not "an English record". A reading (a sidecar) says the languages outright."""
    return [code for code, rx in _LANG_HINTS if rx.search(text or "")]


def image_size(path: str):
    """(width, height) of a JPEG or PNG, read from its header; None for anything else."""
    try:
        with open(path, "rb") as f:
            head = f.read(24)
            if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
                return struct.unpack(">II", head[16:24])
            if head[:2] != b"\xff\xd8":
                return None
            f.seek(2)
            while True:
                marker = f.read(1)
                if not marker:
                    return None
                if marker != b"\xff":
                    continue
                while marker == b"\xff":
                    marker = f.read(1)
                if marker in (b"\xc0", b"\xc1", b"\xc2"):
                    f.read(3)
                    height, width = struct.unpack(">HH", f.read(4))
                    return width, height
                seg = f.read(2)
                if len(seg) < 2:
                    return None
                f.read(struct.unpack(">H", seg)[0] - 2)
    except (OSError, struct.error):
        return None


def excerpt(text: str, limit: int = 150) -> str:
    """The opening words of a transcription, for a card: 'Transcription (as written):' dropped, cut at a word."""
    t = " ".join(_TRANSCRIPT_LEAD.sub("", text or "").split())
    if len(t) <= limit:
        return t
    cut = t[:limit].rsplit(" ", 1)[0].rstrip(",;:—-")
    return cut + "…"


# ----------------------------------------------------------------------------- #
# the living-name check, as tools/check_stories.py makes it for the stories
# ----------------------------------------------------------------------------- #
LivingName = collections.namedtuple("LivingName", "rx pid display longer")


def living_patterns(people: dict, allow=()):
    """-> ([LivingName(rx, pid, display, longer)], namesakes). Every name a living (name-only) person carries, first
    name + surname and first given name + surname, married and other names included. A name a person shown in full
    also carries cannot be told apart in text and is skipped (and listed). `longer` holds the fuller names of people
    shown in full that contain the living person's ("Ann Elizabeth Wood", died 1864, contains the living Elizabeth
    Wood's): where the words stand inside one of those they are that person's name, not the living one's."""
    def keys(p):
        out = set()
        for n in [p.get("name") or {}] + list(p.get("alt_names") or []):
            first, sur = (n.get("first") or "").strip(), (n.get("surname") or "").strip()
            if len(first) >= 2 and len(sur) >= 2:
                out |= {fold(f"{g} {sur}") for g in (first, first.split()[0])}
        return out

    def word_rx(name):
        return re.compile(r"(?<!\w)" + r"\s+".join(map(re.escape, name.split())) + r"(?!\w)")

    dead, dead_full = set(), set()
    for p in people.values():
        if p.get("status") == "full":
            dead |= keys(p)
            for n in [p.get("name") or {}] + list(p.get("alt_names") or []):
                for full in (n.get("display") or "", f'{n.get("first") or ""} {n.get("surname") or ""}'):
                    full = " ".join(fold(full).split())
                    if len(full.split()) >= 3:
                        dead_full.add(full)
    pats, namesakes = {}, []
    for pid, p in people.items():
        if p.get("status") != "living" or p.get("minor") or pid in allow:
            continue                       # a child under 18 has no name in the bundle: the export looks for those
        display = (p.get("name") or {}).get("display") or pid
        for k in keys(p):
            if k in dead:
                namesakes.append(f"{pid} '{k}'")
            else:
                pats[k] = (pid, display)
    out = []
    for k, (pid, display) in sorted(pats.items()):
        longer = [word_rx(d) for d in sorted(dead_full) if f" {k} " in f" {d} " and d != k]
        out.append(LivingName(word_rx(k), pid, display, longer))
    return out, sorted(namesakes)


def names_living(text: str, patterns) -> list:
    """The living people a text names: [(person id, display name)]. `text` as written; it is folded here."""
    low = fold(text or "")
    found = []
    for pat in patterns:
        spans = [m.span() for m in pat.rx.finditer(low)]
        if not spans:
            continue
        inside = [m.span() for rx in pat.longer for m in rx.finditer(low)]
        if any(not any(a <= s and e <= b for a, b in inside) for s, e in spans):
            found.append((pat.pid, pat.display))
    return found


def read_allow(content_dir: str) -> set:
    """content/artifacts/living-ok.txt: Gramps ids of living people a reading may name, one per line, '#' comments."""
    path = os.path.join(content_dir, "artifacts", "living-ok.txt")
    if not os.path.exists(path):
        return set()
    with open(path, encoding="utf-8") as f:
        return {ln.split("#")[0].strip() for ln in f if ln.split("#")[0].strip()}


# ----------------------------------------------------------------------------- #
# sidecars: content/artifacts/<id>.json
# ----------------------------------------------------------------------------- #
def load_sidecars(content_dir: str):
    """-> ({id: (data, path under content/)}, [problems reading files])"""
    base = os.path.join(content_dir, "artifacts")
    out, problems = {}, []
    if not os.path.isdir(base):
        return out, problems
    for fn in sorted(os.listdir(base)):
        if not fn.endswith(".json"):
            continue
        aid, rel = fn[:-5], f"artifacts/{fn}"
        if not ID_RE.match(aid):
            problems.append(f"content/{rel}: the file name is not an artifact id (O0032, C1566 or A-some-name)")
            continue
        try:
            with open(os.path.join(base, fn), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError) as e:
            problems.append(f"content/{rel}: not readable as JSON ({e})")
            continue
        out[aid] = (data, rel)
    return out, problems


_KNOWN_KEYS = {"schema", "id", "media_checksum", "citation", "citations", "title", "kind", "date", "place", "languages",
               "file", "pixels", "rights", "living_checked", "redactions", "people", "regions", "lines", "facts",
               "glosses", "summary", "by", "checked_by"}
MAX_FILE_BYTES, MAX_FILE_EDGE, MAX_SMALL_EDGE = 1_500_000, 2600, 900      # a committed image: about 500 KB and 2,400 px is the aim


def check_sidecar(aid: str, sc, bundle: dict, patterns=(), researchers=(), content_dir: str | None = None) -> dict:
    """Everything wrong with one sidecar, in three lists:

      privacy   it names someone who is not shown in full on the site, by id or in its text. The build leaves the
                whole sidecar out; nothing of it is published.
      shape     it is not a sidecar as content/artifacts/README.md describes one (a box outside the image, a missing
                field). The build leaves it out; a pull request with one fails its check.
      refs      it points at something the bundle does not have (an event that was merged away, a place that was
                renamed). The build keeps the reading and drops the pointer, so a change in the research database
                overnight never takes a transcription off the site; a pull request with one fails its check.
      notes     worth saying, not wrong (the image changed since the boxes were drawn).
    """
    P, E, C, PL, M = (bundle.get(k) or {} for k in ("people", "events", "citations", "places", "media"))
    out = {"privacy": [], "shape": [], "refs": [], "notes": []}
    shape, refs, privacy = out["shape"], out["refs"], out["privacy"]
    if not isinstance(sc, dict):
        shape.append("the file must hold one JSON object")
        return out
    if sc.get("schema") != SCHEMA:
        shape.append(f'"schema" must be "{SCHEMA}"')
    if sc.get("id") != aid:
        shape.append(f'"id" must be the file name without .json ("{aid}")')
    for k in sorted(set(sc) - _KNOWN_KEYS):
        shape.append(f'"{k}" is not a field of a sidecar (a typing mistake?)')

    def person(pid, where):
        p = P.get(pid) if isinstance(pid, str) else None
        if p is None:
            refs.append(f"{where}: {pid!r} is not a person in the bundle")
        elif p.get("minor") or p.get("status") != "full":
            privacy.append(f"{where}: {pid} is not shown in full on the site (living, or a child under 18); "
                           "a reading may link only people shown in full")

    # what it is a reading of
    if aid.startswith("O"):
        m = M.get(aid)
        if m is None:
            refs.append(f"{aid} is not an image in the bundle")
        elif sc.get("media_checksum") and m.get("checksum") and sc["media_checksum"] != m["checksum"]:
            out["notes"].append("stale: the image in the research database changed after this reading was made")
        elif not sc.get("media_checksum"):
            shape.append('"media_checksum" is required for a reading of an image (the image\'s checksum in the bundle)')
    elif aid.startswith("C") and aid not in C:
        refs.append(f"{aid} is not a citation in the bundle")
    cits = sc.get("citations") if sc.get("citations") is not None else ([sc["citation"]] if sc.get("citation") else [])
    if not isinstance(cits, list) or not all(isinstance(c, str) for c in cits):
        shape.append('"citations" must be a list of citation ids')
        cits = []
    for cid in cits:
        if cid not in C:
            refs.append(f"citation {cid!r} is not in the bundle")

    for key in ("title",):
        if key in sc and not isinstance(sc[key], str):
            shape.append(f'"{key}" must be text')
    if aid.startswith("A-") and not str(sc.get("title") or "").strip():
        shape.append('"title" is required for a document of its own (A-…)')
    if sc.get("kind") is not None and sc["kind"] not in KINDS:
        shape.append(f'"kind" must be one of: {", ".join(KINDS)}')
    if sc.get("date") is not None and not (isinstance(sc["date"], str) and DATE_RE.match(sc["date"])):
        shape.append('"date" must be YYYY, YYYY-MM or YYYY-MM-DD')
    if sc.get("place") is not None and sc["place"] not in PL:
        refs.append(f"place {sc['place']!r} is not in the bundle")
    langs = sc.get("languages", [])
    if not isinstance(langs, list) or not all(isinstance(x, str) and re.fullmatch(r"[a-z]{2,3}", x) for x in langs):
        shape.append('"languages" must be a list of language codes (la, de, cs, fr, en …)')

    # the people it names
    people = sc.get("people", [])
    if not isinstance(people, list):
        shape.append('"people" must be a list')
        people = []
    for i, e in enumerate(people):
        if not isinstance(e, dict) or not isinstance(e.get("id"), str):
            shape.append(f"people[{i}] must be an object with an id")
            continue
        person(e["id"], f"people[{i}]")

    # regions: boxes on the image, as fractions of its width and height
    regions = sc.get("regions", [])
    names = set()
    if not isinstance(regions, list):
        shape.append('"regions" must be a list')
        regions = []
    for i, r in enumerate(regions):
        if not isinstance(r, dict) or not isinstance(r.get("r"), str) or not r["r"]:
            shape.append(f'regions[{i}] must be an object with a name in "r"')
            continue
        if r["r"] in names:
            shape.append(f'regions[{i}]: the name "{r["r"]}" is used twice')
        names.add(r["r"])
        box = r.get("box")
        ok = isinstance(box, list) and len(box) == 4 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in box)
        if not ok:
            shape.append(f'regions[{i}] ({r["r"]}): "box" must be [x, y, width, height]')
        else:
            x, y, w, h = box
            if not (0 <= x <= 1 and 0 <= y <= 1 and 0 < w <= 1 and 0 < h <= 1 and x + w <= 1.0005 and y + h <= 1.0005):
                shape.append(f'regions[{i}] ({r["r"]}): the box must lie inside the image, as fractions from 0 to 1 '
                             "of its width and height (not pixels)")
        if r.get("certainty") is not None and r["certainty"] not in CERTAINTY:
            shape.append(f'regions[{i}] ({r["r"]}): "certainty" is certain, probable or unclear')

    def region(name, where):
        if name is not None and name not in names:
            shape.append(f'{where}: there is no region "{name}"')

    lines = sc.get("lines", [])
    if not isinstance(lines, list):
        shape.append('"lines" must be a list')
        lines = []
    for i, ln in enumerate(lines):
        if not isinstance(ln, dict):
            shape.append(f"lines[{i}] must be an object")
            continue
        if not any(isinstance(ln.get(k), str) and ln[k].strip() for k in ("orig", "en", "cs")):
            shape.append(f'lines[{i}] has no text: give "orig", and "en" and "cs" where they are translated')
        for k in ("orig", "en", "cs"):
            if ln.get(k) is not None and not isinstance(ln[k], str):
                shape.append(f'lines[{i}]: "{k}" must be text')
        if ln.get("certainty") is not None and ln["certainty"] not in CERTAINTY:
            shape.append(f'lines[{i}]: "certainty" is certain, probable or unclear')
        region(ln.get("r"), f"lines[{i}]")

    facts = sc.get("facts", [])
    if not isinstance(facts, list):
        shape.append('"facts" must be a list')
        facts = []
    for i, ft in enumerate(facts):
        if not isinstance(ft, dict) or not str(ft.get("text") or "").strip():
            shape.append(f'facts[{i}] must be an object with "text" (what the record says)')
            continue
        region(ft.get("r"), f"facts[{i}]")
        if ft.get("person") is not None:
            person(ft["person"], f"facts[{i}]")
        if ft.get("event") is not None and ft["event"] not in E:
            refs.append(f"facts[{i}]: event {ft['event']!r} is not in the bundle (not published, or it no longer exists)")
        if ft.get("date") is not None and not (isinstance(ft["date"], str) and DATE_RE.match(ft["date"])):
            shape.append(f'facts[{i}]: "date" must be YYYY, YYYY-MM or YYYY-MM-DD')
        if ft.get("cs") is not None and not isinstance(ft["cs"], str):
            shape.append(f'facts[{i}]: "cs" (the fact in Czech) must be text')

    glosses = sc.get("glosses", [])
    if not isinstance(glosses, list) or not all(isinstance(g, dict) and str(g.get("term") or "").strip() for g in glosses):
        shape.append('"glosses" must be a list of objects with a "term"')
    summary = sc.get("summary")
    if summary is not None and not (isinstance(summary, dict) and all(isinstance(v, str) for v in summary.values())):
        shape.append('"summary" must be an object of language code to text ({"en": "…", "cs": "…"})')

    # who read it
    known = {str(r).lower() for r in researchers}
    for key in ("by", "checked_by"):
        rows = sc.get(key, [])
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            shape.append(f'"{key}" must be a list of objects ({{"who": "karel", "date": "2026-12-27", "did": "…"}})')
            continue
        for i, r in enumerate(rows):
            who = str(r.get("who") or "").strip()
            if not who:
                shape.append(f'{key}[{i}] needs "who"')
            elif known and who.lower() not in known:
                out["notes"].append(f'{key}[{i}]: "{who}" is not on the researcher list in site/config.json')
            if r.get("date") is not None and not (isinstance(r["date"], str) and DATE_RE.match(r["date"])):
                shape.append(f'{key}[{i}]: "date" must be YYYY-MM-DD')
    if (lines or facts or regions) and not sc.get("by"):
        shape.append('"by" is required once there is a reading: who made it, and when')

    # a file of its own: only for a document that is not in the research database, and only with its rights said
    file = sc.get("file")
    if file is not None:
        if not aid.startswith("A-"):
            shape.append('"file" is only for a document of its own (A-…); an image in the research database is made '
                         "public there (export/overrides.json, public_media), not by committing a copy")
        elif not (isinstance(file, str) and re.fullmatch(r"files/[A-Za-z0-9][A-Za-z0-9._-]*\.(?:jpe?g|png)", file)):
            shape.append('"file" must be a JPEG or PNG under content/artifacts/files/, written "files/name.jpg"')
        else:
            rights = sc.get("rights")
            said = (isinstance(rights, str) and len(rights.strip()) >= 12) or \
                   (isinstance(rights, dict) and str(rights.get("source") or "").strip() and str(rights.get("reason") or "").strip())
            if not said:
                shape.append('"rights" is required with a file: where the image comes from and why it may be public')
            if sc.get("living_checked") is not True:
                shape.append('"living_checked" must be true with a file: someone looked at the image itself for the names, '
                             "faces and addresses of living people, and every redaction is burned into the file")
            if content_dir:
                full = os.path.join(content_dir, "artifacts", file)
                stem, ext = os.path.splitext(full)
                if not os.path.exists(full):
                    shape.append(f"{file} is not in content/artifacts/")
                else:
                    size = image_size(full)
                    if size is None:
                        shape.append(f"{file} is not a JPEG or PNG the site can read")
                    elif max(size) > MAX_FILE_EDGE or os.path.getsize(full) > MAX_FILE_BYTES:
                        shape.append(f"{file} is {size[0]}×{size[1]} px and {os.path.getsize(full) // 1000} KB: "
                                     "make it at most 2,400 px on its long edge and about 500 KB")
                    small = stem + "-800" + ext
                    if not os.path.exists(small):
                        shape.append(f"{file} needs a smaller copy beside it, 800 px on its long edge: "
                                     f"{os.path.basename(stem)}-800{ext}")
                    elif max(image_size(small) or (0, 0)) > MAX_SMALL_EDGE:
                        shape.append(f"{os.path.basename(small)} should be 800 px on its long edge")
    elif aid.startswith("A-") and regions:
        shape.append("regions need an image: this document has no file")
    if sc.get("redactions") is not None and not (isinstance(sc["redactions"], list) and all(isinstance(r, dict) for r in sc["redactions"])):
        shape.append('"redactions" must be a list of objects ({"box": […], "why": "…"}): what was covered in the file, and why')

    # no living person's name anywhere in the words
    text = " \n ".join(strings({k: v for k, v in sc.items() if k not in ("schema", "id", "media_checksum", "file")}))
    for pid, display in names_living(text, patterns):
        privacy.append(f"the text names a living person: {display} ({pid}). Leave the line out, or put the id in "
                       "content/artifacts/living-ok.txt if Chris has agreed to it")
    return out


def _clean(aid: str, sc: dict, bundle: dict) -> dict:
    """The sidecar as the pages use it: pointers the bundle no longer has are dropped, the reading is kept."""
    P, E, PL = (bundle.get(k) or {} for k in ("people", "events", "places"))
    ok = lambda pid: pid in P and P[pid].get("status") == "full" and not P[pid].get("minor")      # noqa: E731
    out = dict(sc)
    out["people"] = [e for e in sc.get("people") or [] if ok(e.get("id"))]
    out["facts"] = []
    for ft in sc.get("facts") or []:
        ft = dict(ft)
        if ft.get("person") is not None and not ok(ft["person"]):
            ft.pop("person")
        if ft.get("event") is not None and ft["event"] not in E:
            ft.pop("event")
        out["facts"].append(ft)
    if out.get("place") not in PL:
        out.pop("place", None)
    out["regions"] = list(sc.get("regions") or [])
    out["lines"] = list(sc.get("lines") or [])
    out["glosses"] = list(sc.get("glosses") or [])
    out["summary"] = dict(sc.get("summary") or {})
    out["languages"] = list(sc.get("languages") or [])
    out["by"] = list(sc.get("by") or [])
    out["checked_by"] = list(sc.get("checked_by") or [])
    out["translated"] = sorted({k for ln in out["lines"] for k in ("en", "cs") if str(ln.get(k) or "").strip()}
                               | {k for k in ("en", "cs") if str(out["summary"].get(k) or "").strip()})
    return out


# ----------------------------------------------------------------------------- #
# the archive
# ----------------------------------------------------------------------------- #
def _iso_date(s: str) -> dict:
    """'1842-05-14' -> the date as the pages write one"""
    months = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
              "November", "December"]
    parts = [int(x) for x in s.split("-")]
    y, mth, d = parts[0], (parts[1] if len(parts) > 1 else None), (parts[2] if len(parts) > 2 else None)
    text = f"{d} {months[mth - 1]} {y}" if d and mth and 1 <= mth <= 12 else f"{months[mth - 1]} {y}" if mth and 1 <= mth <= 12 else str(y)
    return {"year": y, "month": mth, "day": d, "text": text, "iso": s, "sort": y * 10000 + (mth or 0) * 100 + (d or 0)}


def collect(site, content_dir: str, media_dir: str, person_line: dict | None = None, country_of=None, warn=None,
            country_text=None) -> dict:
    """Every artifact, ready for the pages. `site` is build.py's Site (the bundle and its lookups); `person_line`
    maps a person to the lineage they belong to (build.person_lines); `warn` takes a line for the build log.

    -> {"list": artifacts in date order, "by_id": …, "of_citation": citation id -> artifact id,
        "of_media": media id -> artifact id, "of_person": person id -> [artifact ids], "alias": other id -> artifact id,
        "left_out": [(sidecar id, why)]}
    """
    B, C, M, N, S, E, F, P, PL = (site.B, site.citations, site.media, site.notes, site.sources, site.events,
                                  site.families, site.people, site.places)
    warn = warn or (lambda _line: None)
    person_line = person_line or {}
    country_of = country_of or (lambda _name: "")
    country_text = country_text or (lambda *_texts: "")       # the country a source's title or a citation's page names
    shown = lambda pid: pid in P and P[pid].get("status") == "full" and not P[pid].get("minor")     # noqa: E731

    def transcript_notes(cid):
        return [N[n] for n in C[cid].get("notes", []) if n in N and N[n].get("type") == "Transcript" and (N[n].get("text") or "").strip()]

    def text_keys(cid):
        return {fold(" ".join(n["text"].split())) for n in transcript_notes(cid)}

    # 1. one group per image file, with every citation that carries it
    groups = collections.OrderedDict()
    for mid in sorted(M):
        m = M[mid]
        g = groups.setdefault("f:" + (m.get("checksum") or mid), {"media": [], "citations": [], "persons": []})
        g["media"].append(mid)
        for a in m.get("attached_to") or []:
            if a.get("type") == "citation" and a.get("id") in C and a["id"] not in g["citations"]:
                g["citations"].append(a["id"])
            elif a.get("type") == "person" and a.get("id") not in g["persons"]:
                g["persons"].append(a["id"])
    of_media_key = {mid: key for key, g in groups.items() for mid in g["media"]}
    for cid in sorted(C):
        for ref in C[cid].get("media") or []:
            key = of_media_key.get(ref.get("ref"))
            if key and cid not in groups[key]["citations"]:
                groups[key]["citations"].append(cid)
    # 2. a transcription with no image is a record too. The same words read are the same record: a citation whose
    #    transcription an image's citation also carries joins that image, and two citations of one entry (its death
    #    and its burial, say) are one artifact. The page reference alone decides nothing: the Ancestry import gives
    #    every record of a collection the same one.
    by_text = {}
    for key, g in groups.items():
        for cid in g["citations"]:
            for tk in text_keys(cid):
                by_text.setdefault(tk, key)
    grouped = {cid for g in groups.values() for cid in g["citations"]}
    for cid in sorted(C):
        if cid in grouped or C[cid].get("media"):
            continue
        tks = text_keys(cid)
        if not tks:
            continue
        key = next((by_text[tk] for tk in sorted(tks) if tk in by_text), None)
        if key is None:
            key = "t:" + cid
            groups[key] = {"media": [], "citations": [], "persons": []}
        groups[key]["citations"].append(cid)
        for tk in tks:
            by_text.setdefault(tk, key)

    def people_of(cids, direct):
        """the people a record is cited for, the most cited first: shown in full only"""
        n = collections.Counter()
        for pid in direct:
            n[pid] += 1
        for cid in cids:
            for o in C[cid].get("cited_by") or []:
                if o["type"] == "person":
                    n[o["id"]] += 1
                elif o["type"] == "event" and o["id"] in E:
                    e = E[o["id"]]
                    for x in e.get("participants", []):
                        n[x["person"]] += 1
                    for x in e.get("families", []):
                        f = F.get(x["family"]) or {}
                        for k in ("father", "mother"):
                            if f.get(k):
                                n[f[k]] += 1
                elif o["type"] == "family" and o["id"] in F:
                    for k in ("father", "mother"):
                        if F[o["id"]].get(k):
                            n[F[o["id"]][k]] += 1
        ids = [pid for pid in n if shown(pid)]
        ids.sort(key=lambda pid: (-n[pid], fold(P[pid]["name"].get("sort") or P[pid]["name"]["display"])))
        return [P[pid] for pid in ids]

    def supported(cids):
        """the published facts a record is cited for: (event, the people it is about)"""
        seen, rows = set(), []
        for cid in cids:
            for o in C[cid].get("cited_by") or []:
                if o["type"] != "event" or o["id"] not in E or o["id"] in seen:
                    continue
                e = E[o["id"]]
                if site.kind(e) != "fact":
                    continue
                seen.add(o["id"])
                who = [P[x["person"]] for x in e.get("participants", []) if shown(x["person"])]
                for x in e.get("families", []):
                    f = F.get(x["family"]) or {}
                    who += [P[f[k]] for k in ("father", "mother") if f.get(k) and shown(f[k]) and P[f[k]] not in who]
                if who:
                    rows.append({"event": e, "people": who})
        rows.sort(key=lambda r: site.sort_key(r["event"]))
        return rows

    line_color = {ln["slug"]: ln["color"] for ln in site.cfg.get("lines", [])}
    arts = []
    for key, g in groups.items():
        cids = sorted(g["citations"])
        media = [M[x] for x in g["media"]]
        first_c = C[cids[0]] if cids else None
        src = S.get(first_c.get("source")) if first_c and first_c.get("source") else None
        src_title = (src or {}).get("title") or ""
        desc = next((m["desc"] for m in media if descriptive(m.get("desc") or "")), "")
        page = next((C[c].get("page") or "" for c in cids if C[c].get("page")), "")
        notes, seen_text = [], set()
        for cid in cids:
            for n in transcript_notes(cid):
                tk = fold(" ".join(n["text"].split()))
                if tk not in seen_text:                         # the same words on two citations are shown once
                    seen_text.add(tk)
                    notes.append(n)
        text = "\n".join(n["text"] for n in notes)
        facts = supported(cids)
        fact_years = {(r["event"].get("date") or {}).get("year") for r in facts}
        of_title = title_range(src_title)                        # the years the source's own title allows a record of it
        year, exact = record_year(next((C[c].get("date") for c in cids if (C[c].get("date") or {}).get("year")), None), desc, page,
                                  known=fact_years, within=of_title)
        if year is None and of_title and of_title[1] - of_title[0] <= 3:
            year = of_title[0]                                   # '1940 … Census', 'Draft Registration Cards, 1917-1918': the title says when
        one = fact_years - {None}
        if year is None and len(one) == 1 and (not of_title or of_title[0] <= min(one) <= of_title[1]):
            year = min(one)                                      # nothing else says when: the year of the one fact it is cited for
        date = next((C[c]["date"] for c in cids if (C[c].get("date") or {}).get("year")), None)
        people = people_of(cids, g["persons"])
        # where: the place most of the facts of the record's own year name, else most of its facts
        places = collections.Counter(r["event"]["place"] for r in facts
                                     if r["event"].get("place") in PL and (r["event"].get("date") or {}).get("year") == year)
        if not places:
            places = collections.Counter(r["event"]["place"] for r in facts if r["event"].get("place") in PL)
        place = PL[places.most_common(1)[0][0]] if places else None
        lines_n = collections.Counter(person_line.get(p["id"]) or "" for p in people)
        lines_n.pop("", None)
        line = lines_n.most_common(1)[0][0] if lines_n else ""
        aid = g["media"][0] if g["media"] else cids[0]
        # the image's own description if a researcher wrote one ("…, RO31 marriages — file name"), else the source:
        # the page reference is shown with the evidence, never as a title (the import's run to a paragraph)
        title = desc.split(" — ")[0].strip() if desc else src_title
        if not title and people:                                   # an image the import filed with a person, and no more
            title = "Image kept with " + site.shown_name(people[0])
        public = next((m for m in media if m.get("access") == "public" and m.get("file")), None)
        image = None
        if public:
            size = image_size(os.path.join(media_dir, os.path.basename(public["file"]))) if media_dir else None
            image = {"src": "/" + public["file"], "thumb": "/" + (public.get("thumb") or public["file"]),
                     "w": size[0] if size else None, "h": size[1] if size else None, "credit": ""}
        rows = site.ladder(cids)
        arts.append({
            "id": aid, "of": "image" if media else "text", "key": key,
            "title": title or "Record", "kind": record_kind(src_title, desc, page), "year": year, "year_exact": exact,
            "date": date, "place": place, "town": site.town(place["id"]) if place else "",
            "country": (country_of(place.get("display") or place["name"]) if place else "") or country_text(src_title, page, desc),
            "languages": detect_languages(text), "line": line, "color": line_color.get(line, "neutral"),
            "media": media, "media_ids": list(g["media"]), "citations": cids, "ladder": rows, "top": rows[0] if rows else None,
            "source": src, "page": page, "notes": notes, "excerpt": excerpt(text) if text else "",
            "people": people, "facts": facts, "image": image,
            "private_url": next((m.get("private_url") for m in media if m.get("private_url")), None),
            "sidecar": None, "stale": False, "checksum": media[0].get("checksum") if media else "",
        })

    by_id = {a["id"]: a for a in arts}
    alias, of_citation, of_media = {}, {}, {}
    for a in arts:
        for mid in a["media_ids"]:
            of_media[mid] = a["id"]
            if mid != a["id"]:
                alias[mid] = a["id"]
        for cid in a["citations"]:
            of_citation.setdefault(cid, a["id"])

    # 3. the readings
    sidecars, problems = load_sidecars(content_dir)
    for line in problems:
        warn(line)
    patterns, _namesakes = living_patterns(P, read_allow(content_dir))
    researchers = site.cfg.get("researchers") or []
    left_out = []
    for sid, (sc, rel) in sidecars.items():
        if hasattr(site, "names_child") and site.names_child(rel):
            left_out.append((sid, "it names a child under 18 (the export report says where)"))
            warn(f"artifact {sid}: reading left out — it names a child under 18 (the export report says where)")
            continue
        found = check_sidecar(sid, sc, B, patterns, researchers, content_dir)
        if found["privacy"] or found["shape"]:
            why = (found["privacy"] or found["shape"])[0]
            left_out.append((sid, why))
            warn(f"artifact {sid}: reading left out — {why}")
            continue
        for line in found["refs"]:
            warn(f"artifact {sid}: {line} — the pointer is dropped, the reading kept")
        clean = _clean(sid, sc, B)
        if sid.startswith("A-"):
            a = _content_artifact(sid, clean, site, content_dir, person_line, line_color, country_of, shown)
            arts.append(a)
            by_id[sid] = a
            for cid in a["citations"]:
                of_citation.setdefault(cid, sid)
            continue
        target = by_id.get(alias.get(sid, sid)) or by_id.get(of_citation.get(sid, ""))
        if not target:
            left_out.append((sid, "no image or transcription of that id is in the bundle"))
            warn(f"artifact {sid}: reading left out — no image or transcription of that id is in the bundle")
            continue
        if target["sidecar"]:
            left_out.append((sid, f"{target['id']} already has a reading"))
            warn(f"artifact {sid}: reading left out — {target['id']} already has a reading (the same record under another id)")
            continue
        target["sidecar"] = clean
        target["stale"] = any(n.startswith("stale") for n in found["notes"]) or (
            sid.startswith("O") and clean.get("media_checksum") and clean["media_checksum"] != target["checksum"])
        if sid != target["id"]:
            alias.setdefault(sid, target["id"])
        _apply(target, clean, site, country_of, shown)

    for a in arts:
        sc = a["sidecar"]
        a["flags"] = ("i" if a["image"] else "") + ("x" if a["notes"] or (sc and sc["lines"]) else "") + \
                     ("t" if sc and sc["translated"] else "") + ("r" if sc and sc["regions"] and a["image"] and not a["stale"] else "")
        a["kind_label"] = KINDS.get(a["kind"], KINDS["other"])
        a["century"] = (a["year"] // 100) * 100 if a["year"] else None
    arts.sort(key=lambda a: (a["year"] is None, a["year"] or 0, (a["date"] or {}).get("sort") or 0, fold(a["title"]), a["id"]))
    for i, a in enumerate(arts):
        a["n"] = i + 1
        a["prev"] = arts[i - 1] if i else None
        a["next"] = arts[i + 1] if i + 1 < len(arts) else None
    of_person = collections.defaultdict(list)
    for a in arts:
        for p in a["people"]:
            of_person[p["id"]].append(a["id"])
    return {"list": arts, "by_id": by_id, "of_citation": of_citation, "of_media": of_media, "of_person": dict(of_person),
            "alias": alias, "left_out": left_out, "living": patterns}


def _apply(a: dict, sc: dict, site, country_of, shown):
    """What a reading says about its record outranks what was guessed from the citation."""
    P, PL = site.people, site.places
    if str(sc.get("title") or "").strip():
        a["title"] = sc["title"].strip()
    if sc.get("kind") in KINDS:
        a["kind"] = sc["kind"]
    if sc.get("date"):
        a["date"] = _iso_date(sc["date"])
        a["year"], a["year_exact"] = a["date"]["year"], True
    if sc.get("place") in PL:
        a["place"] = PL[sc["place"]]
        a["town"] = site.town(sc["place"])
        a["country"] = country_of(a["place"].get("display") or a["place"]["name"])
    if sc["languages"]:
        a["languages"] = [x for x in sc["languages"]]
    named = [P[e["id"]] for e in sc["people"] if shown(e["id"])]
    for ft in sc["facts"]:
        if ft.get("person") and shown(ft["person"]) and P[ft["person"]] not in named:
            named.append(P[ft["person"]])
    a["people"] = named + [p for p in a["people"] if p not in named]
    a["roles"] = {e["id"]: str(e.get("role") or "") for e in sc["people"]}
    lines = [ln for ln in sc["lines"] if str(ln.get("orig") or "").strip()]
    if lines and not a["excerpt"]:
        a["excerpt"] = excerpt(" ".join(ln["orig"] for ln in lines))


def _content_artifact(sid, sc, site, content_dir, person_line, line_color, country_of, shown) -> dict:
    """A document that is not in the research database: its own file under content/artifacts/files/."""
    P, C = site.people, site.citations
    cids = [c for c in (sc.get("citations") or ([sc["citation"]] if sc.get("citation") else [])) if c in C]
    image = None
    if sc.get("file"):
        full = os.path.join(content_dir, "artifacts", sc["file"])
        stem, ext = os.path.splitext(sc["file"])
        size = image_size(full) or (tuple(sc["pixels"]) if isinstance(sc.get("pixels"), list) and len(sc["pixels"]) == 2 else None)
        rights = sc.get("rights")
        credit = rights.strip() if isinstance(rights, str) else \
            " — ".join(str(rights.get(k)).strip() for k in ("source", "reason") if str(rights.get(k) or "").strip()) if isinstance(rights, dict) else ""
        image = {"src": f"/artifacts/{sc['file']}", "thumb": f"/artifacts/{stem}-800{ext}",
                 "w": size[0] if size else None, "h": size[1] if size else None, "credit": credit}
    people = [P[e["id"]] for e in sc["people"] if shown(e["id"])]
    lines_n = collections.Counter(person_line.get(p["id"]) or "" for p in people)
    lines_n.pop("", None)
    line = lines_n.most_common(1)[0][0] if lines_n else ""
    rows = site.ladder(cids)
    src = site.sources.get(C[cids[0]].get("source")) if cids and C[cids[0]].get("source") else None
    a = {
        "id": sid, "of": "document", "key": "a:" + sid, "title": sc.get("title") or sid, "kind": sc.get("kind") or "family-papers",
        "year": None, "year_exact": False, "date": None, "place": None, "town": "", "country": "",
        "languages": list(sc["languages"]), "line": line, "color": line_color.get(line, "neutral"),
        "media": [], "media_ids": [], "citations": cids, "ladder": rows, "top": rows[0] if rows else None, "source": src,
        "page": "", "notes": [], "excerpt": "", "people": people, "facts": [], "image": image, "private_url": None,
        "sidecar": sc, "stale": False, "checksum": "",
    }
    _apply(a, sc, site, country_of, shown)
    return a


def index_rows(arts: list, lines: list) -> dict:
    """/data/artifacts.json: one short row per artifact, for the gallery's filters, "next" and "previous" within a
    filter, and the search box. [id, title, year, kind, line, country, languages, flags, people ids]"""
    slugs = [ln["slug"] for ln in lines]
    kinds = list(KINDS)
    return {
        "kinds": [[k, KINDS[k]] for k in kinds], "lines": slugs,
        "rows": [[a["id"], a["title"], a["year"], kinds.index(a["kind"]) if a["kind"] in kinds else len(kinds) - 1,
                  slugs.index(a["line"]) if a["line"] in slugs else -1, a["country"], " ".join(a["languages"]), a["flags"],
                  " ".join(p["id"] for p in a["people"])] for a in arts],
    }


# ----------------------------------------------------------------------------- #
# the check, as a command (tools/check_artifacts.py calls this)
# ----------------------------------------------------------------------------- #
def main(argv=None) -> int:
    import argparse
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.abspath(os.path.join(here, ".."))
    ap = argparse.ArgumentParser(description="Check the readings in content/artifacts/ against the bundle.")
    ap.add_argument("--bundle", default=os.path.join(root, "data", "bundle.json"))
    ap.add_argument("--content", default=os.path.join(root, "content"))
    ap.add_argument("--config", default=os.path.join(here, "config.json"))
    args = ap.parse_args(argv)
    sidecars, problems = load_sidecars(args.content)
    if not sidecars and not problems:
        print("check_artifacts: no readings in content/artifacts/ — nothing to check")
        return 0
    if not os.path.exists(args.bundle):
        print("check_artifacts: no data/bundle.json — nothing to check against")
        return 0
    with open(args.bundle, encoding="utf-8") as f:
        bundle = json.load(f)
    researchers = []
    if os.path.exists(args.config):
        with open(args.config, encoding="utf-8") as f:
            researchers = json.load(f).get("researchers") or []
    patterns, namesakes = living_patterns(bundle.get("people") or {}, read_allow(args.content))
    bad = len(problems)
    for line in problems:
        print("  " + line)
    seen = {}
    for sid, (sc, rel) in sidecars.items():
        found = check_sidecar(sid, sc, bundle, patterns, researchers, args.content)
        lines = [("PRIVACY", x) for x in found["privacy"]] + [("", x) for x in found["shape"]] + [("", x) for x in found["refs"]]
        m = (bundle.get("media") or {}).get(sid)
        if m and m.get("checksum"):
            other = seen.setdefault(m["checksum"], sid)
            if other != sid:
                lines.append(("", f"{other} is a reading of the same image file: keep one"))
        if lines:
            bad += 1
            print(f"content/{rel}:")
            for tag, x in lines:
                print(f"  {tag + ': ' if tag else ''}{x}")
        for x in found["notes"]:
            print(f"content/{rel}: note: {x}")
    if bad:
        print(f"check_artifacts: {bad} of {len(sidecars) + len(problems)} readings need fixing "
              "(the rules are in content/artifacts/README.md)")
        return 1
    if namesakes:
        print("check_artifacts: not checked (a person shown in full has the same name): " + "; ".join(namesakes))
    print(f"check_artifacts: ok ({len(sidecars)} readings, {len(patterns)} living-name patterns)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
