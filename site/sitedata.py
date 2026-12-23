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
import re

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


def enrich_board(site, board: list, flagged: dict, notes: dict | None = None, card_dates: dict | None = None,
                 today: dt.date | None = None) -> None:
    """Adds to each card: short (the index line), paras (its detail in paragraphs), latest (the newest research
    notes about its people), flags (facts the checker flagged on them), and two dates.

    worked: when research was last done. The newest dated research note about the card's people, or the card's
    own last_worked if that is later. Never the export time, a database timestamp or the file's date.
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
        it["worked"], it["worked_by"] = worked, by
        it["worked_txt"] = _day(worked).strftime("%-d %b %Y") if worked else ""
        changed = max([d for d in (_day(card_dates.get(str(it.get("id")))), _day(it.get("updated"))) if d], default=None)
        it["changed"] = changed.isoformat() if changed else None
        it["changed_txt"] = changed.strftime("%-d %b %Y") if changed else ""
        it["changed_short"] = short_date(changed, today) if changed else ""
        it["stale"] = staleness(worked, today, it.get("status") or "open", it.get("done"))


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


def sitemap(site_url: str, urls: list[str], lastmod: str) -> str:
    rows = "".join(f"<url><loc>{site_url.rstrip('/')}{u}</loc><lastmod>{lastmod}</lastmod></url>\n" for u in urls)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            f"{rows}</urlset>\n")
