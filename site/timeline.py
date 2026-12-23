"""
timeline.py — /timeline/: the family's dated events and its stories on one scroll, oldest first.

    collect(site, lines, stories, content_dir, person_line, …)   what the page is built from

Three kinds of row, by decade:

  * an event: every dated fact of a person shown in full, once (a marriage is one row with both partners), with
    its review stamp and the tier of its best source, exactly as the person's own page shows it;
  * a story card: the entries of the family stories that carry a year (the military entries, the ships), and the
    cards a researcher adds in content/timeline/cards.json;
  * the world events from site/config.json, ruled across.

The same people as the map and the lifelines: only those shown in full. The living and children under 18 have no
dates on this site, so nothing of theirs can be here; a family's event is left out unless both partners are shown
in full, and a researcher's card that names a living person in full is left out like a research card that does.
"""
from __future__ import annotations

import collections
import json
import os
import re

from checks import fold

# the filter's groups: which kinds of event count as what
GROUPS = collections.OrderedDict([
    ("b", ("Births", {"Birth", "Baptism", "Christening", "Adult Christening"})),
    ("m", ("Marriages", {"Marriage", "Marriage Banns", "Marriage License", "Engagement", "Divorce", "Annulment"})),
    ("d", ("Deaths", {"Death", "Burial", "Cremation", "Cause Of Death", "Probate", "Will"})),
    ("x", ("Crossings", {"Immigration", "Emigration", "Arrival", "Departure", "Naturalization"})),
    ("r", ("Homes", {"Residence", "Census", "Property"})),
    ("o", ("Work and service", {"Occupation", "Military Service", "Education", "Graduation", "Retirement", "Ordination"})),
])
_YEAR = re.compile(r"(?<!\d)(1[5-9]\d\d|20[0-2]\d)(?!\d)")
_PRINCIPAL = (None, "", "Primary", "Family")


def group_of(event_type: str) -> str:
    for code, (_label, types) in GROUPS.items():
        if event_type in types:
            return code
    return "z"


def first_year(text) -> int | None:
    m = _YEAR.search(str(text or ""))
    return int(m.group(1)) if m else None


