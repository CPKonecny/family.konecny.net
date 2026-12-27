#!/usr/bin/env python3
"""The camera for the narrated tour: films a built copy of the site at a phone's size, frame by frame.

Who is on screen: people who have died, and the people in ALLOWED (Chris, who is "me" in the film, and his parents,
with his leave of 26 Dec 2026). Every other living person's name is kept off the screen four ways:
  - the tree and the search box are given their data with those names taken out (routes(), below);
  - links and buttons that lead to them are taken off each page before a frame is drawn (tidy());
  - a label of the site's own that uses a living relative's first name (MASK) is taken off the same way;
  - check() reads the words on screen and stops the film if one of their names, or a MASK word, is there.
A child under 18 has no name on the site at all ("Living child"), so those placeholders are left as they are.

dry=True films nothing: every outline, mark and tap is saved as a still instead (OUT/stills/), which is how a
part is checked before the film is made.
"""
import io, json, pathlib, re, subprocess, sys, time, unicodedata
from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

W, H, DPR, FPS, PORT = 390, 844, 2, 30, 8765
ALLOWED = ("I0141", "I0142", "I0026")
STAND_IN = "Living relative"
MASK = ("Jessica",)          # first names of living relatives that the site's own labels use ("Jessica’s family")
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
      "Version/17.5 Mobile/15E148 Safari/604.1")
RED = (196, 58, 44)

# takes a living person's links and buttons off the page, with the dot that separated them from their neighbours
HIDE = r"""([allowed, extra, mask]) => { const L = window.__living || new Set(); let n = 0;
  const idOf = a => ((a.getAttribute('href') || '').match(/\/person\/(I\d+)/) || [])[1] || a.getAttribute('data-id') || a.getAttribute('data-go') || a.getAttribute('data-step') || a.getAttribute('data-walk') || a.getAttribute('data-k');
  const gone = e => { e.style.setProperty('display', 'none', 'important'); e.setAttribute('data-film-hidden', '1'); };
  for (const a of document.querySelectorAll('a[href*="/person/I"], button[data-id], button[data-go], button[data-step], button[data-walk], li[data-k]')) {
    const id = idOf(a); if (!id || !L.has(id) || allowed.includes(id) || a.getAttribute('data-film-hidden') || a.classList.contains('minor')) continue;
    if (a.closest('.tx-rel-way') && /^Living( relative)?$/.test(a.textContent.trim())) continue;       // a step in a relationship's path: the tree was given no name for it
    const box = a.closest('li, .station, .card, tr') || a; n++;
    if (box !== a) { gone(box); continue; }
    let next = a.nextSibling;                                   // inline: the name, its "living", its relation word, and one separator
    gone(a);
    while (next && (next.nodeType === 3 ? !/[·,;]/.test(next.textContent) : /^(yrs|rel)$/.test(next.className || ''))) { const x = next; next = next.nextSibling; if (x.nodeType === 1) gone(x); else x.textContent = ' '; }
    const sep = t => t && t.nodeType === 3 && /^\s*[·,]\s*$/.test(t.textContent);
    let prev = a.previousSibling; while (prev && prev.nodeType === 1 && prev.getAttribute('data-film-hidden')) prev = prev.previousSibling;
    if (sep(next)) next.textContent = ' '; else if (sep(prev)) prev.textContent = ' ';
  }
  for (const g of document.querySelectorAll('dl.tx-kin > div, .kinlist > div')) {            // a family group that the hiding has emptied goes too
    const dd = g.querySelector('dd'); if (!dd || g.getAttribute('data-film-hidden')) continue;
    const kids = [...dd.querySelectorAll('a, button')];
    if (kids.length && kids.every(k => k.closest('[data-film-hidden]')) && !dd.innerText.replace(/[\s·,;]/g, '')) gone(g); }
  for (const sel of extra) for (const e of document.querySelectorAll(sel)) { if (!e.getAttribute('data-film-hidden')) { e.style.setProperty('visibility', 'hidden', 'important'); e.setAttribute('data-film-hidden', '1'); n++; } }
  if (mask.length) { const re = new RegExp('\\b(' + mask.join('|') + ')\\b'), w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), hits = [];
    for (let t = w.nextNode(); t; t = w.nextNode()) if (re.test(t.textContent) && t.parentElement && !/^(SCRIPT|STYLE)$/.test(t.parentElement.tagName) && !t.parentElement.closest('[data-film-hidden]')) hits.push(t.parentElement);
    for (const e of hits) { const box = e.closest('li, article.rcard, small, p, h3, dd') || e; if (box.getAttribute('data-film-hidden')) continue;
      if (/^(LI|ARTICLE)$/.test(box.tagName)) gone(box); else box.style.setProperty('visibility', 'hidden', 'important'); box.setAttribute('data-film-hidden', '1'); n++; } }
  return n; }"""

