#!/usr/bin/env python3
"""Turns ElevenLabs' timing of a take into what the film needs: where each part begins and when each word is said.

  python3 timing.py OUT.json --head HEAD.json --tail TAIL.json --cut SECONDS --long "a-b a-b ..." --seconds N [--pause 1.2]

HEAD: the timing of the text given to the voice (bracketed directions, then each word with start and end); the tool
      returns the first 600 tokens only, which reaches about part 9.
TAIL: a transcription of the take from --cut onwards (a second-half file cut in ElevenLabs' sandbox): the words as
      heard, with times from the cut. They are matched to the script's words; a word heard differently takes its
      time from its neighbours.
--long: the twelve pauses between the parts, start-end in seconds, as silencedetect found them in the take (the
      pause that ends where each part's first word begins: the voice does not always make them long).
--pause: the least a pause between two parts may be. A shorter one is lengthened with silence in its middle when
      the voice is laid under the pictures (join.py --timing), so that a page is not changed on the heels of the
      last word. The times written here are those of the voice as lengthened.
OUT: {"seconds": the film's length, "audio": the voice's as lengthened, "raw": the take's own length,
      "pad": [[where in the take, seconds of silence to add]], "cuts": where each part's pictures begin, then the
      end, "words": for each part [{"t": the word as written, "s": start, "e": end}]}.
"""
import argparse, difflib, json, re, unicodedata
import script

ap = argparse.ArgumentParser()
ap.add_argument("out"); ap.add_argument("--head"); ap.add_argument("--tail"); ap.add_argument("--cut", type=float)
ap.add_argument("--long"); ap.add_argument("--seconds", type=float); ap.add_argument("--pause", type=float, default=0.0)
a = ap.parse_args()


def load(path):
    raw = json.load(open(path, encoding="utf-8"))
    return (json.loads(raw[0]["text"]) if isinstance(raw, list) else raw)["transcripts"][0]


def norm(s):
    s = "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", "", s.replace("’", "'"))


longs = [tuple(float(x) for x in p.split("-")) for p in a.long.split()]
assert len(longs) == len(script.TEXTS) - 1, len(longs)
starts = [0.0] + [e for _s, e in longs]                       # where the voice begins each part
ends = [s for s, _e in longs] + [a.seconds]                   # where it stops
written = [t.split() for t in script.TEXTS]
spoken = [script.spoken(t).split() for t in script.TEXTS]
parts = [None] * len(written)

# the head: the script's own tokens, timed
head, cur, k, i = load(a.head)["words"], [], 0, 0
while i < len(head):
    w = head[i]
    if w["text"] == "[long" and i + 1 < len(head) and head[i + 1]["text"].startswith("pause]"):
        if [x["t"] for x in cur] == spoken[k]:
            parts[k] = cur
        k += 1; cur = []; i += 2; continue
    if not re.fullmatch(r"\[[a-z ]+\]", w["text"]):
        cur.append({"t": w["text"], "s": w["start"], "e": w["end"]})
    i += 1
done = sum(1 for p in parts if p)
# the tail: the words as heard
tail = [w for w in load(a.tail)["words"] if w.get("type", "word") == "word" and norm(w["text"])]
heard = [{"n": norm(w["text"]), "s": w["start"] + a.cut, "e": w["end"] + a.cut} for w in tail]
report = []
for k in range(len(parts)):
    if parts[k]:
        continue
    lo, hi = starts[k] - 0.4, (starts[k + 1] - 0.4 if k + 1 < len(starts) else 1e9)
    seg = [h for h in heard if lo <= h["s"] < hi]
    want = [norm(w) for w in written[k]]
    sm = difflib.SequenceMatcher(None, want, [h["n"] for h in seg], autojunk=False)
    got = [None] * len(want)
    for blk in sm.get_matching_blocks():
        for j in range(blk.size):
            got[blk.a + j] = seg[blk.b + j]
    hit = sum(1 for g in got if g)
    out = []
    for j, w in enumerate(written[k]):
        if got[j]:
            out.append({"t": spoken[k][j], "s": round(got[j]["s"], 3), "e": round(got[j]["e"], 3)})
        else:                                                     # between the nearest words that were matched
            p = next((x for x in range(j - 1, -1, -1) if got[x]), None); n = next((x for x in range(j + 1, len(want)) if got[x]), None)
            t0 = got[p]["e"] if p is not None else starts[k]; t1 = got[n]["s"] if n is not None else ends[k]
            a0 = p if p is not None else -1; n1 = n if n is not None else len(want)
            s = t0 + (t1 - t0) * (j - a0 - 1) / max(1, n1 - a0 - 1) if n1 - a0 - 1 else t0
            out.append({"t": spoken[k][j], "s": round(s, 3), "e": round(min(t1, s + 0.3), 3), "guess": True})
    parts[k] = out
    report.append(f"part {k + 1}: {hit} of {len(want)} words matched to the transcription" + ("" if hit == len(want) else "; guessed: " + " ".join(w for w, g in zip(written[k], got) if not g)))
for k, p in enumerate(parts):                                    # a part's first word is said where its pause ends
    if abs(p[0]["s"] - starts[k]) < 0.6 or k == 0:
        p[0]["s"] = round(max(starts[k], 0.0) if k else p[0]["s"], 3)
    assert all(x["s"] <= y["s"] + 1e-6 for x, y in zip(p, p[1:])), (k + 1, [(x["t"], x["s"]) for x in p][:12])
    assert starts[k] - 0.5 <= p[0]["s"] and p[-1]["s"] <= ends[k] + 0.5, (k + 1, p[0], p[-1], starts[k], ends[k])
    p_written = written[k]
    for x, w in zip(p, p_written):
        x["w"] = w
# a pause between two parts that is too short is lengthened: silence goes into its middle, and all that follows moves on
pad, added = [], 0.0
for k, (s0, e0) in enumerate(longs):
    short = round(a.pause - (e0 - s0), 3)
    if short > 0.0005:
        pad.append([round((s0 + e0) / 2, 3), short]); added = round(added + short, 3)
    for p in parts[k + 1:k + 2]:                                # the part after this pause, and through `added` all later ones
        for x in p:
            x["s"], x["e"] = round(x["s"] + added, 3), round(x["e"] + added, 3)
    starts[k + 1] = round(starts[k + 1] + added, 3)
cuts = [0.0] + [round(s - 0.6, 3) for s in starts[1:]] + [round(a.seconds + added + 2.4, 3)]
json.dump({"seconds": cuts[-1], "audio": round(a.seconds + added, 3), "raw": a.seconds, "pad": pad, "cuts": cuts, "words": parts},
          open(a.out, "w", encoding="utf-8"), ensure_ascii=False)
if pad:
    print(f"{len(pad)} pauses between parts lengthened to {a.pause} s: {added} s of silence added in all, at " + " ".join(f"{t:.1f}" for t, _ in pad))
print(f"{len(parts)} parts; {done} timed from the script's own tokens, {len(parts) - done} from the transcription")
print("\n".join(report))
print("the voice", round(a.seconds + added, 3), "s; the film", cuts[-1], "s; parts begin at", " ".join(f"{c:.1f}" for c in cuts[:-1]))
