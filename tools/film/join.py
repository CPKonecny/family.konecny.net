#!/usr/bin/env python3
"""Joins the filmed parts, lays the voice under them and writes the film the site serves.

  python3 tools/film/join.py OUT_DIR --voice take.mp3 [--film site/static/film/tour.mp4] [--poster site/static/film/tour.jpg]

OUT_DIR is where tour.py left part01.mp4 ... The parts are joined as they are (no re-encoding) into OUT_DIR/silent.mp4;
the film for the site is then encoded once from that, smaller (the pages are still pictures of text, so it stays
sharp at about a third of the size), with the voice brought to an even loudness and silence to the end of the pictures. The poster is the film's first picture. Nothing is drawn here: to change a picture, film
that part again with tour.py and run this again.
"""
import argparse, json, pathlib, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parents[2]


def run(*cmd):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"{cmd[0]} failed:\n{r.stderr[-1500:]}")
    return r.stdout


def seconds(path):
    return float(json.loads(run("ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", path))["format"]["duration"])


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("out"); ap.add_argument("--voice", required=True)
    ap.add_argument("--film", default=str(ROOT / "site" / "static" / "film" / "tour.mp4"))
    ap.add_argument("--poster", default=str(ROOT / "site" / "static" / "film" / "tour.jpg"))
    ap.add_argument("--crf", default="28", help="quality of the film for the site: lower is better and bigger (default 28)")
    a = ap.parse_args()
    out = pathlib.Path(a.out)
    parts = sorted(out.glob("part[0-9][0-9].mp4"))
    if not parts or any(out.glob("part*.tmp.mp4")):
        raise SystemExit(f"{out}: no finished parts, or one still being filmed")
    (out / "list.txt").write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
    silent = out / "silent.mp4"
    run("ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", out / "list.txt", "-c", "copy", silent)
    film_s, voice_s = seconds(silent), seconds(a.voice)
    if not 0 <= film_s - voice_s <= 4:
        raise SystemExit(f"the pictures run {film_s:.2f} s and the voice {voice_s:.2f} s: they were not made for each other "
                         "(make the timing from this take, timing.py, and film again)")
    pathlib.Path(a.film).parent.mkdir(parents=True, exist_ok=True)
    run("ffmpeg", "-y", "-loglevel", "error", "-i", silent, "-i", a.voice, "-map", "0:v", "-map", "1:a",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", a.crf, "-pix_fmt", "yuv420p", "-g", "150", "-movflags", "+faststart",
        "-af", "loudnorm=I=-16:TP=-1.5:LRA=11,aresample=44100,apad", "-c:a", "aac", "-b:a", "64k", "-ac", "1", "-shortest", a.film)
    run("ffmpeg", "-y", "-loglevel", "error", "-i", silent, "-frames:v", "1", "-q:v", "4", a.poster)
    size = pathlib.Path(a.film).stat().st_size
    print(f"{a.film}: {seconds(a.film):.2f} s, {size / 1e6:.1f} MB (pictures {film_s:.2f} s, voice {voice_s:.2f} s); poster {a.poster}")
    if size > 40e6:
        print("that is large for a page on a phone: try a higher --crf", file=sys.stderr)


if __name__ == "__main__":
    main()
