#!/usr/bin/env python3
"""Puts a release of Konec, the site's typeface, on the site; or checks the one that is there.

    python3 tools/type_update.py Konec-v0.96.zip     # a release zip, or the folder it unpacks to
    python3 tools/type_update.py --check             # the files on the site still match their record; changes nothing

Konec (headings and labels) and Konec Text (running text) are Chris Konecny's own typefaces. The site serves its
own copies of them from site/static/fonts/konec/, and "type" in site/config.json says whether the pages use them
("konec") or the earlier pair, Bricolage Grotesque and Source Serif 4 ("classic"). Nothing else has to change to
go from one to the other, or from one version of Konec to the next.

What installing a release does:
  1. reads woff2/ in the release: the files by name (STYLES and LEFT_OUT below), their family names, one version in
     all of them;
  2. refuses a release that has lost a character the version on the site has (--allow-fewer to go on anyway):
     every night the build checks the pages against the characters recorded here (site/build.py);
  3. writes the site's copies of the styles in STYLES. A copy is the release's own file, byte for byte.
     Only where a release carries no copyright line or no designer's name (0.96 carried neither) are those two name
     records written into the copy (COPYRIGHT, DESIGNER below), and then every other table is checked to be the
     same as in the release;
  4. records what it did in site/static/fonts/konec/konec.json (version, a checksum of each file, the characters),
     and writes the @font-face rules into site/static/site.css between the two "konec:" marks. Each file's address
     ends in a short checksum of the file, so a browser never keeps an old version under a new page.
Then build the site, look at it, and send the change as a site update like any other.

Installing needs fontTools and brotli (pip install fonttools brotli). --check needs neither, and the site's tests
run it. The release is read as data: only the .woff2 files in its woff2/ folder are opened, and nothing in it is run.
Exit 0 done or in order; 1 refused or out of order.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import io
import json
import os
import re
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FONTS = os.path.join(ROOT, "site", "static", "fonts", "konec")
MANIFEST = os.path.join(FONTS, "konec.json")
CSS = os.path.join(ROOT, "site", "static", "site.css")
BEGIN, END = "/* konec:begin", "/* konec:end */"

COPYRIGHT = "Copyright 2026 Chris Konecny. All rights reserved."     # written into a copy only where the release has none
DESIGNER = "Chris Konecny"

# file in the release, family, the weights it answers for, style. Between them the styles of a family answer for every
# weight a page asks for: 400, 500, 600, 700 and 800 in Konec, whose Bold stands for 600 too (its makers draw no
# SemiBold, on purpose); 400, 600 and 700 in Konec Text. A browser fetches a file only when a page uses it. Until
# 0.97 each family had one bold, which answered for everything from 600 up; the ExtraBold came with 0.99 and Konec
# Text's SemiBold with 0.991.
STYLES = [
    ("Konec-Regular", "Konec", "400", "normal"), ("Konec-Italic", "Konec", "400", "italic"),
    ("Konec-Medium", "Konec", "500", "normal"), ("Konec-MediumItalic", "Konec", "500", "italic"),
    ("Konec-Bold", "Konec", "600 700", "normal"), ("Konec-BoldItalic", "Konec", "600 700", "italic"),
    ("Konec-ExtraBold", "Konec", "800 900", "normal"), ("Konec-ExtraBoldItalic", "Konec", "800 900", "italic"),
    ("KonecText-Regular", "Konec Text", "400 500", "normal"), ("KonecText-Italic", "Konec Text", "400 500", "italic"),
    ("KonecText-SemiBold", "Konec Text", "600", "normal"), ("KonecText-SemiBoldItalic", "Konec Text", "600", "italic"),
    ("KonecText-Bold", "Konec Text", "700 900", "normal"), ("KonecText-BoldItalic", "Konec Text", "700 900", "italic"),
]
LEFT_OUT = ("Konec-Light", "Konec-LightItalic",                      # in every release; no page asks for a weight under 400,
            "KonecText-Medium", "KonecText-MediumItalic")            # nor for running text at 500
UNSEEN = {0xAD}                                                      # the soft hyphen: a browser never asks a font for it, so a release may drop it (0.991 has)
PRELOAD = ("KonecText-Regular", "Konec-Bold", "Konec-ExtraBold")     # what the top of every page is set in, on a phone and on a wide screen

# Advance widths of Arial and Arial Bold in thousandths (the Helvetica widths they were made to match), for the
# stand-in a browser shows until Konec has arrived: it is scaled so that lines break where they will in Konec.
_AR = dict(zip("abcdefghijklmnopqrstuvwxyz", (556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500)))
_AR.update(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", (667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611)))
_AB = dict(zip("abcdefghijklmnopqrstuvwxyz", (556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611, 611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500)))
_AB.update(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", (722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611)))
for _t in (_AR, _AB):
    _t.update({c: 556 for c in "0123456789"}); _t.update({" ": 278, ".": 278, ",": 278})
SAMPLE = ("This site is the public face of a family history research database. It is generated every night from that "
          "database, and it shows the research as it stands, including what is still uncertain. Petr Pavel was born "
          "on 28 June 1893 in Moravia, and arrived at New York in 1913. Every fact says how well it is supported.")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def ranges(codepoints) -> str:
    """Characters as hexadecimal ranges, the way a unicode-range is written: '20-7E A0-17F 2C6'."""
    out, run = [], []
    for c in sorted(set(codepoints)):
        if run and c == run[-1] + 1:
            run.append(c)
            continue
        if run:
            out.append(run)
        run = [c]
    if run:
        out.append(run)
    return " ".join(f"{r[0]:X}" if len(r) == 1 else f"{r[0]:X}-{r[-1]:X}" for r in out)


def unranges(text: str) -> set:
    out = set()
    for part in (text or "").split():
        a, _, b = part.partition("-")
        out.update(range(int(a, 16), int(b or a, 16) + 1))
    return out


def css_block(man: dict) -> str:
    """The @font-face rules for a record, exactly as they stand in site.css between the two marks."""
    lines = [f"{BEGIN} Konec {man['version']} — written by tools/type_update.py from site/static/fonts/konec/konec.json; change it there, not here */"]
    for s in man["styles"]:
        lines.append(f'@font-face {{ font-family: "{s["family"]}"; font-style: {s["style"]}; font-weight: {s["weight"]}; font-display: swap; '
                     f'src: url(/static/fonts/konec/{s["file"]}?v={s["sha256"][:8]}) format("woff2"); }}')
    for fb in man["fallback"]:
        lines.append(f'@font-face {{ font-family: "{fb["family"]}"; font-weight: {fb["weight"]}; src: {fb["src"]}; size-adjust: {fb["size_adjust"]}%; '
                     f'ascent-override: {fb["ascent"]}%; descent-override: {fb["descent"]}%; line-gap-override: 0%; }}')
    lines.append(END)
    return "\n".join(lines)


def check(root: str = ROOT) -> list:
    """What is out of order between the record, the files and the stylesheet; an empty list when nothing is."""
    fonts, man_path, css_path = os.path.join(root, "site", "static", "fonts", "konec"), os.path.join(root, "site", "static", "fonts", "konec", "konec.json"), os.path.join(root, "site", "static", "site.css")
    if not os.path.exists(man_path):
        return [f"no record of the type: {os.path.relpath(man_path, root)} is missing"]
    with open(man_path, encoding="utf-8") as f:
        man = json.load(f)
    wrong = []
    want = {s["file"] for s in man["styles"]}
    have = {n for n in os.listdir(fonts) if n.endswith(".woff2")}
    for n in sorted(want - have):
        wrong.append(f"{n} is in the record but not in the folder")
    for n in sorted(have - want):
        wrong.append(f"{n} is in the folder but not in the record")
    for s in man["styles"]:
        p = os.path.join(fonts, s["file"])
        if os.path.exists(p):
            with open(p, "rb") as f:
                if sha(f.read()) != s["sha256"]:
                    wrong.append(f"{s['file']} is not the file the record describes (its checksum differs)")
    if [(s["file"][:-6], s["family"], s["weight"], s["style"]) for s in man["styles"]] != STYLES:
        wrong.append("the styles in the record are not the ones this tool installs")
    with open(css_path, encoding="utf-8") as f:
        css = f.read()
    a, b = css.find(BEGIN), css.find(END)
    if a < 0 or b < a:
        wrong.append("site.css has no konec:begin … konec:end marks")
    elif css[a:b + len(END)] != css_block(man):
        wrong.append("the @font-face rules in site.css are not the ones the record gives: run tools/type_update.py again")
    return wrong


def _release_files(release: str) -> dict:
    """{file stem: bytes} for every .woff2 in the release's woff2/ folder; the release is a zip or a folder."""
    out = {}
    if os.path.isdir(release):
        for base, _dirs, names in os.walk(release):
            if os.path.basename(base) == "woff2":
                for n in names:
                    if n.endswith(".woff2"):
                        with open(os.path.join(base, n), "rb") as f:
                            out[n[:-6]] = f.read()
    else:
        with zipfile.ZipFile(release) as z:
            for info in z.infolist():
                parts = info.filename.split("/")
                if len(parts) >= 2 and parts[-2] == "woff2" and parts[-1].endswith(".woff2") and info.file_size < 5_000_000:
                    out[parts[-1][:-6]] = z.read(info)
    return out


