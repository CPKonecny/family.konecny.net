"""
sitedata.py — the data behind the search box, the research cards and the pages added in December 2026.

    search_index()   /data/search.json   everything the site's search box finds
    days_index()     /data/days.json     births, marriages and deaths by day of the year ("On this day")
    numbers()        /numbers/           the crossings, the longest lives, the largest families, where we were born
    place_groups()   /places/            one entry per town, however many place records the database has for it
    enrich_board()   /research/…         a short line for each card, its newest notes and its flagged facts
    coverage()       /research/health/   how much of each line has a source
    brief()          person pages        a life in a few sentences, from the facts the page already shows

Everything is computed from what build.py already holds (the bundle, the lines, the stories, the board), so the
privacy rules are the bundle's: the living are a name and family links, children under 18 are never named, and
nothing dated or located is said about either.
"""
from __future__ import annotations

import collections
import datetime as dt
import html
import json
import os
import re
import unicodedata

from checks import fold, town_of

NUMBER_WORDS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"]
BIRTH_LIKE = ("Birth", "Baptism", "Christening")
ARRIVALS = {"Arrival": "arrived", "Immigration": "arrived", "Departure": "left", "Emigration": "left"}

# The last part of a place name -> the country the numbers page counts it under.
_US = {"usa", "us", "u.s.", "u.s.a.", "united states", "united states of america", "america"}
_US_STATES = {
    "alabama", "alaska", "arizona", "arkansas", "california", "colorado", "connecticut", "delaware", "florida", "georgia",
    "idaho", "illinois", "indiana", "iowa", "kansas", "kentucky", "louisiana", "maine", "maryland", "massachusetts",
    "michigan", "minnesota", "mississippi", "missouri", "montana", "nebraska", "nevada", "new hampshire", "new jersey",
    "new mexico", "new york", "north carolina", "north dakota", "ohio", "oklahoma", "oregon", "pennsylvania",
    "rhode island", "south carolina", "south dakota", "tennessee", "texas", "utah", "vermont", "virginia", "washington",
    "west virginia", "wisconsin", "wyoming", "mass", "vt", "conn", "ct", "ny", "n y", "n . y .", "wi", "il", "ri", "nh",
    "massachusetts bay colony", "massachusetts bay", "plymouth colony", "connecticut colony", "new england",
    "british america", "english colonial america", "rhode island and providence plantations",
}
_COUNTRY = {
    "canada": "Canada", "quebec": "Canada", "québec": "Canada", "lower canada": "Canada", "canada east": "Canada",
    "ontario": "Canada", "england": "England", "great britain": "England", "united kingdom": "England", "uk": "England",
    "germany": "Germany", "deutschland": "Germany", "prussia": "Germany", "denmark": "Denmark", "danmark": "Denmark",
    "norway": "Norway", "sweden": "Sweden", "france": "France", "ireland": "Ireland", "scotland": "Scotland",
    "netherlands": "Netherlands", "holland": "Netherlands",
    "bohemia": "Bohemia and Moravia", "moravia": "Bohemia and Moravia", "czech republic": "Bohemia and Moravia",
    "czechoslovakia": "Bohemia and Moravia", "czechia": "Bohemia and Moravia", "austria": "Bohemia and Moravia",
}
_CZECH_HINT = re.compile(r"bohemia|moravia|čech|morav|czech|radnice|brumov|zlin|rokycany", re.I)
_ENGLISH_HINT = re.compile(r"\b(suffolk|kent|essex|bedfordshire|huntingdonshire|northamptonshire|dorset)\b", re.I)
COUNTRY_ORDER = ["United States", "Bohemia and Moravia", "Canada", "England", "Germany", "Denmark"]


def country_of(name: str) -> str:
    """'Two Rivers, Manitowoc, Wisconsin, USA' -> United States; 'Mostiště, Rokycany, Bohemia' -> Bohemia and Moravia."""
    parts = [x.strip() for x in (name or "").split(",") if x.strip()]
    if not parts:
        return ""
    for part in reversed(parts):
        key = fold(part).strip(" .")
        if key in _US or key in _US_STATES:
            return "United States"
        if key in _COUNTRY:
            return _COUNTRY[key]
    if _CZECH_HINT.search(name):
        return "Bohemia and Moravia"
    if _ENGLISH_HINT.search(name):
        return "England"
    return ""


def country_in(*texts: str) -> str:
    """The country a line of free text names, for a record that is cited for no located fact: a census citation
    ('…; Census Place: Two Rivers, Manitowoc, Wisconsin; Roll…') is in the United States, 'Quebec, Canada, Vital and
    Church Records' in Canada. The first text that names one decides; '' when none does (no guessing from a
    newspaper's title)."""
    for text in texts:
        if not text:
            continue
        for tok in re.split(r"[,;:()\[\]/]|\s[-–—]\s", text):
            key = fold(tok).strip(" .")
            if key in _US or key in _US_STATES:
                return "United States"
            if key in _COUNTRY:
                return _COUNTRY[key]
        low = fold(text)
        if re.search(r"\bunited states\b|\bu\.s\.(?!\w)", low):
            return "United States"
        if re.search(r"\b(?:canada|quebec|ontario)\b", low):
            return "Canada"
        if _CZECH_HINT.search(text):
            return "Bohemia and Moravia"
    return ""


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", fold(s)).strip("-") or "x"


def sentences(text: str) -> list[str]:
    """Split running text at sentence ends, keeping initials and abbreviations ("Mrs. G. A. Lund") whole."""
    out, start = [], 0
    for m in re.finditer(r"[.!?][”’\"')\]]*\s+(?=[A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ“‘\"(])", text or ""):
        chunk = text[start:m.end()].strip()
        bare = chunk.rstrip(".!?”’\"')]")
        last = bare.rsplit(None, 1)[-1].lstrip("(“‘\"'[").rstrip(".") if bare.split() else ""
        if len(last) <= 2 or last.lower() in {"mrs", "mr", "dr", "rev", "col", "capt", "st", "no", "jr", "sr", "co", "vol",
                                              "pp", "ave", "gen", "lt", "messrs", "prof", "hon", "wm", "geo", "chas",
                                              "jan", "feb", "mar", "apr", "aug", "sept", "sep", "oct", "nov", "dec"}:
            continue                      # an initial or an abbreviation, not the end of a sentence
        out.append(chunk)
        start = m.end()
    tail = (text or "")[start:].strip()
    if tail:
        out.append(tail)
    return out