# the words on screen now, one string for each element that holds text of its own
SEEN = r"""() => { const out = [], vw = innerWidth, vh = innerHeight;
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let t = walker.nextNode(); t; t = walker.nextNode()) {
    const s = t.textContent.replace(/\s+/g, ' ').trim(); if (s.length < 3) continue;
    const e = t.parentElement; if (!e || /^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE)$/.test(e.tagName)) continue;
    const r = document.createRange(); r.selectNodeContents(t); const b = r.getBoundingClientRect();
    if (!b.width || !b.height || b.bottom <= 0 || b.top >= vh || b.right <= 0 || b.left >= vw) continue;
    const cs = getComputedStyle(e); if (cs.visibility === 'hidden' || cs.display === 'none' || +cs.opacity === 0) continue;
    let hid = false; for (let p = e; p && p !== document.body; p = p.parentElement) { const c = getComputedStyle(p); if (c.display === 'none' || c.visibility === 'hidden' || (p.tagName === 'DETAILS' && !p.open && !t.parentElement.closest('summary'))) { hid = true; break; } }
    if (hid) continue;
    const el = document.elementFromPoint(Math.min(vw - 1, Math.max(0, b.left + Math.min(b.width, 40) / 2)), Math.min(vh - 1, Math.max(0, b.top + b.height / 2)));
    out.push([s, !!(el && (el === e || e.contains(el) || el.contains(e)))]);
  } return out; }"""


def ease(t):
    return t * t * (3 - 2 * t)