def _name(font, name_id: int) -> str:
    rec = font["name"].getName(name_id, 3, 1, 0x409) or font["name"].getName(name_id, 1, 0, 0)
    return rec.toUnicode().strip() if rec else ""


def _text_width(font, text: str) -> float:
    cmap, hmtx, upm = font.getBestCmap(), font["hmtx"], font["head"].unitsPerEm
    return sum(hmtx[cmap[ord(c)]][0] for c in text if ord(c) in cmap) * 1000 / upm


def _differs(release, copy) -> str:
    """'' when the copy is the release's file but for its name table; otherwise what differs. Both are read as the
    files hold them, table by table, with nothing taken apart and put together again in between."""
    a, b = set(release.reader.keys()), set(copy.reader.keys())
    if a != b:
        return f"the copy's tables are not the release's ({', '.join(sorted(a ^ b))})"
    for tag in sorted(a - {"name"}):
        x, y = release.reader[tag], copy.reader[tag]
        if tag == "head":                                   # bytes 8 to 11 are a checksum of the whole file, names included
            x, y = x[:8] + x[12:], y[:8] + y[12:]
        if x != y:
            return f"table {tag} of the copy is not the release's"
    return ""


def install(release: str, allow_fewer: bool = False, today: str | None = None) -> int:
    try:
        from fontTools.ttLib import TTFont
        import brotli  # noqa: F401  (fontTools needs it for WOFF2)
    except ImportError:
        print("this needs fontTools and brotli:  pip install fonttools brotli")
        return 1
    files = _release_files(release)
    stems = [s[0] for s in STYLES]
    missing = [n for n in stems + list(LEFT_OUT) if n not in files]
    if missing:
        print(f"refused: the release has no woff2/ file for {', '.join(missing)}")
        return 1
    extra = sorted(set(files) - set(stems) - set(LEFT_OUT))
    if extra:
        print(f"note: the release also has {', '.join(extra)}; the site does not use {'it' if len(extra) == 1 else 'them'}")

    fonts, versions, chars, problems = {}, set(), None, []
    for stem, family, _weight, style in STYLES:
        font = TTFont(io.BytesIO(files[stem]), recalcTimestamp=False, recalcBBoxes=False)
        fonts[stem] = font
        fam = _name(font, 16) or _name(font, 1)
        if not fam.startswith(family) or (family == "Konec" and fam.startswith("Konec Text")):
            problems.append(f"{stem}: its family name is “{fam}”, not “{family}”")
        if bool(font["OS/2"].fsSelection & 1) != (style == "italic"):
            problems.append(f"{stem}: the file's own italic bit does not say {style}")
        versions.add(f"{font['head'].fontRevision:.3f}")
        mine = set(font.getBestCmap())
        if chars is not None and mine != chars:
            problems.append(f"{stem}: its characters differ from the other styles' ({len(mine ^ chars)} of them)")
        chars = mine if chars is None else chars & mine
    if len(versions) != 1:
        problems.append(f"the styles carry more than one version: {', '.join(sorted(versions))}")
    old = None
    if os.path.exists(MANIFEST):
        with open(MANIFEST, encoding="utf-8") as f:
            old = json.load(f)
        lost = unranges(old.get("characters")) - chars - UNSEEN
        if lost:
            shown = " ".join(f"{chr(c)} (U+{c:04X})" for c in sorted(lost)[:20])
            msg = f"the release has lost {len(lost)} character(s) that version {old['version']} on the site has: {shown}"
            if allow_fewer:
                print("note: " + msg)
            else:
                problems.append(msg + "  (--allow-fewer to go on)")
    if problems:
        print("refused:\n  " + "\n  ".join(problems))
        return 1
    version = versions.pop()

    os.makedirs(FONTS, exist_ok=True)
    styles, credit_from, credit = [], set(), {}
    for stem, family, weight, style in STYLES:
        font = TTFont(io.BytesIO(files[stem]), recalcTimestamp=False, recalcBBoxes=False)       # opened afresh: only its names are touched
        wanted, added = {}, False
        for name_id, words in ((0, COPYRIGHT), (9, DESIGNER)):
            wanted[name_id] = _name(font, name_id) or words
            if _name(font, name_id):
                credit_from.add("release")
                continue
            credit_from.add("site")
            added = True
            font["name"].setName(words, name_id, 3, 1, 0x409)
            if font["name"].getName(1, 1, 0, 0):
                font["name"].setName(words, name_id, 1, 0, 0)
        if added:
            font.flavor = "woff2"
            buf = io.BytesIO()
            font.save(buf)
            data = buf.getvalue()
        else:
            data = files[stem]                                                                  # the release's own file, as it came
        wrong = _differs(TTFont(io.BytesIO(files[stem])), TTFont(io.BytesIO(data)))               # the copy, read back beside the release
        back = TTFont(io.BytesIO(data))
        if not wrong and any(_name(back, k) != v for k, v in wanted.items()):
            wrong = "the copyright line or the designer did not go in"
        if wrong:
            print(f"refused: {stem}: {wrong}")
            return 1
        with open(os.path.join(FONTS, stem + ".woff2"), "wb") as f:
            f.write(data)
        credit = wanted
        styles.append({"file": stem + ".woff2", "family": family, "weight": weight, "style": style, "bytes": len(data),
                       "sha256": sha(data), "release_sha256": sha(files[stem])})
    for n in os.listdir(FONTS):                                              # a style a later version of this tool drops
        if n.endswith(".woff2") and n[:-6] not in stems:
            os.remove(os.path.join(FONTS, n))

    text = fonts["KonecText-Regular"]
    hhea, upm = text["hhea"], text["head"].unitsPerEm
    arial = lambda table: sum(table.get(c, 0) for c in SAMPLE)                # noqa: E731

    def stand_in(stem, family, weight):
        heavy = int(weight.split()[0]) >= 600                                # beside Arial Bold, or beside Arial
        table = _AB if heavy else _AR
        adj = _text_width(fonts[stem], "".join(c for c in SAMPLE if c in table)) / arial(table)
        return {"family": family + " fallback", "weight": weight, "src": bold_src if heavy else regular_src, "size_adjust": round(adj * 100, 1),
                "ascent": round(hhea.ascent / upm / adj * 100, 1), "descent": round(-hhea.descent / upm / adj * 100, 1)}
    regular_src = 'local("Arial"), local("ArialMT"), local("Liberation Sans"), local("Arimo")'
    bold_src = 'local("Arial Bold"), local("Arial-BoldMT"), local("Liberation Sans Bold"), local("Arimo Bold")'
    fallback = [stand_in(stem, family, weight) for stem, family, weight, style in STYLES if style == "normal"]      # one for each upright style
    gsub = sorted({fr.FeatureTag for fr in text["GSUB"].table.FeatureList.FeatureRecord}) if "GSUB" in text else []
    name = re.sub(r"^[0-9a-f]{8}-", "", os.path.basename(os.path.normpath(release)))
    man = {
        "about": "Konec and Konec Text on family.konecny.net. Written by tools/type_update.py; see NOTICE.txt beside this file.",
        "version": version.rstrip("0").rstrip(".") if "." in version else version,
        "installed": today or dt.date.today().isoformat(),
        "release": name,
        "credit": {"copyright": credit[0], "designer": credit[9],
                   "written_by": "the release: the site's copies are its own files" if credit_from == {"release"} else "the site's copies only: the release carries none"},
        "styles": styles,
        "left_out": list(LEFT_OUT),
        "preload": [f"/static/fonts/konec/{s['file']}?v={s['sha256'][:8]}" for stem in PRELOAD for s in styles if s["file"] == stem + ".woff2"],
        "characters": ranges(chars), "character_count": len(chars), "features": gsub,
        "metrics": {"units_per_em": upm, "ascent": hhea.ascent, "descent": hhea.descent, "x_height": text["OS/2"].sxHeight, "cap_height": text["OS/2"].sCapHeight},
        "fallback": fallback,
    }
    with open(MANIFEST, "w", encoding="utf-8") as f:
        json.dump(man, f, ensure_ascii=False, indent=1)
        f.write("\n")
    with open(CSS, encoding="utf-8") as f:
        css = f.read()
    a, b = css.find(BEGIN), css.find(END)
    if a < 0 or b < a:
        print("refused: site/static/site.css has no konec:begin … konec:end marks to write the rules between")
        return 1
    with open(CSS, "w", encoding="utf-8") as f:
        f.write(css[:a] + css_block(man) + css[b + len(END):])

    total = sum(s["bytes"] for s in styles)
    print(f"Konec {man['version']} is on the site: {len(styles)} styles, {total // 1024} KB, {len(chars)} characters each.")
    print(f"  copyright and designer: {man['credit']['written_by']}")
    if old:
        gained = chars - unranges(old.get("characters"))
        print(f"  it replaces version {old['version']}" + (f"; {len(gained)} new character(s)" if gained else ""))
    wrong = check()
    for w in wrong:
        print("  OUT OF ORDER: " + w)
    print("Next: build the site and look at it, then send the change as a site update.")
    return 1 if wrong else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Put a release of Konec on the site, or check the one that is there.")
    ap.add_argument("release", nargs="?", help="a release zip (Konec-v0.96.zip) or the folder it unpacks to")
    ap.add_argument("--check", action="store_true", help="say whether the files, the record and the stylesheet agree; change nothing")
    ap.add_argument("--allow-fewer", action="store_true", help="install a release that has lost characters the site's version has")
    ap.add_argument("--today", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if a.check or not a.release:
        wrong = check()
        if wrong:
            print("out of order:\n  " + "\n  ".join(wrong))
            return 1
        with open(MANIFEST, encoding="utf-8") as f:
            man = json.load(f)
        print(f"in order: Konec {man['version']}, {len(man['styles'])} styles, installed {man['installed']} from {man['release']}")
        return 0
    return install(a.release, allow_fewer=a.allow_fewer, today=a.today)


if __name__ == "__main__":
    sys.exit(main())
