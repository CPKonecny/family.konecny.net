#!/usr/bin/env python3
"""Joins the filmed parts, lays the voice under them and writes the film the site serves.

  python3 tools/film/join.py OUT_DIR --voice take.mp3 --timing take.json [--film site/static/video/tour.mp4] [--poster site/static/video/tour.jpg]

OUT_DIR is where tour.py left part01.mp4 ... The parts are joined as they are (no re-encoding) into OUT_DIR/silent.mp4;
the film for the site is then encoded once from that, smaller (the pages are still pictures of text, so it stays
sharp at about a third of the size), with the voice brought to an even loudness and silence to the end of the pictures. The poster is the film's first picture. Nothing is drawn here: to change a picture, film
that part again with tour.py and run this again.

With --timing, the pauses between parts that the timing lengthened (timing.py --pause) are lengthened in the voice
first: silence goes into the middle of each, where the take is silent already. The take itself is not changed; the
lengthened voice is OUT_DIR/voice.wav.
"""
import argparse, array, json, pathlib, subprocess, sys, wave

ROOT = pathlib.Path(__file__).resolve().parents[2]


def run(*cmd):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"{cmd[0]} failed:\n{r.stderr[-1500:]}")
    return r.stdout


def seconds(path):
    return float(json.loads(run("ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", path))["format"]["duration"])


RATE = 44100


def lengthen(voice, timing, out):
    """The voice with the timing's silences put in: out, a .wav. Each goes where the take is quiet already."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(voice), "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"], capture_output=True)
    if raw.returncode:
        raise SystemExit("ffmpeg could not read the voice:\n" + raw.stderr.decode()[-800:])
    pcm = array.array("h"); pcm.frombytes(raw.stdout)
    if abs(len(pcm) / RATE - timing["raw"]) > 0.25:
        raise SystemExit(f"{voice} runs {len(pcm) / RATE:.2f} s; the timing is of a take of {timing['raw']:.2f} s: not the same take")
    fade, new, at = int(0.01 * RATE), array.array("h"), 0
    for where, add in sorted(timing["pad"]):
        n = int(round(where * RATE))
        loud = max((abs(x) for x in pcm[max(0, n - fade * 3):n + fade * 3]), default=0)
        if loud > 32768 * 10 ** (-30 / 20):                      # -30 dBFS: this is not a pause
            raise SystemExit(f"the take is not quiet at {where:.2f} s, where a pause was to be lengthened: is this the take the timing was made from?")
        seg = pcm[at:n]
        for i in range(min(fade, len(seg))):                     # down to nothing, the silence, and up again
            seg[-1 - i] = int(seg[-1 - i] * i / fade)
        new.extend(seg); new.extend(array.array("h", bytes(2 * int(round(add * RATE)))))
        at = n
        for i in range(min(fade, len(pcm) - at)):
            pcm[at + i] = int(pcm[at + i] * i / fade)
    new.extend(pcm[at:])
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE); w.writeframes(new.tobytes())
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("out"); ap.add_argument("--voice", required=True); ap.add_argument("--timing")
    ap.add_argument("--film", default=str(ROOT / "site" / "static" / "video" / "tour.mp4"))
    ap.add_argument("--poster", default=str(ROOT / "site" / "static" / "video" / "tour.jpg"))
    ap.add_argument("--crf", default="28", help="quality of the film for the site: lower is better and bigger (default 28)")
    a = ap.parse_args()
    out = pathlib.Path(a.out)
    parts = sorted(out.glob("part[0-9][0-9].mp4"))
    if not parts or any(out.glob("part*.tmp.mp4")):
        raise SystemExit(f"{out}: no finished parts, or one still being filmed")
    (out / "list.txt").write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
    silent = out / "silent.mp4"
    run("ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", out / "list.txt", "-c", "copy", silent)
    if a.timing:
        timing = json.load(open(a.timing, encoding="utf-8"))
        if abs(seconds(silent) - timing["seconds"]) > 0.05:
            raise SystemExit(f"the pictures run {seconds(silent):.2f} s; this timing's film runs {timing['seconds']:.2f} s: they were filmed to another timing")
        if timing.get("pad"):
            a.voice = lengthen(a.voice, timing, out / "voice.wav")
            print(f"{len(timing['pad'])} pauses between parts lengthened: {sum(x for _, x in timing['pad']):.2f} s of silence in all ({a.voice})")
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