def _short(text: str, limit: int = 260) -> str:
    t = " ".join(str(text or "").split())
    t = re.split(r"\s+Source:\s", t)[0]                  # a story entry ends with where it comes from
    if len(t) <= limit:
        return t
    return t[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def load_cards(content_dir: str):
    """content/timeline/cards.json: {"items": [{"id": "T01", "year": 1891, "title": …, "text": …, "line": …,
    "href": …, "people": [ids]}]}. The same outer shape as the research board, so the nightly export, which knows
    the children's names, marks a card that names one by its id."""
    path = os.path.join(content_dir, "timeline", "cards.json")
    if not os.path.exists(path):
        return [], None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        return [], f"content/timeline/cards.json: not readable as JSON ({e})"
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return [], 'content/timeline/cards.json: must be {"items": [ … ]}'
    return [it for it in items if isinstance(it, dict)], None


def collect(site, lines: list, stories: dict | None, content_dir: str, person_line: dict | None = None,
            event_label: dict | None = None, line_short: dict | None = None, warn=None, names_living=None) -> dict:
    """`names_living(text)` says which living people a text names (artifacts.names_living with the bundle's
    patterns); without it a card is held to the research board's plainer rule."""
    person_line = person_line or {}
    event_label = event_label or {}
    line_short = line_short or {}
    warn = warn or (lambda _line: None)
    P = site.people
    shown = lambda p: bool(p) and p.get("status") == "full" and not p.get("minor")      # noqa: E731
    line_color = {ln["slug"]: ln["color"] for ln in site.cfg.get("lines", [])}

    # ---- events: once each, with everyone they are about
    rows = collections.OrderedDict()
    for p in P.values():
        if not shown(p):
            continue
        for f in site.facts_of(p):
            e, d = f["event"], f["date"] or {}
            if not d.get("year") or f["role"] not in _PRINCIPAL:
                continue
            fam = f.get("family")
            if fam is not None:
                partners = [P.get(fam.get(k)) for k in ("father", "mother") if fam.get(k)]
                if not all(shown(q) for q in partners):
                    continue                             # a family's date is said only when both partners are shown in full
            r = rows.get(e["id"])
            if r is None:
                r = rows[e["id"]] = {
                    "t": "event", "event": e, "year": int(d["year"]), "month": d.get("month") or 0, "day": d.get("day") or 0,
                    "date": d, "label": event_label.get(e["type"], e["type"]), "group": group_of(e["type"]),
                    "place": f["place"], "town": site.town(f["place"]["id"]) if f["place"] else "",
                    "review": f["review"], "top": f["citations"][0] if f["citations"] else None, "people": [],
                    "family": fam,
                }
            if p not in r["people"]:
                r["people"].append(p)
    events = list(rows.values())
    for r in events:
        r["people"].sort(key=lambda q: (q.get("gender") != "M", fold(q["name"].get("sort") or q["name"]["display"])))
        slug = next((person_line[q["id"]] for q in r["people"] if person_line.get(q["id"])), "")
        r["line"], r["color"] = slug, line_color.get(slug, "neutral")

    # ---- story cards
    cards = []
    for sec in (stories or {}).get("sections") or []:
        href = f"/stories/{sec['id']}/"
        for e in sec.get("entries") or []:
            y = first_year(e.get("lead"))
            if y and e.get("title"):
                cards.append({"t": "card", "year": y, "title": e["title"], "text": _short(e.get("detail")), "href": href,
                              "from": sec.get("heading") or "Family stories", "status": e.get("status") or "", "line": "", "people": []})
        cols = [str(c).lower() for c in sec.get("columns") or []]
        if "arrived" in cols and "who" in cols:
            ia, iw = cols.index("arrived"), cols.index("who")
            ship = cols.index("ship") if "ship" in cols else None
            for row in sec.get("rows") or []:
                y = first_year(row[ia]) if len(row) > ia else None
                if y and len(row) > iw and row[iw]:
                    where = str(row[ia]).split(",")[0].strip()
                    text = (f"{row[ship]}. " if ship is not None and len(row) > ship and row[ship] else "") + f"Arrived {row[ia]}."
                    cards.append({"t": "card", "year": y, "title": f"{row[iw]}: the crossing to {where}" if where and not _YEAR.search(where) else str(row[iw]),
                                  "text": text, "href": href, "from": sec.get("heading") or "Family stories", "status": "", "line": "", "people": []})
    extra, problem = load_cards(content_dir)
    if problem:
        warn(problem)
    for it in extra:
        cid = str(it.get("id") or "")
        text = " ".join(str(it.get(k) or "") for k in ("title", "text", "from"))
        if names_living(text) if names_living else any(n in text.lower() for n in site.living_names):
            warn(f"timeline card {cid}: dropped — names a living person")
            continue
        if site.names_child("timeline/cards.json", it.get("id")):
            warn(f"timeline card {cid}: dropped — names a child under 18 (the export report says where)")
            continue
        try:
            y = int(it.get("year"))
        except (TypeError, ValueError):
            warn(f"timeline card {cid}: dropped — it needs a year")
            continue
        if not str(it.get("title") or "").strip():
            warn(f"timeline card {cid}: dropped — it needs a title")
            continue
        href = str(it.get("href") or "")
        slug = it.get("line") if it.get("line") in line_color else ""
        cards.append({"t": "card", "id": cid, "year": y, "title": str(it["title"]).strip(), "text": _short(it.get("text"), 420),
                      "href": href if href.startswith("/") else "", "from": str(it.get("from") or ""), "status": "",
                      "line": slug, "people": [P[i] for i in it.get("people") or [] if shown(P.get(i))]})
    for c in cards:
        c.setdefault("month", 0)
        c.setdefault("day", 0)
        c["color"] = line_color.get(c["line"], "neutral")
    eras = [{"t": "era", "year": int(w["year"]), "month": 0, "day": 0, "label": w["label"]} for w in site.cfg.get("world_events", [])
            if isinstance(w, dict) and w.get("year") and w.get("label")]

    # ---- by decade: within a year the era line first, then the cards, then the events by their dates
    order = {"era": 0, "card": 1, "event": 2}
    items = sorted(eras + cards + events, key=lambda r: (r["year"], order[r["t"]], r["month"], r["day"],
                                                         (r.get("date") or {}).get("sort") or 0))
    first = min((r["year"] for r in events), default=None)
    last = max((r["year"] for r in events), default=None)
    if first is not None:
        items = [r for r in items if r["t"] != "era" or first - 10 <= r["year"] <= last + 1]
    decades = collections.OrderedDict()
    for r in items:
        decades.setdefault(r["year"] // 10 * 10, []).append(r)
    out = []
    for dec, rs in decades.items():
        mid = next((r["year"] for r in rs if r["t"] == "event"), dec + 5)
        out.append({"decade": dec, "century": dec // 100 * 100, "rows": rs, "map_year": mid,
                    "events": sum(1 for r in rs if r["t"] == "event"), "cards": sum(1 for r in rs if r["t"] == "card")})
    used = collections.Counter(r["group"] for r in events)
    return {
        "decades": out, "events": len(events), "cards": len(cards), "first": first, "last": last,
        "groups": [(code, label, used[code]) for code, (label, _t) in GROUPS.items() if used[code]] +
                  ([("z", "Everything else", used["z"])] if used["z"] else []),
        "centuries": sorted({d["century"] for d in out if d["events"]}),
        "lines": [(ln["slug"], line_short.get(ln["slug"]) or ln["title"], ln["color"],
                   sum(1 for r in events if r["line"] == ln["slug"])) for ln in lines],
        "people": len({q["id"] for r in events for q in r["people"]}),
    }
