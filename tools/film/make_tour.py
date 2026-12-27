#!/usr/bin/env python3
"""Writes site/tour.json, the words of the video overview ("Start here") as the page and the captions use them.

  python3 tools/film/make_tour.py [timing.json] [--made YYYY-MM-DD] [--out site/tour.json]

The words come from script.py. With a take's timing (timing.py makes it) every caption gets the second its first
word is spoken at and the file gets the film's length; without one the file has the words only, and the page shows
them as a written guide with no film.
"""
import argparse, json, pathlib, sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import script                                                    # noqa: E402


def tour(timing=None, made=""):
    parts = []
    for k, (title, links, lines) in enumerate(script.PARTS):
        rows, i = [], 0
        for en, cs in lines:
            row = {"en": en, "cs": cs}
            if timing:
                w = timing["words"][k][i]
                if script.spoken(en).split()[0] != w["t"]:
                    raise SystemExit(f"part {k + 1}: the timing's word {w['t']!r} is not the first word of the caption {en!r}")
                row = {"t": round(w["s"], 2), **row}
            i += len(en.split())
            rows.append(row)
        if timing and i != len(timing["words"][k]):
            raise SystemExit(f"part {k + 1}: {i} words in the script, {len(timing['words'][k])} in the timing")
        parts.append({"title": title, "links": [list(x) for x in links], "lines": rows})
    return {"title": "Site overview", "made": made, "seconds": round(timing["seconds"], 2) if timing else 0, "width": 780, "height": 1688,
            "voice": "Kateřina, a computer voice from ElevenLabs (eleven_v4); names given to it in IPA", "parts": parts}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("timing", nargs="?"); ap.add_argument("--made", default=""); ap.add_argument("--out", default=str(HERE.parents[1] / "site" / "tour.json"))
    a = ap.parse_args()
    timing = json.load(open(a.timing, encoding="utf-8")) if a.timing else None
    doc = tour(timing, a.made)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
        f.write("\n")
    n = sum(len(p["lines"]) for p in doc["parts"])
    print(f"wrote {a.out}: {len(doc['parts'])} parts, {n} captions, " + (f"timed, {doc['seconds']} s" if timing else "no times: the page will show the words without a film"))


if __name__ == "__main__":
    main()
