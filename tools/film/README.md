# The video overview ("Start here")

The page `/how-to/`, "Site overview", shows a narrated video of the site and, under it, the same words part by
part. Its button reads "Start here" for a newcomer and "Site overview" afterwards; a tap on it, on any page, opens the
video over that page and starts it, and the page's own address, the link to send somebody, opens it under one large
Play button (`site/static/site.js`). This folder is what makes the
video. Nothing here runs in the nightly build: it is made by hand, once, and remade when the site has changed
enough to make it look old.

The pages call it a video (Chris, 27 December 2026: not a film). These tools were written when it was called a
film, and keep the word in their own names and in this file; nothing a visitor reads does.

| File | What it is |
|---|---|
| `script.py` | The words: thirteen parts, each a list of captions in English (as spoken) and Czech, the pages each part links to, and how the voice is to say the names (IPA). |
| `make_tour.py` | Writes `site/tour.json` from the script: the words the page prints and the captions, with the second each caption is spoken at when it is given a take's timing. |
| `timing.py` | Makes that timing: when every word of a take is spoken, from the voice tool's own word times; and lengthens a pause between two parts that the voice made too short. |
| `camera.py` | Films a built copy of the site at a phone's size, a frame at a time, and keeps living relatives' names off the screen. |
| `tour.py` | The thirteen scenes: what the page does while each sentence is spoken. |
| `join.py` | Joins the filmed parts, lays the voice under them and writes `site/static/video/tour.mp4` and its poster. |
| `check_guard.py` | Proof that the camera refuses to film a living relative's name: on screen, part-way through a scroll, after a jump. |
| `take.json` | The timing of the take the film on the site was made from: when each word is said, where the thirteen parts begin, and the five pauses that were lengthened. |

## The film on the site

`site/static/video/tour.mp4` (5 minutes 11 seconds, 780 × 1688, 16.8 MB) and its first picture, `tour.jpg`. The
pictures were filmed on 27 December 2026 from that evening's site, set in Konec, with the button reading "Start
here" (site update 25s); the voice is take 2 of the read of 26 December (the words are `script.py` as it stands),
the same take as the first film of 26 December, so the sound is the same sample for sample. `take.json` is that
take's timing, so all of it or one part can be filmed again to it with no new read. The take itself is not kept
here: the film carries it.

A count or a date that a scene marks is read from the page on the day (`printed()` in `tour.py`): "908 dated
events", "updated 27 December 2026". A dry run says so when a page no longer prints what a scene points at.

## Making it again

```
python3 site/build.py --out /tmp/site                                   # the site to film, from today's data (*)
python3 tools/film/timing.py take.json --head ... --tail ... --pause 1.2  # when each word of the take is said (the head of the file says how)
python3 tools/film/check_guard.py /tmp/site                             # the camera stops at a living relative's name: 11 cases
python3 tools/film/tour.py /tmp/site /tmp/film --timing take.json --dry # no film: a still of every outline, mark and tap
python3 tools/film/tour.py /tmp/site /tmp/film --timing take.json       # films part01.mp4 ... part13.mp4
python3 tools/film/join.py /tmp/film --voice take.mp3 --timing take.json  # -> site/static/video/tour.mp4, tour.jpg
python3 tools/film/make_tour.py take.json --made 2026-12-27             # -> site/tour.json, with the captions' times; --made is the day it was filmed
python3 site/test_site.py how_to && python3 tools/check_stories.py
```

(*) The film shows the site with the video on it: the button on the home page reads "Start here · a five-minute
video overview". So the copy that is filmed is built with a video in place: the last one, or any short mp4 at
`site/static/video/tour.mp4`, and a `tour.json` that has times (`build.py --tour`). The camera is a newcomer: it
never opens `/how-to/`, so the button stays "Start here" all the way through.

It needs Playwright with Chrome, Pillow and ffmpeg, which the site's build does not. One part can be filmed again
alone (`--parts 5`); each part is exactly as long as the voice takes for it, so the others stay in step.

## The voice

A computer voice (ElevenLabs, model `eleven_v4`, the voice "Kateřina"), given `script.prompt()`: the words with each
name replaced by its sound in IPA, so that Konečný, Svatý Štěpán and Mostiště are said as they are said at home.
A new read is only needed when the words change. Changing the words means a new take, a new timing and a new film,
in that order; changing only a picture means filming that part again.

The words are agreed with Chris before a read is made: a read costs credits and ten minutes of his listening. Their
tone is the site's own (Chris, 26 December 2026): understated, matter of fact, no marketing and nothing flowery.
The film says what is here and what was done, and gives numbers that a page of the site prints (the scene shows
them on About as they are said).

The voice does not always leave a long pause where the script asks for one. `timing.py --pause 1.2` lengthens the
short ones in the timing, and `join.py --timing` puts the same silence into the voice, in the middle of each pause.
The take itself is kept as it was read.

## Who may be seen

The site names living relatives; the film does not. Only people who have died are named on screen, with three
exceptions that Chris allowed on 26 December 2026: himself and his parents (`camera.ALLOWED`). The camera keeps to
that in four ways, and stops the filming rather than show a name:

- the tree and the search box are given their data with every other living name replaced by "Living relative";
- links and buttons that lead to a living relative are taken off each page before a frame is drawn, and so is a
  label of the site's own that uses a living relative's first name (`camera.MASK`);
- a source whose title names a living relative is opened below its title, and an author's line under a title is hidden;
- the words on screen are read before they are filmed: when a page opens, after every tap and typed letter, as a
  page scrolls (every 240 pixels of it, so nothing passes unread), as the tree and the map move, and at each part's
  end. A living relative's name among them, in any of the ways the site writes it, stops the film with the
  person's ID. A dry run reads the same stretches of every page.

The tree and the map are drawn on a canvas, where words cannot be read back. That is why the tree's data is
changed before it is drawn (the first way above). The map needs no change: it draws from `lives.json`, which holds
no living person, because the site shows no dates or places for the living.

Children under 18 are never named anywhere on the site, so the film shows the site's own "Living child". The
famous cousins on the Stories page are public figures and are left as the page has them.

No living person's full name is written in this folder: the scenes point at people by ID, and the one first name
the camera masks is one that the site's own labels already print.
