#!/usr/bin/env python3
"""Proof that the camera will not film a living relative's name.

    python3 tools/film/check_guard.py SITE          # SITE: a built copy of the site, as for tour.py

A living relative's name is put on a page for a moment and the camera is asked to film it. The name is taken from
the site's data as the check runs: none is written here, and none is printed. Each case says what must happen:

    stops   the camera must refuse (on screen; part-way through a scroll, filmed or dry; after a jump down the page;
            the name written another way; the first name the site's own labels print)
    films   the camera must carry on (the same page with no such name; the name below the screen; the name hidden;
            someone who has died; the film's own stand-in)

Exit 0 when every case went as it must, 1 when one did not. It needs what the film needs: Playwright with Chrome.
"""
import io
import json
import pathlib
import shutil
import sys
import tempfile
import types

import camera
import script

PAGE = "/about/"
TALL = 4000                 # a block this tall is added under the page, with the words half-way down it


def main(site):
    out = pathlib.Path(tempfile.mkdtemp(prefix="guard-"))
    f = camera.Film(site, out, script.TEXTS, {"cuts": [0, 1], "words": [[]]}, dry=True)
    people = json.loads((pathlib.Path(site) / "data" / "bundle.json").read_text(encoding="utf-8"))["people"]
    bad = 0

    def put(words, style=""):
        """The page, opened again, with these words half-way down a tall block under it. Returns where the page ended."""
        f.use(f.pg); f.go(PAGE, fade=False)
        return f.page.evaluate("""([words, tall, style]) => { const h = document.documentElement.scrollHeight;
            const d = document.createElement('div'); d.style.cssText = 'height:' + tall + 'px;position:relative';
            const p = document.createElement('p'); p.style.cssText = 'position:absolute;top:' + tall / 2 + 'px;left:16px;' + style; p.textContent = words;
            d.appendChild(p); document.body.appendChild(d); return h; }""", [words, TALL, style])

    def case(what, must_stop, act, saying=""):
        nonlocal bad
        try:
            act(); stopped, said = False, ""
        except camera.Stop as e:
            stopped, said = True, str(e)
        ok = stopped == must_stop and saying in said
        bad += not ok
        where = said.split(":")[0]                                 # where it stopped; never the words it found
        print(f"  {'ok  ' if ok else 'FAIL'} {'stops' if must_stop else 'films'}  {what}" + (f"  ({where})" if stopped else ""))

    def filmed(act):
        """Run as a real filming does (a frame for every step), with nowhere for the frames to go."""
        def run():
            f.dry, f.enc = False, types.SimpleNamespace(stdin=io.BytesIO())
            try:
                act()
            finally:
                f.dry, f.enc = True, None
        return run

    def clean(words):
        t = camera.fold(words)
        return not any(n in t for n in f.names) and not any(a in t and rx.search(t) for a, rx, _ in f.pairs)

    # a living adult the film must not name; the same kind of name written another way (a word between the two
    # names, which only the pairing rule can catch); and someone who has died
    pid = next(i for i in f.living if i not in camera.ALLOWED and i in f.names.values())
    name = people[pid]["name"]["display"]
    other = None
    for a, rx, i in f.pairs:
        sur = camera.fold(people[i]["name"].get("surname") or "")
        if sur and rx.search(f"{a} q. {sur}") and not any(n in f"{a} q. {sur}" for n in f.names):
            other = f"{a} q. {sur}"; break
    dead = next(p["name"]["display"] for p in people.values() if p.get("status") == "full"
                and len(p["name"].get("display", "").split()) >= 2 and clean(p["name"]["display"]))
    top = lambda h: h - camera.H                                   # noqa: E731  the foot of the page as it was
    end = lambda h: h + TALL - camera.H                            # noqa: E731  the foot of the block
    mid = lambda h: h + TALL / 2 - camera.H / 2                    # noqa: E731  the words in the middle of the screen

    print(f"the camera's guard, on {PAGE} of {site} ({len(f.names)} name forms, {len(f.pairs)} pairings):")
    h = put("")
    case("the page as it is, scrolled to its foot", False, lambda: (f.jump(0), f.scroll(top(h), 0.5)))
    h = put(name)
    case("a living name below the screen", False, lambda: f.check("with the name below the screen"))
    case("a living name passed part-way through a scroll (dry run)", True, lambda: (f.jump(top(h)), f.scroll(end(h), 1.0)), saying="during a scroll")
    h = put(name)
    case("a living name passed part-way through a scroll (filmed)", True, filmed(lambda: (f.jump(top(h)), f.scroll(end(h), 1.0))), saying="during a scroll")
    h = put(name)
    case("a living name after a jump down the page", True, lambda: f.jump(mid(h)), saying="after a jump")
    h = put(name)
    f.jump(mid(h), read=False)
    case("a living name on screen", True, lambda: f.check("with the name on screen"))
    if other:
        h = put(other); f.jump(mid(h), read=False)
        case("a living name written another way", True, lambda: f.check("with the words on screen"), saying="written another way")
    else:
        bad += 1; print("  FAIL no pairing to try")
    h = put(f"{camera.MASK[0]}'s family"); f.jump(mid(h), read=False)
    case("the first name the site's own labels print", True, lambda: f.check("with the label on screen"), saying="first name")
    h = put(name, "display:none"); f.jump(mid(h), read=False)
    case("a living name that is hidden", False, lambda: f.check("hidden"))
    h = put(dead); f.jump(mid(h), read=False)
    case("someone who has died", False, lambda: f.check("someone who has died"))
    h = put(camera.STAND_IN); f.jump(mid(h), read=False)
    case(f"the film's stand-in, “{camera.STAND_IN}”", False, lambda: f.check("the stand-in"))
    f.close()
    shutil.rmtree(out, ignore_errors=True)
    print("guard: ok" if not bad else f"guard: {bad} case(s) went wrong")
    return 1 if bad else 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1]))