def fold(s):
    return re.sub(r"\s+", " ", "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c)).lower()).strip()


class Stop(SystemExit):
    pass


class Film:
    def __init__(self, site, out, parts, timing, dry=False):
        """parts: the texts as written. timing: {"cuts": where each part begins and the end, "words": per part [{"s"}]}."""
        self.site, self.out, self.parts, self.timing, self.dry = pathlib.Path(site), pathlib.Path(out), parts, timing, dry
        self.out.mkdir(parents=True, exist_ok=True)
        (self.out / "stills").mkdir(exist_ok=True)
        self.still_n = 0
        bundle = json.loads((self.site / "data" / "bundle.json").read_text(encoding="utf-8"))
        people = bundle["people"]
        self.living = sorted(i for i, p in people.items() if p.get("status") != "full")
        self.names = self.guard_names(people)
        self.srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1"], cwd=str(self.site),
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(0.8)
        self.pw = sync_playwright().start()
        self.br = self.pw.chromium.launch(executable_path="/usr/bin/google-chrome", headless=True, args=["--no-sandbox"])
        self.cx = self.context()            # ordinary pages: the page's own clock
        self.cxc = self.context()           # the tree and the map: a clock the film steps, a thirtieth of a second a frame
        self.cxc.clock.install(time="2026-12-26T12:00:00")
        self.cxc.clock.pause_at("2026-12-26T12:00:01")          # from here that clock moves only when run() steps it
        self.pg, self.pgc = self.cx.new_page(), self.cxc.new_page()
        self.page = self.pg
        self.enc = self.last = None
        self.n = self.target = self.part = 0
        self.log, self.extra_hide, self.errors = [], [], []
        for pg in (self.pg, self.pgc):
            pg.on("pageerror", lambda e: self.errors.append(str(e)))

    # ---- who may be named
    def guard_names(self, people):
        """The names the film must never show: each living person's, in the forms the site writes, unless someone
        who has died (or is allowed) is written the same way."""
        def forms(p):
            n = p["name"]; out = {n.get("display", "")}
            first, sur = (n.get("first") or "").split(" ")[:1], n.get("surname") or ""
            if first and sur:
                out.add(first[0] + " " + sur)
            for a in p.get("alt_names") or []:
                out.add(a.get("display", ""))
                f2, s2 = (a.get("first") or "").split(" ")[:1], a.get("surname") or ""
                if f2 and s2:
                    out.add(f2[0] + " " + s2)
                if first and s2 and sur and s2 != sur:
                    out.add(f"{first[0]} ({sur}) {s2}"); out.add(f"{n.get('first')} ({sur}) {s2}")
            return {fold(x) for x in out if len(x.split()) >= 2}
        safe = set()
        for i, p in people.items():
            if p.get("status") == "full" or i in ALLOWED:
                safe |= forms(p)
        bad = {}
        for i, p in people.items():
            if p.get("status") != "full" and i not in ALLOWED and not p.get("minor"):     # a child under 18 has no name here:
                for f in forms(p) - safe - {"living child"}:                             # the site writes "Living child"
                    bad[f] = i

        # the same people written another way ("Marie Novak" for "Marie (Dvorak) Novak"): a first name with any surname
        # of theirs after it, at most two words between; never a pairing that someone who has died also has
        def pairs(p, every=False):                               # every: each of the given names, not the first alone
            n = p["name"]; firsts = {w for x in [n] + list(p.get("alt_names") or []) for w in fold(x.get("first") or "").split(" ")[:None if every else 1]} | {fold(n.get("call") or "")}
            surs = {fold(x.get("surname") or "") for x in [n] + list(p.get("alt_names") or [])}
            surs |= {fold(w.strip("()")) for x in [n] + list(p.get("alt_names") or []) for w in (x.get("display") or "").split() if w.startswith("(")}
            return {(a, b) for a in firsts for b in surs if len(a) > 1 and len(b) > 1}
        safe_pairs = set()
        for i, p in people.items():
            if p.get("status") == "full" or i in ALLOWED:
                safe_pairs |= pairs(p, every=True)
        self.pairs = []
        for i, p in people.items():
            if p.get("status") != "full" and i not in ALLOWED and not p.get("minor"):
                for a, b in sorted(pairs(p) - safe_pairs):
                    self.pairs.append((a, re.compile(rf"\b{re.escape(a)}\b(?:\s+[\w().'’-]+){{0,2}}\s+\(?{re.escape(b)}\b"), i))
        return bad

    def context(self):
        cx = self.br.new_context(viewport={"width": W, "height": H}, device_scale_factor=DPR, is_mobile=True, has_touch=True,
                                 user_agent=UA, locale="en-US", color_scheme="light", reduced_motion="no-preference")
        cx.add_init_script("window.__living = new Set(%s);" % json.dumps(self.living))
        self.routes(cx)
        return cx

    def routes(self, cx):
        hide = set(self.living) - set(ALLOWED)

        def tree(route):
            d = json.loads((self.site / "data" / "tree.json").read_text(encoding="utf-8"))
            for i, p in d["P"].items():
                if i in hide:
                    p["n"], p["f"], p["s"] = STAND_IN, STAND_IN.split()[0], STAND_IN.split()[1]
                    p.pop("m", None)
            body = json.dumps(d, ensure_ascii=False)
            for i in hide:                                        # proof that no such name is left in what the tree is given
                pass
            route.fulfill(status=200, content_type="application/json", body=body)

        def search(route):
            d = json.loads((self.site / "data" / "search.json").read_text(encoding="utf-8"))
            d["people"] = [r for r in d["people"] if r[0] not in hide]
            route.fulfill(status=200, content_type="application/json", body=json.dumps(d, ensure_ascii=False))

        def tree_page(route):                                    # the tree's own debug hook: where each person is drawn
            body = (self.site / "tree" / "index.html").read_text(encoding="utf-8").replace('id="tx" data-src=', 'id="tx" data-debug data-src=', 1)
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body=body)

        cx.route(re.compile(r"/tree/(\?[^#]*)?$"), tree_page)
        cx.route("**/data/tree.json", tree)
        cx.route("**/data/search.json", search)

    # ---- frames
    def grab(self):
        self.last = self.page.screenshot(type="jpeg", quality=92)
        return self.last

    def emit(self, jpeg, n=1):
        n = max(0, min(n, self.target - self.n) if self.target else n)
        if not self.dry:
            for _ in range(n):
                self.enc.stdin.write(jpeg)
        self.n += n

    def still(self, jpeg, what=""):
        """In a dry run: keep this frame to look at, named for the part, its order and the second it falls at."""
        if self.dry:
            self.still_n += 1
            name = re.sub(r"[^a-z0-9]+", "-", what.lower()).strip("-")[:38]
            (self.out / "stills" / f"p{self.part:02d}-{self.still_n:02d}-{self.t():05.1f}s-{name}.jpg").write_bytes(jpeg)

    def t(self):
        return self.n / FPS

    def hold(self, sec):
        self.emit(self.grab(), round(sec * FPS))

    def until(self, t):
        if round(t * FPS) > self.n:
            self.emit(self.grab(), round(t * FPS) - self.n)

    def cue(self, phrase, lead=0.15, nth=0):
        """Seconds into this part's pictures at which the voice begins these words."""
        text, words = self.parts[self.part - 1], self.timing["words"][self.part - 1]
        i = -1
        for _ in range(nth + 1):
            i = text.index(phrase, i + 1)
        return max(0.0, words[len(text[:i].split())]["s"] - self.timing["cuts"][self.part - 1] - lead)

    def at(self, phrase, lead=0.15, nth=0):
        """Hold what is on screen until the voice reaches these words."""
        t = self.cue(phrase, lead, nth)
        if round(t * FPS) < self.n - 3:
            self.log.append(f"part {self.part}: late for “{phrase}” by {self.t() - t:.2f} s")
        self.until(t)
        return t

    def left(self):
        return (self.target - self.n) / FPS

    def scroll(self, y1, sec, y0=None):
        y0 = self.page.evaluate("scrollY") if y0 is None else y0
        frames = max(1, round(sec * FPS))
        if self.dry:                                             # no film, but every stretch of page the scroll passes is read
            for k in range(1, max(2, int(abs(y1 - y0) // 240) + 1)):
                self.jump(y0 + (y1 - y0) * k / max(2, int(abs(y1 - y0) // 240) + 1), read=False); self.check("during a scroll")
            self.jump(y1, read=False); self.check("after a scroll"); self.emit(self.grab(), frames); return
        seen = y0
        for i in range(1, frames + 1):
            y = y0 + (y1 - y0) * ease(i / frames)
            self.page.evaluate("y => scrollTo({top: y, behavior: 'instant'})", y)
            if abs(y - seen) >= 240:                             # what scrolls past is on screen too: read it before the frame is drawn
                seen = y; self.check("during a scroll")
            self.emit(self.grab())
        self.check("after a scroll")

    def scroll_el(self, sel, y1, sec):
        y0 = self.page.evaluate("s => document.querySelector(s).scrollTop", sel)
        y1 = min(y1, self.page.evaluate("s => { const e = document.querySelector(s); return e.scrollHeight - e.clientHeight; }", sel))
        frames = max(1, round(sec * FPS))
        if self.dry:
            for k in range(1, max(2, int(abs(y1 - y0) // 240) + 1)):
                self.page.evaluate("([s, y]) => { document.querySelector(s).scrollTop = y; }", [sel, y0 + (y1 - y0) * k / max(2, int(abs(y1 - y0) // 240) + 1)]); self.check("during a scroll")
            self.page.evaluate("([s, y]) => { document.querySelector(s).scrollTop = y; }", [sel, y1]); self.emit(self.grab(), frames); self.check("after a scroll"); return
        seen = y0
        for i in range(1, frames + 1):
            y = y0 + (y1 - y0) * ease(i / frames)
            self.page.evaluate("([s, y]) => { document.querySelector(s).scrollTop = y; }", [sel, y])
            if abs(y - seen) >= 240:
                seen = y; self.check("during a scroll")
            self.emit(self.grab())
        self.check("after a scroll")

    def y_of(self, sel, pad=76, nth=0):
        return self.page.evaluate("([s, pad, nth]) => { const e = document.querySelectorAll(s)[nth]; return e ? Math.max(0, e.getBoundingClientRect().top + scrollY - pad) : null; }", [sel, pad, nth])

    def y_text(self, text, tags="h2,h3", pad=76, nth=0):
        return self.page.evaluate("""([text, tags, pad, nth]) => { const e = [...document.querySelectorAll(tags)].filter(e => e.textContent.replace(/\\s+/g, ' ').trim().startsWith(text) && e.getBoundingClientRect().width)[nth];
            return e ? Math.max(0, e.getBoundingClientRect().top + scrollY - pad) : null; }""", [text, tags, pad, nth])

    def jump(self, y, read=True):
        self.page.evaluate("y => scrollTo({top: y, behavior: 'instant'})", y)
        if read:                                                 # a new stretch of page: read it before a frame of it is drawn
            self.check("after a jump down the page")

    def xfade(self, frames=8, before=None):
        if self.dry:
            self.emit(self.grab(), frames); return
        a = Image.open(io.BytesIO(before or self.last)).convert("RGB")
        b_raw = self.grab()
        b = Image.open(io.BytesIO(b_raw)).convert("RGB")
        for i in range(1, frames):
            buf = io.BytesIO(); Image.blend(a, b, ease(i / frames)).save(buf, "JPEG", quality=90); self.emit(buf.getvalue())
        self.emit(b_raw)

    def live(self):
        """On the tree and the map, whose clock the film steps."""
        return self.page is self.pgc

    def ring(self, x, y, frames=10):
        """A finger's tap at (x, y), in page pixels, drawn on the frame last shown."""
        base = Image.open(io.BytesIO(self.grab())).convert("RGBA")
        for i in ([frames // 2] if self.dry else range(frames)):
            if self.live() and not self.dry and i:
                self.run(1000 / FPS); base = Image.open(io.BytesIO(self.grab())).convert("RGBA")
            k = i / (frames - 1)
            r = (13 + 21 * ease(k)) * DPR
            layer = Image.new("RGBA", base.size, (0, 0, 0, 0)); d = ImageDraw.Draw(layer)
            a = int(170 * (1 - k * 0.8))
            d.ellipse([x * DPR - r, y * DPR - r, x * DPR + r, y * DPR + r], fill=RED + (a // 2,), outline=RED + (min(255, a + 70),), width=3 * DPR)
            buf = io.BytesIO(); Image.alpha_composite(base, layer).convert("RGB").save(buf, "JPEG", quality=90)
            self.emit(buf.getvalue(), frames if self.dry else 1); self.still(buf.getvalue(), "tap")

    def rect(self, sel=None, text=None, nth=0, tags="span,em,b,i,small,p,a,h1,h2,h3,li,dt,dd,button,summary,time,strong,div"):
        """Where something on screen is: by selector, or the smallest element whose words start with text."""
        return self.page.evaluate("""([sel, text, nth, tags]) => { let els = [...document.querySelectorAll(sel || tags)];
            const norm = s => s.replace(/\\s+/g, ' ').trim().toLowerCase();
            if (text) { els = els.filter(e => norm(e.textContent).startsWith(text.toLowerCase())); els = els.filter(e => !els.some(o => o !== e && e.contains(o))); }
            els = els.filter(e => { const r = e.getBoundingClientRect(), c = getComputedStyle(e); return r.width && r.height && c.visibility !== 'hidden'; });
            const e = els[nth]; if (!e) return null; const r = e.getBoundingClientRect();           // the nth on the page, which must be on screen now
            return r.bottom > 0 && r.top < innerHeight ? [r.left, r.top, r.right, r.bottom] : null; }""", [sel, text, nth, tags])

    def rects_of(self, sel, phrase, nth=0):
        """Where these words are inside an element: one box for each line they run over."""
        return self.page.evaluate("""([sel, phrase, nth]) => { const els = [...document.querySelectorAll(sel)].filter(e => e.textContent.replace(/\\s+/g, ' ').includes(phrase) && e.getBoundingClientRect().width);
            const root = els.filter(e => !els.some(o => o !== e && e.contains(o)))[nth]; if (!root) return null;
            const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT); let nodes = [], full = '';
            for (let t = w.nextNode(); t; t = w.nextNode()) { nodes.push([t, full.length]); full += t.textContent; }
            const flat = full.replace(/\\s/g, ' '); let at = flat.indexOf(phrase);
            if (at < 0) { const m = flat.match(new RegExp(phrase.replace(/[.*+?^${}()|[\\]\\\\]/g, '\\\\$&').replace(/ /g, '\\\\s+'))); if (!m) return null; at = m.index; phrase = m[0]; }
            const pos = i => { for (let k = nodes.length - 1; k >= 0; k--) if (nodes[k][1] <= i) return [nodes[k][0], i - nodes[k][1]]; };
            const r = document.createRange(), a = pos(at), b = pos(at + phrase.length - 1); r.setStart(a[0], a[1]); r.setEnd(b[0], b[1] + 1);
            const lines = []; for (const c of r.getClientRects()) { if (c.width < 2) continue; const l = lines.find(l => Math.abs(l[1] - c.top) < 4);
                if (l) { l[0] = Math.min(l[0], c.left); l[2] = Math.max(l[2], c.right); l[3] = Math.max(l[3], c.bottom); } else lines.push([c.left, c.top, c.right, c.bottom]); }
            return lines; }""", [sel, phrase, nth])

    def overlay(self, shapes, sec=1.5, until=None, what=""):
        """Outlines (and highlighter marks) drawn on the frame for a moment, fading in and out; never on the page."""
        frames = round(sec * FPS) if until is None else max(8, round(until * FPS) - self.n)
        base = Image.open(io.BytesIO(self.grab())).convert("RGBA")
        made = {}
        for i in ([frames // 2] if self.dry else range(frames)):
            k = round(min(1, (i + 1) / 6) * min(1, (frames - i) / 7), 2)
            if k not in made:
                layer = Image.new("RGBA", base.size, (0, 0, 0, 0)); d = ImageDraw.Draw(layer)
                for kind, r in shapes:
                    box = [r[0] * DPR, r[1] * DPR, r[2] * DPR, r[3] * DPR]
                    if kind == "mark":
                        d.rounded_rectangle(box, radius=4 * DPR, fill=(255, 196, 0, int(92 * k)), outline=RED + (int(200 * k),), width=2 * DPR)
                    else:
                        d.rounded_rectangle(box, radius=7 * DPR, outline=RED + (int(255 * k),), width=3 * DPR)
                buf = io.BytesIO(); Image.alpha_composite(base, layer).convert("RGB").save(buf, "JPEG", quality=90); made[k] = buf.getvalue()
            self.emit(made[k], frames if self.dry else 1)
        self.still(made[max(made)], what)

    def box(self, sel=None, text=None, sec=1.5, pad=5, nth=0, r=None, until=None):
        """An outline round something for a moment."""
        r = r or self.rect(sel, text, nth)
        if not r:
            self.log.append(f"part {self.part}: nothing to outline for {sel or text!r}")
            self.emit(self.grab(), round(sec * FPS) if until is None else max(0, round(until * FPS) - self.n)); self.still(self.last, "MISSING " + str(sel or text)); return
        r = [max(3, r[0] - pad), max(3, r[1] - pad), min(W - 3, r[2] + pad), min(H - 3, r[3] + pad)]
        self.overlay([("box", r)], sec, until, str(sel or text))

    def mark(self, sel, phrase, sec=1.5, until=None, nth=0):
        """A highlighter over some words inside a paragraph."""
        lines = self.rects_of(sel, phrase, nth)
        if not lines:
            self.log.append(f"part {self.part}: nothing to mark for “{phrase}” in {sel}")
            self.emit(self.grab(), round(sec * FPS) if until is None else max(0, round(until * FPS) - self.n)); self.still(self.last, "MISSING " + phrase); return
        self.overlay([("mark", [l[0] - 3, l[1] - 1, l[2] + 3, l[3] + 1]) for l in lines if l[3] > 0 and l[1] < H], sec, until, phrase)

    def show(self, sel=None, text=None, nth=0, at=0.32, sec=0.7, tags="h2,h3"):
        """Scroll so that something sits a third of the way down the screen."""
        y = self.page.evaluate("""([sel, text, nth, tags]) => { let els = [...document.querySelectorAll(sel || tags)];
            if (text) els = els.filter(e => e.textContent.replace(/\\s+/g, ' ').trim().toLowerCase().startsWith(text.toLowerCase()));
            els = els.filter(e => e.getBoundingClientRect().width); const e = els[nth]; return e ? e.getBoundingClientRect().top + scrollY : null; }""", [sel, text, nth, tags])
        if y is None:
            self.log.append(f"part {self.part}: nothing to scroll to for {sel or text!r}"); return
        top = max(0, min(y - H * at, self.page.evaluate("document.documentElement.scrollHeight - innerHeight")))
        self.scroll(top, sec) if sec else self.jump(top)

    def row(self, sel, nth=0, head=False):
        """Where a row of a list is. head: its own line only, without a list nested in it."""
        return self.page.evaluate("""([sel, nth, head]) => { const e = [...document.querySelectorAll(sel)].filter(e => e.getBoundingClientRect().width)[nth]; if (!e) return null;
            let r = e.getBoundingClientRect(), b = [r.left, r.top, r.right, r.bottom];
            if (head) { const sub = e.querySelector('ul, ol'); if (sub) b[3] = sub.getBoundingClientRect().top - 2; }
            return b; }""", [sel, nth, head])

    def y_phrase(self, sel, phrase, at=0.4, nth=0):
        """How far down to scroll so that these words sit this far down the screen."""
        y = self.page.evaluate("""([sel, phrase, nth]) => { const els = [...document.querySelectorAll(sel)].filter(e => e.textContent.replace(/\\s+/g, ' ').includes(phrase) && e.getBoundingClientRect().width);
            const e = els.filter(e => !els.some(o => o !== e && e.contains(o)))[nth]; return e ? e.getBoundingClientRect().top + scrollY : null; }""", [sel, phrase, nth])
        if y is None:
            self.log.append(f"part {self.part}: nothing to scroll to for “{phrase}”"); return self.page.evaluate("scrollY")
        return max(0, min(y - H * at, self.page.evaluate("document.documentElement.scrollHeight - innerHeight")))

    def show_text(self, sel, phrase, at=0.4, sec=0.5, nth=0):
        y = self.y_phrase(sel, phrase, at, nth)
        self.scroll(y, sec) if sec else self.jump(y)

    # ---- the page
    def use(self, page):
        self.page = page

    def go(self, path, wait=450, fade=True, y=None, ticks=0):
        before = self.last
        self.page.goto(f"http://127.0.0.1:{PORT}{path}", wait_until="load")
        if ticks:
            self.tick(ticks)
        self.page.wait_for_timeout(wait)
        self.tidy()
        if y is not None:
            self.jump(y() if callable(y) else y)
            self.page.wait_for_timeout(80)
        self.check(f"on opening {path}")
        if fade and before is not None:
            self.xfade(before=before)
        else:
            self.grab()
        self.still(self.last, "open " + path)

    def run(self, ms):
        """Step the tree's and the map's clock on by so many milliseconds (whole ones: what is left over is kept
        and added to the next step, so thirty steps make a second exactly)."""
        self.owed = getattr(self, "owed", 0.0) + ms
        whole = int(self.owed)
        if whole > 0:
            self.cxc.clock.run_for(whole); self.owed -= whole

    def tick(self, ms, step=1000 / FPS):
        """Let the stepped clock run on, without filming."""
        done = 0.0
        while done < ms:
            self.run(step); done += step

    def roll(self, sec, each=None, speed=1.0, what="roll"):
        """Film the tree or the map as its clock runs: one frame for each thirtieth of a second (speed: how much
        faster than life the page's own clock runs)."""
        frames = round(sec * FPS)
        if self.dry:
            for i in range(0, frames, 3):
                self.run(3000 / FPS * speed)
                if each:
                    each(i)
            self.tidy(); self.check("while rolling"); self.emit(self.grab(), frames); self.still(self.last, what); return
        for i in range(frames):
            self.run(1000 / FPS * speed)
            if each:
                each(i)
            if i % 15 == 0:
                self.tidy(); self.check("while rolling")
            self.emit(self.grab())

    def timelapse(self, points, rate, what="timelapse"):
        """Film the page while its clock is run faster or slower than life, so that something that moves `rate` a
        second of the page's own time (the map's year, 7 a second while it plays) passes through these points:
        [(seconds into the part, value), ...], in a straight line between one point and the next."""
        def value(t):
            for (t0, v0), (t1, v1) in zip(points, points[1:]):
                if t <= t1:
                    return v0 + (v1 - v0) * max(0.0, min(1.0, (t - t0) / (t1 - t0)))
            return points[-1][1]
        self.until(points[0][0])
        end = round(points[-1][0] * FPS)
        if self.dry:
            for t1, v1 in points[1:]:
                self.run((v1 - value(self.n / FPS)) / rate * 1000)
                self.tidy(); self.check("in the time-lapse"); self.emit(self.grab(), round(t1 * FPS) - self.n); self.still(self.last, f"{what} {v1:.0f}")
            return
        while self.n < end and self.n < self.target:
            t = self.n / FPS
            self.run((value(t + 1 / FPS) - value(t)) / rate * 1000)
            if self.n % 15 == 0:
                self.tidy(); self.check("in the time-lapse")
            self.emit(self.grab())

    def roll_until(self, t, **kw):
        if round(t * FPS) > self.n:
            self.roll((round(t * FPS) - self.n) / FPS, **kw)

    def standard_text(self):
        self.page.goto(f"http://127.0.0.1:{PORT}/robots.txt")
        self.page.evaluate("try { localStorage.removeItem('fk-text'); } catch (e) {}")

    def tidy(self):
        return self.page.evaluate(HIDE, [list(ALLOWED), self.extra_hide, list(MASK)])

    def check(self, where=""):
        seen = self.page.evaluate(SEEN)
        for s, on_top in seen:
            f = fold(s)
            for name, pid in self.names.items():
                if name in f and on_top:
                    raise Stop(f"part {self.part} {where}: a living person's name is on screen ({pid}, in “{s[:70]}”): stopped")
            if on_top:
                for first, rx, pid in self.pairs:
                    if first in f and rx.search(f):
                        raise Stop(f"part {self.part} {where}: a living person's name, written another way, is on screen ({pid}, in “{s[:70]}”): stopped")
            if on_top and any(re.search(rf"\b{re.escape(m)}\b", s) for m in MASK):
                raise Stop(f"part {self.part} {where}: a living relative's first name is on screen (in “{s[:70]}”): stopped")

    def centre(self, sel, nth=0):
        loc = self.page.locator(sel).nth(nth)
        b = loc.bounding_box()
        if not b:
            raise Stop(f"part {self.part}: nothing to tap at {sel}")
        return loc, b["x"] + b["width"] / 2, b["y"] + b["height"] / 2

    def node(self, pid):
        """Where a person is drawn in the tree's picture, in page pixels (from the tree's own hit list)."""
        at = self.page.evaluate("""id => { const h = (window.__tx ? window.__tx.S.hits : []).filter(h => h.id === id).pop(); if (!h) return null;
            const c = document.querySelector('#tx-cv').getBoundingClientRect(); return h.box ? [c.left + h.box.x + h.box.w / 2, c.top + h.box.y + h.box.h / 2] : [c.left + h.x, c.top + h.y]; }""", pid)
        if not at:
            raise Stop(f"part {self.part}: {pid} is not in the tree's picture")
        return at

    def tap_at(self, x, y, wait=60, ticks=0):
        """A tap on the picture itself (the tree is drawn, so there is no element to name)."""
        self.ring(x, y)
        self.page.mouse.click(x, y)
        self.tick(ticks or 1000 / FPS)                            # the picture is drawn again on its next frame, not before
        self.page.wait_for_timeout(wait); self.tidy(); self.check("after a tap on the picture")
        self.emit(self.grab()); self.still(self.last, f"after tap at {x:.0f},{y:.0f}")

    def tap(self, sel, nth=0, wait=350, fade=6, click=True, ticks=0):
        loc, x, y = self.centre(sel, nth)
        self.ring(x, y)
        before = self.last
        if click:
            loc.click()
            if ticks or self.live():
                self.tick(ticks or 1000 / FPS)                    # the tree and the map draw again on their next frame, not before
            self.page.wait_for_timeout(wait); self.tidy(); self.check(f"after a tap on {sel}")
            if fade:
                self.xfade(before=before, frames=fade)
            else:
                self.emit(self.grab())
            self.still(self.grab(), "after tap " + sel)

    def type(self, sel, text, per=3):
        self.page.locator(sel).click()
        for ch in text:
            self.page.keyboard.type(ch); self.page.wait_for_timeout(60); self.tidy(); self.check("while typing")
            if self.live() and not self.dry:
                for _ in range(per):
                    self.run(1000 / FPS); self.emit(self.grab())
            else:
                self.emit(self.grab(), per)
        self.page.wait_for_timeout(300); self.tidy(); self.check("after typing"); self.emit(self.grab(), 2); self.still(self.last, "typed " + text)

    # ---- parts
    def begin(self, k):
        self.part, self.n = k, 0
        cuts = self.timing["cuts"]
        self.target = round(cuts[k] * FPS) - round(cuts[k - 1] * FPS)
        self.tmp = self.out / f"part{k:02d}.tmp.mp4"
        self.still_n = 0
        if self.dry:
            return
        self.enc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-",
                                     "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(FPS),
                                     "-g", "60", "-movflags", "+faststart", str(self.tmp)], stdin=subprocess.PIPE)

    def finish(self):
        self.check("at its end")
        short = self.target - self.n
        if short > 0:
            self.emit(self.grab(), short)
        self.still(self.grab(), "end")
        self.log.append(f"part {self.part:2d}: {self.n} frames, {self.n / FPS:6.2f} s; the last {max(0, short) / FPS:.2f} s held")
        if self.dry:
            return
        self.enc.stdin.close()
        if self.enc.wait() != 0:
            raise Stop(f"part {self.part}: ffmpeg failed")
        self.tmp.rename(self.out / f"part{self.part:02d}.mp4")

    def close(self):
        try:
            self.br.close(); self.pw.stop()
        finally:
            self.srv.terminate()