def short_text(text: str, limit: int = 230) -> str:
    """The first sentence or two of a card's summary: what the index shows before anyone opens the card."""
    got = ""
    for s in sentences(text):
        if got and len(got) + 1 + len(s) > limit:
            break
        got = (got + " " + s).strip()
        if len(got) >= limit * 0.55:
            break
    if not got:
        got = (text or "").strip()
    if len(got) > limit + 40:
        got = got[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return got


def paragraphs(text: str, target: int = 520) -> list[str]:
    """A long run of researcher's detail as readable paragraphs: the words are untouched, only the breaks are new."""
    out, cur = [], ""
    for s in sentences(text):
        if cur and len(cur) + len(s) > target:
            out.append(cur)
            cur = s
        else:
            cur = (cur + " " + s).strip()
    if cur:
        out.append(cur)
    return out


# ----------------------------------------------------------------------------- #
# a life in a few sentences
# ----------------------------------------------------------------------------- #
def _when(date: dict | None) -> str:
    if not date or not date.get("year"):
        return ""
    y, mod = date["year"], date.get("modifier")
    if mod == "about":
        return f"about {y}"
    if mod == "before":
        return f"before {y}"
    if mod == "after":
        return f"after {y}"
    if mod in ("between", "from-to", "text"):
        return f"in {date.get('text') or y}" if mod != "text" else f"in {y}"
    if date.get("day") and date.get("month") and date.get("text"):
        return f"on {date['text']}"
    return f"in {date.get('text') or y}"


def _where(site, place_id) -> str:
    pl = site.places.get(place_id) if place_id else None
    if not pl:
        return ""
    town = town_of(pl["name"]) or site.town(place_id)
    parts = [x.strip() for x in pl["name"].split(",") if x.strip()]
    # "Cook, Illinois, USA" is a county, not a town: it reads better with its state ("in Cook, Illinois")
    if len(parts) == 3 and parts[0] == town and parts[0] != parts[1] and fold(parts[1]) in _US_STATES \
            and fold(parts[2]).strip(" .") in _US:
        town = f"{town}, {parts[1]}"
    return town


def _age(birth: dict | None, death: dict | None):
    b, d = (birth or {}), (death or {})
    if not b.get("year") or not d.get("year") or b.get("modifier") or d.get("modifier"):
        return None, False
    years = d["year"] - b["year"]
    if b.get("month") and d.get("month") and b.get("day") and d.get("day"):
        if (d["month"], d["day"]) < (b["month"], b["day"]):
            years -= 1
        return years, True
    return years, False


def brief(site, p: dict) -> str:
    """Born, came over, married, died: only what the page's own facts say, and nothing for the living."""
    if p.get("status") != "full":
        return ""
    he = {"M": "He", "F": "She"}.get(p.get("gender"))
    name = site.shown_name(p)
    first = (p["name"].get("call") or (p["name"].get("first") or name).split(" ")[0]) or name
    subj = lambda: he or first              # noqa: E731
    out = []
    birth = p.get("birth") or {}
    bdate, bplace = birth.get("date"), _where(site, birth.get("place"))
    groups = site.parent_groups(p)
    born_into = next((g for g in groups if g["label"] in ("Parents", "Parent")), None)
    parents = [r["person"] for r in (born_into or {}).get("parents", []) if not r["person"].get("minor")]
    child_word = {"M": "son", "F": "daughter"}.get(p.get("gender"), "child")
    of = (" and ".join(site.shown_name(x) for x in parents)) if parents else ""
    verb = "baptized" if birth.get("type") in ("Baptism", "Christening") else "born"
    if bdate and bdate.get("year"):
        s = f"{name} was {verb} {_when(bdate)}"
        if bplace:
            s += f" in {bplace}"
        if of:
            s += f", the {child_word} of {of}"
        out.append(s + ".")
    elif of:
        out.append(f"{name} was the {child_word} of {of}" + (f", born in {bplace}" if bplace else "") + ".")
    crossing = None
    for f in site.facts_of(p):
        t = f["event"]["type"]
        if t in ("Arrival", "Immigration") and (f["date"] or {}).get("year"):
            crossing = f
            break
    if crossing:
        port = _where(site, crossing["event"].get("place"))
        out.append(f"{subj()} arrived{' at ' + port if port else ''} in {crossing['date']['year']}.")
    kids, weddings = 0, []
    for fid in p.get("families", []):
        f = site.families.get(fid)
        if not f:
            continue
        kids += len(f.get("children", []))
        sp = site.spouse_in(f, p["id"])
        if not sp or sp.get("minor"):
            continue
        m = f.get("marriage") if f.get("status") == "full" else None
        when = _when((m or {}).get("date"))
        where = _where(site, (m or {}).get("place"))
        if when:
            weddings.append((((m or {}).get("date") or {}).get("sort") or 0,
                             f"married {site.shown_name(sp)} {when}{' in ' + where if where else ''}"))
    for i, (_sort, words) in enumerate(sorted(weddings)):
        out.append(f"{subj()} {'later ' if i else ''}{words}.")
    if kids > 1:          # one child on record is usually just the line this tree follows, not the whole family
        n = NUMBER_WORDS[kids] if kids < len(NUMBER_WORDS) else str(kids)
        out.append(f"{n.capitalize()} children are on record.")
    death = p.get("death") or {}
    ddate, dplace = death.get("date"), _where(site, death.get("place"))
    if ddate and ddate.get("year"):
        verb = "was buried" if death.get("type") in ("Burial", "Cremation") else "died"
        s = f"{subj()} {verb} {_when(ddate)}"
        if dplace:
            s += f" in {dplace}"
        age, exact = _age(bdate, ddate)
        if age is not None and 0 <= age <= 110 and verb == "died" and birth.get("type") == "Birth":
            s += f", aged {age}" if exact else f", aged about {age}"
        out.append(s + ".")
    return " ".join(out) if len(out) > 1 else ""


# ----------------------------------------------------------------------------- #
# search
# ----------------------------------------------------------------------------- #
def search_index(site, lines: list, stories: dict | None, board: list, groups: list, docs: list | None = None) -> dict:
    colors = [ln["color"] for ln in lines]
    people = []
    for p in sorted(site.people.values(), key=lambda p: fold(p["name"]["sort"])):
        if p.get("minor"):
            continue                                   # a child under 18 has no name here and no page
        shown = site.shown_name(p)
        full = p.get("status") == "full"
        extra = set()
        for a in ([p["name"]] + list(p.get("alt_names") or [])) if full else [p["name"]] + site.married_names(p):
            for k in ("display", "nick", "call"):
                if a.get(k):
                    extra.add(a[k])
        extra.discard(shown)
        years = ""
        if full:
            b, d = (p.get("birth") or {}).get("year"), (p.get("death") or {}).get("year")
            years = f"{b or '?'}–{d or '?'}" if (b or d) else ""
        color = site.line_of(p)
        people.append([p["id"], shown, years, colors.index(color) if color in colors else -1, " ".join(sorted(extra)),
                       0 if full else 1])
    places = [[g["anchor"], g["town"], g["country"], g["events"]] for c in groups for g in c["towns"]]
    sources = [[s["id"], s["title"], len(s.get("citations", []))] for s in site.sources.values() if s.get("title")]
    sources.sort(key=lambda r: -r[2])
    pages = []
    for ln in lines:
        pages.append([f"/line/{ln['slug']}/", ln["title"], "line"])
    for sec in (stories or {}).get("sections", []) if stories else []:
        url = f"/stories/{sec['id']}/"
        pages.append([url, sec["heading"], "story"])
        for e in sec.get("entries") or []:
            if e.get("title"):
                pages.append([url, e["title"], "story"])
        for e in sec.get("places") or []:
            if e.get("heading"):
                pages.append([url, e["heading"], "story"])
        for row in sec.get("rows") or []:
            if row and row[0]:
                pages.append([url, f"{row[0]} — {row[1]}" if len(row) > 1 and row[1] else row[0], "story"])
    for it in board:
        pages.append([f"/research/{it['id']}/", f"{it['id']} · {it['title']}", "research"])
    # the archive's records: [id, title, year, kind, the first people it names, what there is to see, the town].
    # Every one is a record of people shown in full; the names are the ones their own pages carry
    records = [[a["id"], a["title"], a["year"] or "", a["kind_label"],
                ", ".join(site.shown_name(p) for p in a["people"][:3]), a["flags"], a["town"]] for a in docs or []]
    return {"colors": colors, "people": people, "places": places, "sources": sources, "pages": pages, "docs": records}


# ----------------------------------------------------------------------------- #
# on this day
# ----------------------------------------------------------------------------- #
def days_index(site) -> dict:
    """{"MM-DD": [[year, kind, id, name, colour], …]} for people shown in full, exact dates only.
    kind: b born, d died, m married (the id is then the family's, the name both partners')."""
    days = collections.defaultdict(list)
    for p in site.people.values():
        if p.get("status") != "full":
            continue
        for key, kind in (("birth", "b"), ("death", "d")):
            v = p.get(key) or {}
            d = v.get("date") or {}
            if d.get("day") and d.get("month") and d.get("year") and not d.get("modifier") and v.get("type") in ("Birth", "Death"):
                days[f"{d['month']:02d}-{d['day']:02d}"].append([d["year"], kind, p["id"], site.shown_name(p), site.line_of(p)])
    for f in site.families.values():
        if f.get("status") != "full":
            continue
        d = (f.get("marriage") or {}).get("date") or {}
        fa, mo = site.people.get(f.get("father") or ""), site.people.get(f.get("mother") or "")
        if d.get("day") and d.get("month") and d.get("year") and not d.get("modifier") and fa and mo \
                and fa.get("status") == "full" and mo.get("status") == "full":
            days[f"{d['month']:02d}-{d['day']:02d}"].append(
                [d["year"], "m", f["id"], f"{site.shown_name(fa)} and {site.shown_name(mo)}", site.line_of(fa)])
    return {k: sorted(v) for k, v in sorted(days.items())}


# ----------------------------------------------------------------------------- #
# places, one entry per town
# ----------------------------------------------------------------------------- #
def place_groups(site) -> list:
    """[{country, towns:[{town, anchor, events, lat, long, records:[{place, n}]}]}] — the database keeps a place
    record for every spelling ("Two Rivers, Wisconsin", "Two Rivers, Manitowoc County, Wisconsin, USA"); the index
    shows the town once, with its records under it."""
    towns = collections.OrderedDict()
    for pl in site.places.values():
        name = pl.get("display") or pl["name"]
        town = town_of(pl["name"]) or pl["name"]
        country = country_of(name)
        key = (country, fold(town))
        t = towns.setdefault(key, {"town": town, "country": country, "records": [], "events": 0, "lat": None, "long": None})
        n = len(site.place_events.get(pl["id"], []))
        t["records"].append({"place": pl, "n": n})
        t["events"] += n
        if t["lat"] is None and pl.get("lat") not in (None, "") and pl.get("long") not in (None, ""):
            t["lat"], t["long"] = pl["lat"], pl["long"]
    by_country = collections.defaultdict(list)
    used = set()
    for (country, _k), t in towns.items():
        t["records"].sort(key=lambda r: (-r["n"], fold(r["place"]["name"])))
        t["town"] = town_of(t["records"][0]["place"]["name"]) or t["town"]      # the spelling of the most used record
        anchor = slug(f"{t['town']}-{country}" if country else t["town"])
        while anchor in used:
            anchor += "-2"
        used.add(anchor)
        t["anchor"] = anchor
        by_country[country].append(t)
    order = COUNTRY_ORDER + sorted(c for c in by_country if c and c not in COUNTRY_ORDER) + [""]
    out = []
    for c in order:
        if c in by_country:
            ts = sorted(by_country[c], key=lambda t: fold(t["town"]))
            out.append({"country": c or "Not yet placed in a country", "towns": ts,
                        "events": sum(t["events"] for t in ts), "anchor": slug(c or "elsewhere")})
    return out


# ----------------------------------------------------------------------------- #
# the research board
# ----------------------------------------------------------------------------- #
# who signs research notes; site/config.json "researchers" replaces this list
RESEARCHERS = ("karel", "annie", "woodside", "parish", "konecny", "toepel", "chill", "morris", "mayflower", "gsmd")
_NOTE_HEAD = re.compile(r"^\s*(\d{4}-\d{2}-\d{2})\b[ \t]*(?:\(([^()\n]{1,40})\)[ \t]*(:)?)?")
# the researcher's own job label at the head of a note ("Harvest job H079 (17 Dec, extra run)."): left out of the
# short form shown on a card, where a run of notes from one job would otherwise all begin alike
_JOB_HEAD = re.compile(r"^Harvest jobs?\s+H\d+(?:\s*[/,&+-]\s*H?\d+)*\s*(?:\([^()]*\))?\s*[.:;,]?\s+", re.I)
# the applier's note on a `rate` proposal, "2026-12-22 (karel): rated record, 3 (high). …": the rating pass goes
# through hundreds of old citations and would mark every question as worked on while none of them moved
_RATING = re.compile(r"^rated\s+(?:record|index|compiled|tree|oral|ai-draft)\s*,\s*[0-4]\b", re.I)


def research_note(n: dict | None, researchers=RESEARCHERS) -> dict | None:
    """A note that records research done on a day, or None.

    It is of type Research and begins with a date: "2026-12-13 (karel): Read the …". Where the date is followed by
    a name tag, "(karel):" or "(karel, woodside):", one of the names must be on the researcher list; a dated
    research note with no tag counts as well. Never counted: the checker's own notes ("Validator (…): …"), the
    note the applier leaves when a citation is rated ("… rated record, 3 (high). …"), and a transcript, a citation
    note or a person note, whatever it begins with."""
    if not n or not (n.get("type") or "").lower().startswith("research"):
        return None
    text = (n.get("text") or "").strip()
    m = _NOTE_HEAD.match(text)
    if not m:
        return None
    try:
        dt.date.fromisoformat(m.group(1))
    except ValueError:
        return None
    names = []
    if m.group(2):
        on_list = {str(r).lower() for r in researchers}
        names = list(dict.fromkeys(w for w in re.findall(r"[^\W\d_]+", m.group(2).lower()) if w in on_list))
        if m.group(3) and not names:
            return None                               # signed, by someone who is not a researcher here
    signed = bool(names) or bool(m.group(3))          # "(karel):" is a signature; "(evening)" is part of the note
    body = re.sub(r"\s*Tier:\s*[\w-]+\s*$", "", text).strip()
    body = re.sub(r"^\s*[:—–-]?\s*", "", body[m.end() if signed else m.end(1):], count=1)
    if body.lower().startswith("validator") or _RATING.match(body):
        return None
    who = ", ".join(names)
    body = _JOB_HEAD.sub("", body, count=1) or body
    return {"date": m.group(1), "who": who, "text": short_text(body, 420), "id": n.get("id")}


def note_words(n: dict | None, dated=False) -> int:
    """How many words a note runs to. dated: a research note's own words, without the date and the name it begins with."""
    text = ((n or {}).get("text") or "").strip()
    if dated:
        m = _NOTE_HEAD.match(text)
        text = text[m.end():] if m else text
    return len(text.split())


def research_notes(site, researchers=RESEARCHERS, title=None) -> dict:
    """{person id: [research notes about them]}: the dated research notes on the person, and those on a citation
    that cites the person, one of their events, or a family they head. Each row links to where the note is shown;
    `title` tidies a source's title for the link's text.

    Notes on an event or a family itself are not read: the only ones there are the applier's own record of a
    merge or a correction, and the research behind a correction is on its citation."""
    title = title or (lambda t: re.sub(r"</?i>", "", t or "", flags=re.I).strip())
    out = collections.defaultdict(list)
    full = {pid for pid, p in site.people.items() if p.get("status") == "full"}

    def rows_on(obj: dict) -> list:
        return [r for r in (research_note(site.notes.get(nid), researchers) for nid in obj.get("notes") or []) if r]

    def heads(fid) -> set:
        f = site.families.get(fid) or {}
        return {x for x in (f.get("father"), f.get("mother")) if x}

    def of_event(e: dict) -> set:
        who = {x.get("person") for x in e.get("participants") or []
               if (x.get("role") or "Primary") == "Primary"}                # theirs, not one they witnessed
        for x in e.get("families") or []:
            who |= heads(x.get("family"))
        return who

    def file(who, rows, href, on, label):
        for pid in sorted(x for x in who if x in full):
            out[pid].extend({**r, "href": href, "on": on, "label": label} for r in rows)

    for pid in sorted(full):
        file({pid}, rows_on(site.people[pid]), f"/person/{pid}/#notes", "person", "note on the person")
    for c in site.citations.values():
        rows = rows_on(c)
        if not rows:
            continue
        who = set()
        for o in c.get("cited_by") or []:
            if o.get("type") == "person":
                who.add(o.get("id"))
            elif o.get("type") == "family":
                who |= heads(o.get("id"))
            elif o.get("type") == "event":
                who |= of_event(site.events.get(o.get("id")) or {})
        src = site.sources.get(c.get("source")) or {}
        label = title(src.get("title") or "") or "note on a source"
        if len(label) > 80:
            label = label[:78].rsplit(" ", 1)[0].rstrip(",;:") + "…"
        file(who, rows, f"/citation/{c['id']}/", "citation", label)
    return out


def _day(iso: str | None) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(iso)[:10]) if iso else None
    except ValueError:
        return None


def short_date(day: dt.date, today: dt.date) -> str:
    return day.strftime("%-d %b") if day.year == today.year else day.strftime("%-d %b %Y")


def staleness(worked: str | None, today: dt.date, status: str = "open", done: str | None = None) -> dict:
    """How long since research was last done on a question, as the label a card shows.
    Up to a week: "Worked 3d ago". Up to 30 days: "Quiet 19d". Longer: "Stale: 51d". Never: "Not yet worked"."""
    if status == "done":
        d = _day(done)
        return {"cls": "settled", "label": f"Settled {short_date(d, today)}" if d else "Settled", "days": None}
    day = _day(worked)
    if not day:
        return {"cls": "never", "label": "Not yet worked", "days": None}
    days = max(0, (today - day).days)
    if days <= 7:
        return {"cls": "fresh", "label": "Worked today" if days == 0 else f"Worked {days}d ago", "days": days}
    if days <= 30:
        return {"cls": "quiet", "label": f"Quiet {days}d", "days": days}
    return {"cls": "stale", "label": f"Stale: {days}d", "days": days}


# every field of a card that a page shows; the living-name check reads them all
CARD_TEXT = ("title", "summary", "short", "detail", "ask", "owner", "last_worked_by", "deciding_record")
NEGATIVE_TEXT = ("source", "years", "query")
# what a negative finding's control search says about it: (class, label, what that means)
CONTROL = {True: ("ok", "Control search passed", "a search for a name the index is known to hold found it, so the "
                  "empty result means something"),
           False: ("fail", "Control search failed", "a search for a name the index should hold found nothing either, "
                   "so the empty result says nothing: the index may not cover these years or this place"),
           None: ("none", "No control search recorded", "nobody noted whether the index covers these years and this place")}


def card_text(it: dict) -> str:
    """Every word of a research card that a page shows, lower-cased, for the living-name check: the fields in
    CARD_TEXT and what each negative finding says was searched."""
    parts = [str(it.get(k) or "") for k in CARD_TEXT]
    negs = it.get("negatives")
    for n in negs if isinstance(negs, list) else []:
        if isinstance(n, dict):
            parts += [str(n.get(k) or "") for k in NEGATIVE_TEXT]
    return " ".join(parts).lower()


def _one_line(v) -> str:
    return " ".join(str(v).split()) if isinstance(v, (str, int)) and not isinstance(v, bool) else ""


def card_negatives(it: dict, latest_ok: str, warn=None) -> list:
    """The card's negative findings (`negatives`), checked and newest first: searches that were run and found
    nothing, so that nobody runs them again. Each is {"date", "date_txt", "source", "years", "query", "control"}.

    An entry needs a date (YYYY-MM-DD, not later than tomorrow) and a source; `control_ok` is true, false or null.
    One that is not shaped so is dropped and the build log says why: a pull request with one fails its check,
    the nightly build goes on without it."""
    raw = it.get("negatives")
    if raw is None:
        return []
    cid = it.get("id")

    def drop(what: str, why: str):
        if warn is not None:
            warn.append(f"board {cid}: {what} dropped — {why}")

    if not isinstance(raw, list):
        drop("negatives", "it must be a list of searches, each with a date and a source")
        return []
    out = []
    for i, n in enumerate(raw, 1):
        if not isinstance(n, dict):
            drop(f"negative {i}", "it is not an entry with a date and a source")
            continue
        date, source = n.get("date"), _one_line(n.get("source"))
        if not (isinstance(date, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", date) and _day(date)):
            drop(f"negative {i}", f"its date is not YYYY-MM-DD: {date!r}")
            continue
        if date > latest_ok:
            drop(f"negative {i}", f"it is dated {date}, which has not come yet")
            continue
        if not source:
            drop(f"negative {i}", "it does not say what was searched (source)")
            continue
        control = n.get("control_ok")
        if control not in (True, False, None) or isinstance(control, (int, float)) and not isinstance(control, bool):
            drop(f"negative {i}", f"control_ok is {control!r}; it is true, false or null")
            continue
        out.append({"date": date, "date_txt": _day(date).strftime("%-d %b %Y"), "source": source,
                    "years": _one_line(n.get("years")), "query": _one_line(n.get("query")), "control": CONTROL[control][0],
                    "control_label": CONTROL[control][1]})
    out.sort(key=lambda n: n["date"], reverse=True)
    return out


def avenues(negatives: list) -> int:
    """How many different searches a card has logged as coming up empty: its negative findings counted by what
    was searched, leaving out any whose control search failed (an index that does not cover the place says
    nothing). A gap in the tree is not called a brick wall on fewer than five."""
    return len({fold(n["source"]) for n in negatives if n["control"] != "fail"})


def enrich_board(site, board: list, flagged: dict, notes: dict | None = None, card_dates: dict | None = None,
                 today: dt.date | None = None) -> None:
    """Adds to each card: short (the index line), paras (its detail in paragraphs), latest (the newest research
    notes about its people), flags (facts the checker flagged on them), negs and avenues (its searches that found
    nothing, checked, and how many different ones), deciding (the record that would settle it), and two dates.

    worked: when research was last done. The newest dated research note about the card's people, or the card's
    own last_worked, or the date of its newest negative finding, whichever is latest. Never the export time, a
    database timestamp or the file's date.
    updated: when the card's own entry last changed, from git (card_dates), or its `updated` field if later."""
    today = today or dt.date.today()
    notes = research_notes(site) if notes is None else notes
    card_dates = card_dates or {}
    latest_ok = (today + dt.timedelta(days=1)).isoformat()      # a day's grace for a researcher east of the server
    warn, told = getattr(site, "warnings", None), set()

    def too_late(what: str, date: str) -> bool:
        """A date after tomorrow is a slip of the keyboard; counting it would keep a card "worked today" for good."""
        if date <= latest_ok:
            return False
        if warn is not None and what not in told:
            told.add(what)
            warn.append(f"{what} is dated {date}, which has not come yet: not counted as work on any question")
        return True

    for it in board:
        it["short"] = it.get("short") or short_text(it.get("summary") or "")
        it["paras"] = paragraphs(it.get("detail") or "")
        rows, ids = [], set()
        for p in it.get("people") or []:
            for n in notes.get(p["id"], []):
                if n["id"] not in ids and not too_late(f"research note {n['id']}", n["date"]):
                    ids.add(n["id"])                 # one note can be about several people on the card
                    rows.append({**n, "person": p})
        rows.sort(key=lambda x: (x["date"], x["on"] == "person", str(x["id"])), reverse=True)
        seen, uniq = set(), []
        for n in rows:                               # the same text is often filed on both partners of a couple
            k = n["text"][:160]
            if k not in seen:
                seen.add(k)
                uniq.append(n)
        for n in uniq:
            n["date_txt"] = _day(n["date"]).strftime("%-d %b %Y")
        it["latest"], it["latest_more"] = uniq[:6], max(0, len(uniq) - 6)
        it["flags"] = [{"person": p, "facts": flagged[p["id"]]} for p in it.get("people") or [] if flagged.get(p["id"])]

        worked, by = (uniq[0]["date"], uniq[0]["who"]) if uniq else (None, "")
        own = _day(it.get("last_worked"))
        if it.get("last_worked") and not own and warn is not None:
            warn.append(f"board {it.get('id')}: last_worked is not a date (YYYY-MM-DD): {it.get('last_worked')!r}")
        if own and too_late(f"board {it.get('id')}: last_worked", own.isoformat()):
            own = None
        if own and (not worked or own.isoformat() > worked):
            worked, by = own.isoformat(), str(it.get("last_worked_by") or "").strip().lower()
        # a search that found nothing is research done on its day
        it["negs"] = card_negatives(it, latest_ok, warn)
        it["avenues"] = avenues(it["negs"])
        if it["negs"] and (not worked or it["negs"][0]["date"] > worked):
            worked, by = it["negs"][0]["date"], ""
        deciding = it.get("deciding_record")
        it["deciding"] = _one_line(deciding) if isinstance(deciding, str) else ""
        if deciding is not None and not it["deciding"] and warn is not None:
            warn.append(f"board {it.get('id')}: deciding_record dropped — it is one line of text naming the record that "
                        f"would settle the question")
        it["worked"], it["worked_by"] = worked, by
        it["worked_txt"] = _day(worked).strftime("%-d %b %Y") if worked else ""
        changed = max([d for d in (_day(card_dates.get(str(it.get("id")))), _day(it.get("updated"))) if d], default=None)
        it["changed"] = changed.isoformat() if changed else None
        it["changed_txt"] = changed.strftime("%-d %b %Y") if changed else ""
        it["changed_short"] = short_date(changed, today) if changed else ""
        it["stale"] = staleness(worked, today, it.get("status") or "open", it.get("done"))


# ----------------------------------------------------------------------------- #
# the edge of the tree: parents still to find on the direct line
# ----------------------------------------------------------------------------- #
# What a researcher can say of a gap, in the words of the method these came from. The first four say why nobody
# is there yet; the last three say that somebody has been found and how sure that is, before they are added.
FRONTIER = collections.OrderedDict([
    ("unassessed", ("Not yet looked at", "nobody has judged this gap yet")),
    ("open", ("Open", "there are leads to follow")),
    ("stalled", ("Stalled", "no way forward for now")),
    ("brick_wall", ("Brick wall", "a documented dead end: at least five different searches are logged on the question’s "
                    "card, and each came up empty. Until five are logged the gap is shown as stalled")),
    ("disputed", ("Disputed", "a parent has been proposed, and the case is contested")),
    ("probable", ("Probable", "the records point to a parent, but no original record says so yet")),
    ("confirmed", ("Confirmed", "an original record names the parent; adding them to the tree is all that is left")),
])
WALL_AVENUES = 5
_GENERATIONS = {1: "Parents", 2: "Grandparents", 3: "Great-grandparents"}


def generation_name(g: int) -> str:
    return _GENERATIONS.get(g) or f"{g - 2}× great-grandparents"


def frontier(site, slots: list, raw, board: list) -> dict:
    """What /research/frontier/ shows: every direct ancestor with a father or mother still to find (`slots`, from
    checks.open_slots), the nearest generation first, and for each gap what the researchers say of it.

    `raw` is content/research/frontier.json as read, or None: {"items": [{"person": "I0387", "father": "probable",
    "mother": "probable", "card": "R39", "note": "…"}]}. A gap nobody has listed is `unassessed`. The research
    cards that are open on the person are linked without anyone listing them.

    An entry that is not shaped so, names nobody on the site, or names a living person in its note is dropped,
    and the build log says why (a pull request with one fails its check; the nightly build goes on). An entry
    that no longer applies (the parent has been found, the person is no longer on the direct line) is only
    reported. Nothing here is ever said about a living person: `slots` holds only people shown in full."""
    warn = site.warnings.append
    entries, order = {}, []
    if raw is not None and site.names_child("research/frontier.json"):
        warn("frontier: dropped — frontier.json names a child under 18 (the export report says where)")
        raw = None
    items = raw.get("items") if isinstance(raw, dict) else None
    if raw is not None and not isinstance(items, list):
        warn("frontier: dropped — frontier.json holds one list, called items")
    for i, e in enumerate(items if isinstance(items, list) else [], 1):
        pid = e.get("person").strip() if isinstance(e, dict) and isinstance(e.get("person"), str) else ""
        if not pid:
            warn(f"frontier entry {i}: dropped — it does not say which person (a Gramps id)")
            continue
        given = {k: e[k] for k in ("father", "mother") if k in e}
        bad = [f"{k} is {v!r}" for k, v in given.items() if not isinstance(v, str) or v not in FRONTIER]
        if pid in entries:
            warn(f"frontier {pid}: dropped — listed twice; the first entry is the one used")
        elif not given:
            warn(f"frontier {pid}: dropped — it gives no status for the father or the mother")
        elif bad:
            warn(f"frontier {pid}: dropped — {' and '.join(bad)}; a status is one of {', '.join(FRONTIER)}")
        elif pid not in site.people:
            warn(f"frontier {pid}: dropped — there is no such person on the site")
        elif e.get("note") is not None and not isinstance(e["note"], str):
            warn(f"frontier {pid}: dropped — its note is not text")
        elif any(n in (e.get("note") or "").lower() for n in site.living_names):
            warn(f"frontier {pid}: dropped — its note names a living person")
        else:
            entries[pid] = e
            order.append(pid)

    by_id = {str(it.get("id")): it for it in board}
    open_on = collections.defaultdict(list)           # the cards still open that list the person
    for it in board:
        if it.get("status") != "done":
            for p in it.get("people") or []:
                open_on[p["id"]].append(it)
    rows, used = [], set()
    for s in slots:
        pid = s["person"]
        e = entries.get(pid) or {}
        used.add(pid)
        status = {k: e.get(k, "unassessed") for k in s["missing"]}
        for k in ("father", "mother"):
            if k in e and k not in s["missing"]:
                warn(f"frontier {pid}: the {k} is on record now, so the status given for that gap is no longer used")
        named = by_id.get(str(e["card"]).strip()) if e.get("card") else None
        if e.get("card") and not named:
            warn(f"frontier {pid}: card {str(e['card'])!r} is not on the board, so it is not linked")
        cards = ([named] if named else []) + [c for c in open_on.get(pid, []) if c is not named]
        logged = named.get("avenues", 0) if named else 0
        # a gap is not called a brick wall until five different searches are logged on its card: until then it
        # is shown as stalled, and the page says how many there are
        short = "brick_wall" in status.values() and logged < WALL_AVENUES
        if short:
            warn(f"frontier {pid}: marked a brick wall with {logged} of {WALL_AVENUES} different searches logged"
                 + (f" on {named.get('id')}" if named else " (it names no card to log them on)") + "; shown as stalled")
            status = {k: ("stalled" if v == "brick_wall" else v) for k, v in status.items()}
        rows.append({"person": site.people[pid], "gen": s["gen"], "missing": s["missing"], "status": status,
                     "labels": {k: FRONTIER[v][0] for k, v in status.items()},
                     "same": len(set(status.values())) == 1, "cards": cards,
                     "note": _one_line(e.get("note") or ""), "deciding": (named or {}).get("deciding") or "",
                     # how many searches are logged: always said of a gap marked a brick wall, elsewhere when there are some
                     "logged": logged if short or logged else None, "short_of_wall": short})
    for pid in order:
        if pid not in used:
            warn(f"frontier {pid}: not used — not a direct ancestor shown in full with a parent still to find")
    gens = []
    for r in rows:
        if not gens or gens[-1]["gen"] != r["gen"]:
            gens.append({"gen": r["gen"], "name": generation_name(r["gen"]), "rows": [], "slots": 0})
        gens[-1]["rows"].append(r)
        gens[-1]["slots"] += len(r["missing"])
    shown, opened = 0, 0                             # the nearest generations open; the rest fold away
    for g in gens:
        g["open"] = opened < 2 or shown + len(g["rows"]) <= 30
        if g["open"]:
            shown += len(g["rows"])
            opened += 1
        else:
            shown = 10 ** 6                          # once one is folded, so is every one behind it
    count = collections.Counter(v for r in rows for v in r["status"].values())
    return {"rows": rows, "gens": gens, "people": len(rows), "slots": sum(len(r["missing"]) for r in rows),
            "judged": sum(n for k, n in count.items() if k != "unassessed"),
            "by_status": [{"key": k, "label": FRONTIER[k][0], "what": FRONTIER[k][1], "n": count.get(k, 0)} for k in FRONTIER],
            "wall": WALL_AVENUES}


def coverage(site, lines: list) -> list:
    """Per line: people shown in full, their facts, how many carry a source, how many rest on a record read from
    its image, and how many the checker flagged."""
    rows = []
    seen_colors = set()
    for ln in lines:
        color = ln["color"]
        if color in seen_colors:          # two lines can share a colour (Morris borrows Wood's on older configs)
            continue
        seen_colors.add(color)
        people = [p for p in site.people.values() if p.get("status") == "full" and site.line_of(p) == color]
        facts = sourced = record = flagged = 0
        for p in people:
            for f in site.facts_of(p):
                facts += 1
                if f["citations"]:
                    sourced += 1
                    if f["citations"][0]["tier"] == "record":
                        record += 1
                if f["review"][0] == "needs" or any(r["review"][0] == "needs" for r in f["citations"]):
                    flagged += 1
        if people:
            rows.append({"line": ln, "people": len(people), "facts": facts, "sourced": sourced, "record": record,
                         "flagged": flagged, "pct": round(100 * sourced / facts) if facts else 0,
                         "pct_record": round(100 * record / facts) if facts else 0})
    return rows


# ----------------------------------------------------------------------------- #
# by the numbers
# ----------------------------------------------------------------------------- #
def numbers(site, lines: list) -> dict:
    full = [p for p in site.people.values() if p.get("status") == "full"]
    crossings = []
    for p in full:
        found = collections.defaultdict(list)
        for f in site.facts_of(p):
            t = f["event"]["type"]
            if t in ARRIVALS and (f["date"] or {}).get("year") and f.get("role") in (None, "Primary"):
                # an event's description often carries its own citation after " | Source:"; the page links the person
                text = re.split(r"\s*\|\s*Source:", f["description"] or "", maxsplit=1)[0].strip()
                found[ARRIVALS[t]].append({"person": p, "date": f["date"], "verb": ARRIVALS[t], "place": f["place"],
                                           "town": _where(site, f["event"].get("place")), "text": text,
                                           "sort": f["date"].get("sort") or 0, "exact": bool(f["date"].get("day"))})
        for verb, rows in found.items():
            # a passenger list gives the day and the port; a census or an obituary gives a year, often a different
            # one. The dated crossing is the row; the other years are said beside it, not listed as more crossings.
            exact = [r for r in rows if r["exact"]] or sorted(rows, key=lambda r: (not r["town"], not r["text"], r["sort"]))[:1]
            keep, seen = [], set()
            for r in sorted(exact, key=lambda r: r["sort"]):
                if r["date"].get("text") not in seen:
                    seen.add(r["date"].get("text"))
                    keep.append(r)
            years = {r["date"]["year"] for r in keep}
            other = sorted({r["date"]["year"] for r in rows} - years)
            if other:
                keep[0]["also"] = other
            crossings.extend(keep)
    crossings.sort(key=lambda c: (c["sort"], fold(c["person"]["name"]["sort"])))
    lives = []
    for p in full:
        b, d = p.get("birth") or {}, p.get("death") or {}
        age, exact = _age(b.get("date"), d.get("date"))
        if age is not None and 0 < age <= 110 and b.get("type") == "Birth" and d.get("type") == "Death":
            lives.append({"person": p, "age": age, "exact": exact})
    lives.sort(key=lambda r: (-r["age"], fold(r["person"]["name"]["sort"])))
    fams = []
    for f in site.families.values():
        n = len(f.get("children", []))
        fa, mo = site.people.get(f.get("father") or ""), site.people.get(f.get("mother") or "")
        if n >= 6 and (fa or mo) and all((x or {}).get("status") == "full" for x in (fa, mo) if x):
            first = min(((site.people.get(c["ref"]) or {}).get("birth") or {}).get("year") or 9999 for c in f["children"])
            fams.append({"family": f, "father": fa, "mother": mo, "n": n, "from": None if first == 9999 else first})
    fams.sort(key=lambda r: (-r["n"], r["from"] or 9999))
    names = {"M": collections.Counter(), "F": collections.Counter()}
    for p in full:
        g = p.get("gender")
        given = fold((p["name"].get("first") or "").split(" ")[0]).capitalize()
        if g in names and len(given) > 1:
            names[g][(p["name"].get("first") or "").split(" ")[0]] += 1
    born = collections.Counter()
    for p in full:
        pl = site.places.get((p.get("birth") or {}).get("place") or "")
        if pl:
            born[country_of(pl.get("display") or pl["name"]) or "Elsewhere"] += 1
    half = collections.Counter()
    for p in full:
        y = (p.get("birth") or {}).get("year")
        if y and 1500 <= y < 2050:
            half[y - y % 50] += 1
    spans = [{"from": y, "n": half[y]} for y in sorted(half)]
    top = max((s["n"] for s in spans), default=1)
    for s in spans:
        s["pct"] = round(100 * s["n"] / top)
    earliest = []
    for ln in lines:
        st = next((s for s in reversed(ln["stations"]) if s["person"].get("status") == "full"), None)
        if st:
            earliest.append({"line": ln, "person": st["person"], "gen": st["gen"]})
    born_rows = sorted(born.items(), key=lambda kv: (kv[0] == "Elsewhere", -kv[1]))
    btop = max((n for _c, n in born_rows), default=1)
    return {"crossings": crossings, "lives": lives[:12], "families": fams[:8],
            "names": {g: c.most_common(8) for g, c in names.items()},
            "born": [{"country": c, "n": n, "pct": round(100 * n / btop)} for c, n in born_rows],
            "spans": spans, "earliest": earliest, "dated": sum(half.values())}


# ---- the narrated tour (site/tour.json): the words of the video overview, "Start here", a caption at a time ------

def _clock(sec: float) -> str:
    sec = int(sec)
    return f"{sec // 60}:{sec % 60:02d}"


def _vtt_time(sec: float) -> str:
    ms = max(0, round(sec * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}.{ms % 1000:03d}"


def tour_view(data: dict, has_film: bool, names_living=None, warn=None) -> dict | None:
    """The tour as the pages want it, or None when there is nothing to show.

    site/tour.json: {"seconds": the film's length, "made": "YYYY-MM-DD", "width", "height", "parts": [{"title",
    "links": [[address, words]], "lines": [{"t": the second it is spoken at, "en": ..., "cs": ...}]}]}.
    A part's text is its lines joined, so the page reads the same with the sound off and with no film at all.
    The words are checked like any other text on the site: if a line names a living relative the whole tour is
    left out, page, button and Menu entry, and the build says so. With no video (no static/video/tour.mp4, or no
    times in the file) the page still has the words, and nothing on it promises a video. ("film" in the names
    here is the same thing: the pages call it a video.)

    "blurb" and "blurb_seen" are the words under the two names of the way in: "Start here" for a newcomer and
    "Site overview" once the browser has opened it (templates/_macros.html, tourbtn)."""
    warn = warn or (lambda _m: None)
    parts = []
    for i, p in enumerate(data.get("parts") or [], 1):
        lines = [ln for ln in p.get("lines") or [] if (ln.get("en") or "").strip()]
        if not p.get("title") or not lines:
            warn(f"site/tour.json: part {i} has no title or no words: the tour is left out")
            return None
        for ln in lines:
            for lang in ("en", "cs"):
                if names_living and names_living(ln.get(lang) or ""):
                    warn(f"site/tour.json: part {i} names a living relative ({lang}): the tour is left out")
                    return None
        parts.append({"n": i, "title": p["title"], "links": [list(x) for x in p.get("links") or []], "lines": lines,
                      "text": " ".join(ln["en"].strip() for ln in lines),
                      "text_cs": " ".join((ln.get("cs") or "").strip() for ln in lines if (ln.get("cs") or "").strip()),
                      "start": float(lines[0].get("t") or 0)})
    if not parts:
        return None
    seconds = float(data.get("seconds") or 0)
    times = [ln.get("t") for p in parts for ln in p["lines"]]
    timed = seconds > 0 and all(isinstance(t, (int, float)) for t in times) and all(a < b for a, b in zip(times, times[1:])) \
        and times[-1] < seconds
    if has_film and not timed:
        warn("site/tour.json: the film is there but the words have no usable times: the page shows the words only")
    film = bool(has_film and timed)
    for p in parts:
        p["clock"] = _clock(p["start"]) if film else ""
    minutes = round(seconds / 60) if film else 0
    word = NUMBER_WORDS.get(minutes, str(minutes)) if minutes > 1 else "one"
    return {"parts": parts, "film": film, "seconds": seconds if film else 0, "made": data.get("made") or "",
            "minutes": minutes,
            "blurb": f"{'an' if word in ('eight', 'eleven', '18') else 'a'} {word}-minute video overview" if film else "a short guide",
            "blurb_seen": (f"about {minutes} minutes" if minutes > 1 else "about a minute") if film else "a short guide",
            "width": int(data.get("width") or 780), "height": int(data.get("height") or 1688),
            "length": f"{NUMBER_WORDS.get(minutes, minutes)} minutes" if minutes > 1 else "a minute",
            "has_cs": all(p["text_cs"] for p in parts)}


NUMBER_WORDS = {2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine", 10: "ten",
                11: "eleven", 12: "twelve", 13: "thirteen", 14: "fourteen", 15: "fifteen"}


def tour_vtt(view: dict, lang: str) -> str:
    """The captions for the film, as a WebVTT file: each line from the second it is spoken to the next line's
    start, and never longer than nine seconds, so a caption is gone by the time the voice has moved on."""
    cues = [(ln["t"], (ln.get(lang) or "").strip()) for p in view["parts"] for ln in p["lines"]]
    out = ["WEBVTT", ""]
    for i, (t, text) in enumerate(cues):
        if not text:
            continue
        end = min(cues[i + 1][0] - 0.05 if i + 1 < len(cues) else view["seconds"], t + 9.0)
        out += [str(i + 1), f"{_vtt_time(t)} --> {_vtt_time(max(end, t + 0.4))}", text.replace("-->", "→"), ""]
    return "\n".join(out)


def sitemap(site_url: str, urls: list[str], lastmod: str) -> str:
    rows = "".join(f"<url><loc>{site_url.rstrip('/')}{u}</loc><lastmod>{lastmod}</lastmod></url>\n" for u in urls)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            f"{rows}</urlset>\n")


# ---- the type (site/static/fonts/konec/konec.json, kept by tools/type_update.py) ----------------------------------

CLASSIC_TYPE = {"key": "classic", "version": "", "credit": {}, "chars": None,
                "preload": ["/static/fonts/bricolage-grotesque-latin-standard-normal.woff2",
                            "/static/fonts/source-serif-4-latin-standard-normal.woff2"]}


def type_view(cfg: dict, static_dir: str, warn=None) -> dict:
    """Which type the pages are set in, as the templates and the build want it.

    "type": "konec" in site/config.json asks for Konec and Konec Text, Chris Konecny's own typefaces. They are used
    only when the record tools/type_update.py keeps beside the font files is there and every file it lists is too;
    otherwise, or with any other word, the pages are set in the classic pair and the build says why. "preload" is
    the fonts the top of a page is set in, by the address the stylesheet uses for them; "chars" is every character
    Konec has, for the nightly check that the pages print nothing it lacks (None: no check)."""
    warn = warn or (lambda _m: None)
    if (cfg.get("type") or "classic") != "konec":
        return dict(CLASSIC_TYPE)
    folder = os.path.join(static_dir, "fonts", "konec")
    try:
        with open(os.path.join(folder, "konec.json"), encoding="utf-8") as f:
            man = json.load(f)
        chars = set()
        for part in man["characters"].split():
            a, _, b = part.partition("-")
            chars.update(range(int(a, 16), int(b or a, 16) + 1))
        missing = [s["file"] for s in man["styles"] if not os.path.exists(os.path.join(folder, s["file"]))]
        view = {"key": "konec", "version": str(man["version"]), "credit": dict(man["credit"]), "chars": chars, "preload": list(man["preload"])}
    except (OSError, ValueError, KeyError, TypeError) as e:
        warn(f"type: site/config.json asks for Konec but its record cannot be read ({type(e).__name__}): the pages are set in the classic type")
        return dict(CLASSIC_TYPE)
    if missing:
        warn(f"type: site/config.json asks for Konec but {len(missing)} of its files are missing ({missing[0]}): the pages are set in the classic type")
        return dict(CLASSIC_TYPE)
    return view


_NOT_TEXT = re.compile(r"<(script|style|template)\b.*?</\1\s*>|<!--.*?-->|<[^>]*>", re.S | re.I)
_ENTITY = re.compile(r"&(?:#\d+|#[xX][0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]*);")


def page_chars(page: str, known: set) -> set:
    """The characters a page prints that are not in `known` (code points): letters, figures, marks and signs in its
    words, written as themselves or as an entity; not what is in its markup, scripts or data. Most pages print
    none, and those cost one pass."""
    odd = {c for c in set(page) if ord(c) > 0x7F and ord(c) not in known}
    odd |= {c for e in set(_ENTITY.findall(page)) for c in html.unescape(e) if ord(c) > 0x7F and ord(c) not in known}
    if not odd:
        return odd
    words = set(html.unescape(_NOT_TEXT.sub(" ", page)))
    return {c for c in odd & words if unicodedata.category(c)[0] in "LNPS"}
