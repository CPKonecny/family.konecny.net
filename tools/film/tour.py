#!/usr/bin/env python3
"""Makes the video overview, the site's "Start here", from a built copy of the site and the timing of a take of the voice.
(The pages call it a video; these tools were written when it was called a film, and keep the word.)

  python3 tools/film/tour.py SITE_DIR OUT_DIR --timing timing.json [--parts 1,5] [--dry]

One file for each part (OUT_DIR/part01.mp4 ...), each exactly as long as the voice takes for that part, so the parts
join with no drift and one part can be made again alone. --dry films nothing and keeps a still of every outline,
mark and tap in OUT_DIR/stills/ instead. join() puts the parts and the voice together.

Each part is a function below: what the page does, cued to the words ("at(...)" waits for the voice to reach them).
"""
import argparse, json, pathlib, re, sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import camera, script                                           # noqa: E402

PETER, FRANK, ME = "I0145", "I0143", "I0141"
VERONIKA = "I0148"                      # Peter's mother
COUSIN = "I0310"                        # a third cousin of Chris's; living, so the film shows "Living relative" (camera.STAND_IN)
OLDEST_REGISTER = "O0531"               # Radnice parish, deaths, 27 January 1740: the earliest Czech register entry in the archive
CZECH_REGISTER = "O0186"                # Štítná parish, births, 1870: a transcription with the Czech of the entry in it
REUNION_BOOK, PARENTS_PAPERS, FAMILY_CHART = "S0234", "S0385", "S0386"


def part1(f):       # Welcome
    f.use(f.pg); f.go("/", fade=False)
    f.at("This is the"); f.box(".wordmark", until=f.cue("Nearly six"))
    f.show(".door", nth=0, at=0.16, sec=0.8)
    f.box(".door .dm", nth=0, until=f.cue("over more than"))
    f.show(".door", nth=2, at=0.2, sec=0.7)
    f.mark(".door .ds", "from 1565 to 2025", until=f.cue("from a passenger"))
    f.scroll(0, 0.8)
    f.box(".tagline", until=f.cue("And it isn't"))
    f.show(".door", nth=3, at=0.2, sec=0.9)
    f.at("Each fact shows")
    f.mark(".door .ds", "What was read from each, who it names, how far it can be trusted.", until=f.cue("Let me show"))
    f.scroll(0, 1.0)
    f.at("It takes a few"); f.box(".btn-how", sec=1.6)


def part2(f):       # Find someone
    f.use(f.pg)
    if f.page.url.rstrip("/").count("/") != 2:
        f.go("/", fade=False)
    f.jump(0)
    f.at("Start with a name"); f.tap("#home-q", click=False)
    f.at("Type it in"); f.type("#home-q", "konecny petr")
    f.at("then tap the one"); f.box("#home-results li a", nth=0, until=f.cue("Accents don't"))
    f.box("#home-q", sec=1.5)
    f.mark("#home-results li a", "Petr Pavel Konečný", until=f.cue("Or open People"))
    f.go("/people/")
    f.at("for everyone"); f.box(".letters", until=f.cue("for everyone") + 2.4)


def part3(f):       # A person's page
    f.use(f.pg); f.go(f"/person/{PETER}/")
    f.at("This is Petr"); f.box(".phead h1", until=f.cue("known in America"))
    f.box(".phead .aka", until=f.cue("He was born"))
    f.box(".phead .span .pl", nth=0, until=f.cue("and sailed"))
    f.mark(".brief", "He arrived at New York in 1913.", until=f.cue("First comes"))
    f.box(".brief", until=f.cue("then his family"))
    f.show("#family", at=0.1, sec=0.8)
    f.at("parents,"); f.box("#family .kinlist > div", nth=0, until=f.cue("brothers and"))
    f.box("#family .kinlist > div", nth=1, until=f.cue("wife and"))
    f.box("#family .kinlist > div", nth=2, until=f.cue("Tap any name"))
    f.tap("#family .kinlist a.p", nth=0, click=False)


def part4(f):       # How sure, and who has checked
    f.use(f.pg)
    if f"/person/{PETER}/" not in f.page.url:
        f.go(f"/person/{PETER}/", fade=False)
    f.show("#life", at=0.1, sec=1.0)
    f.at("with the records"); f.box("#life li.fact .topsrc", nth=0, until=f.cue("Two marks"))
    f.show("#life li.fact", nth=0, at=0.25, sec=0.6)
    f.at("The dots are"); f.box("#life li.fact .topsrc .conf", nth=0, until=f.cue("The stamp says"))
    f.box("#life li.fact .mark .stamp", nth=0, until=f.cue("Reviewed:"))
    f.show("#life .sumbar", at=0.3, sec=0.5)
    f.box("#life .sumbar .human", until=f.cue("AI-checked:"))
    f.show("#life li.fact .mark .stamp.ai", at=0.3, sec=0.6)
    f.box("#life li.fact .mark .stamp.ai", nth=0, until=f.cue("Unreviewed:"))
    f.show("#life li.fact .mark .stamp.un", at=0.3, sec=0.6)
    f.box("#life li.fact .mark .stamp.un", nth=0, until=f.cue("Needs a look:"))
    f.show("#life li.fact .mark .stamp.needs", at=0.22, sec=0.6)
    f.box("#life li.fact .mark .stamp.needs", nth=0, until=f.cue("and the page says"))
    f.box("#life li.fact .look", nth=0, sec=2.6)


def part5(f):       # The family tree
    f.use(f.pgc); f.go(f"/tree/#tree-{ME}", ticks=2600, fade=False)          # everyone in one picture
    f.roll_until(f.cue("and you can walk") - 0.35)
    f.tap('[data-lens="long"]', fade=0, wait=30); f.roll_until(f.cue("Tap a person") - 0.3)
    f.tap_at(*f.node(FRANK)); f.roll_until(f.cue("then Father") - 0.25)
    f.tap(f'#tx-panel [data-step="{PETER}"]', fade=0, wait=30); f.roll_until(f.cue("or Mother") - 0.3)
    f.tap(f'#tx-panel [data-step="{VERONIKA}"]', fade=0, wait=30); f.roll_until(f.cue("or Children") - 0.3)
    f.tap("#tx-panel [data-kids]", fade=0, wait=30); f.roll_until(f.cue("to come forward") - 0.3)
    f.tap(f'#tx-kids [data-go="{PETER}"]', fade=0, wait=30); f.roll_until(f.cue("Find your own") - 0.1)
    f.type("#tx-q", "christopher"); f.roll_until(f.cue("and choose") + 0.1)
    f.tap(f'#tx-results [data-id="{ME}"]', fade=0, wait=30); f.roll_until(f.cue("This is me") + 0.05)
    f.box("#tx-panel [data-me]", sec=0.4, pad=4)                                                # it is the last line of the panel, at the foot of the screen
    f.tap("#tx-panel [data-me]", fade=0, wait=30); f.roll_until(f.cue("From then on") - 0.1)
    f.scroll_el("#tx-panel", 0, 0.2)
    f.tap("#tx-panel [data-more]", fade=0, wait=30); f.roll_until(f.cue("and it tells you") - 0.1)      # "Less": the picture gets its room back
    f.go(f"/tree/#long-{PETER}", ticks=2600, wait=60)
    f.box("#tx-panel .tx-toyou", until=f.cue("related to") + 0.1)
    f.tap("#tx-panel [data-kin-show]", fade=0, wait=30); f.roll_until(f.cue("from a great-grandfather"))
    f.box("#tx-panel .tx-rel-say", until=f.cue("to a third"))
    f.go(f"/tree/#kin-{ME}-{COUSIN}", ticks=2600, wait=60)
    f.box("#tx-panel .tx-rel-say", until=f.left() + f.t())


def part6(f):       # Family lines
    f.use(f.pg); f.go("/lines/", fade=False)
    f.at("Family lines"); f.box(".phead h1", until=f.cue("a generation to"))
    f.mark(".phead", "one station for every generation", until=f.cue("There are six"))
    names = ("Konečný,", "Tauber,", "Wood,", "Toepel,", "Hansen", "Morris")
    for k, name in enumerate(names):                                # each card as its name is said, however fast the six are read
        after = f.cue(names[k + 1], lead=0.1) if k + 1 < len(names) else f.cue("The Wood line") - 0.1
        f.show("article.lcard", nth=k, at=0.3, sec=0.22 if k else 0.5)
        f.at(name, lead=0.1)
        f.box("article.lcard h3", nth=k, until=max(f.t() + 0.15, min(f.t() + 0.36, after - 0.24)))
    f.until(f.cue("The Wood line") - 0.1)
    f.go("/line/wood/")
    f.at("runs fourteen"); f.box("article .eyebrow", until=f.cue("generations,") + 0.3)
    f.scroll(f.y_of("#g14", pad=300), 1.0)
    f.at("John Howland", lead=0.0); f.box("#g14", until=f.cue("Two of the family"))
    f.scroll(f.y_of("#g8", pad=330), 3.6)                           # back up the line, to the two generations the book asks about
    f.at("original papers")
    r7, r8 = f.rect("#g7"), f.rect("#g8")
    f.overlay([("box", [r7[0] - 4, r7[1] - 4, r7[2] + 4, r7[3] - 6]), ("box", [r8[0] - 4, r8[1] - 4, r8[2] + 4, r8[3] - 6])], until=f.cue("It makes us") - 0.1, what="stations 7 and 8")
    f.go("/stories/cousins/")
    f.show(".cousin .kinlist > div", nth=2, at=0.3, sec=0.4)
    f.at("presidents,", lead=0.05); f.mark(".cousin dd", "Presidents", until=f.cue("poets,"))
    f.mark(".cousin dd", "poets Ralph Waldo Emerson and Henry Wadsworth Longfellow", until=f.cue("Humphrey Bogart"))
    f.mark(".cousin dd", "Humphrey Bogart", until=f.cue("The Czech lines") - 0.1)
    f.go("/lines/")
    f.at("villages in"); f.mark("article.lcard.c-konecny .ls", "Vlachovice and Štítná nad Vláří", until=f.cue("and Bohemia"))
    f.mark("article.lcard.c-tauber .ls", "Mostiště, Radnice parish", until=f.cue("through parish") - 0.4)
    f.go(f"/artifact/{OLDEST_REGISTER}/")
    f.at("parish registers", lead=0.15); f.box(".phead .eyebrow", until=f.cue("from as early"))
    f.mark(".phead .span", "27 January 1740", until=f.left() + f.t() - 0.1)


def part7(f):       # Roots
    f.use(f.pg); f.go("/roots/", fade=False)
    f.at("how Czech"); f.box("#roots-out .rgroup", nth=0, until=f.cue("It adds up"))
    f.box("#roots-out .rbar", until=f.cue("and gives the"))
    f.box("#roots-out .rlist", until=f.cue("Frank,") - 0.15)
    f.go(f"/person/{FRANK}/", y=lambda: f.y_of("section.roots", pad=60))
    f.at("was all Czech"); f.box(r=f.row("section.roots .rgroup", 0, head=True), until=f.cue("half Bohemian"))
    f.box(r=f.row("section.roots .rsub > li", 0), until=f.cue("and half Moravian"))
    f.box(r=f.row("section.roots .rsub > li", 1), until=f.cue("Roots also") - 0.15)
    f.go("/roots/")
    f.show("#roots-out .rlist > li:last-child", at=0.55, sec=0.5)
    f.at("how much"); f.box(r=f.row("#roots-out .rlist > li:last-child", 0), until=f.cue("It's the paper") - 0.3)
    f.scroll(0, 0.4)
    f.at("paper trail", lead=0.1); f.mark(".phead .span", "It is the paper trail, not DNA", until=f.left() + f.t() - 0.1)


def part8(f):       # The map and the timeline
    f.use(f.pgc); f.go("/map/", ticks=2600, fade=False)
    f.roll_until(f.cue("year by year") - 0.2)
    year = lambda: f.page.evaluate("+document.querySelector('#mx-slide').value")            # noqa: E731
    lo, hi, now = f.page.evaluate("+document.querySelector('#mx-slide').min"), f.page.evaluate("+document.querySelector('#mx-slide').max"), year()
    b = f.page.locator("#mx-slide").bounding_box()
    f.ring(b["x"] + 10 + (b["width"] - 20) * (now - lo) / (hi - lo), b["y"] + b["height"] / 2)
    frames = max(2, round((f.cue("Press Play") - 0.45 - f.t()) * camera.FPS))
    for i in range(1, frames + 1):                                                           # the slider, drawn back to the first year
        f.page.evaluate("y => { const s = document.querySelector('#mx-slide'); s.value = y; s.dispatchEvent(new Event('input', { bubbles: true })); }", round(now + (lo - now) * camera.ease(i / frames)))
        f.run(1000 / camera.FPS)
        if i % 6 == 0 or i == frames:
            f.check("as the map's year is drawn back")
        if not f.dry or i == frames:
            f.emit(f.grab(), 1 if not f.dry else frames)
    f.page.evaluate("document.querySelector('#mx-slide').dispatchEvent(new Event('change', { bubbles: true }))")
    f.still(f.last, "slider at the start")
    f.tap("#mx-play", fade=0, wait=30)
    t0 = f.t()
    f.timelapse([(t0, lo), (f.cue("Plymouth"), 1640), (f.cue("Mostiště"), 1745), (f.cue("and Svatý"), 1890), (f.cue("in Moravia"), 1898),
                 (f.cue("the crossings"), 1903), (f.cue("Wisconsin."), 1914), (f.cue("The Timeline") - 0.25, 1965)], rate=7, what="map")
    f.use(f.pg); f.go("/timeline/")
    f.at("more than nine", lead=0.2); f.mark(".phead .span", printed(f, ".phead .span", r"[\d,]+ dated events"), until=f.cue("from 1565"))
    f.mark(".phead .span", "from 1565 to 2025", until=f.cue("to today") + 0.5)
    f.scroll(f.y_text("1560s", tags="h2,h3", pad=120) or 500, f.left() - 0.05)


def part9(f):       # Stories and documents
    f.use(f.pg); f.go("/stories/", fade=False)
    f.at("the soldiers"); f.box('a.linecard[href="/stories/military/"]', until=f.cue("the ships") - 0.05)
    f.box('a.linecard[href="/stories/ships/"]', until=f.cue("the old villages") - 0.35)
    f.show('a.linecard[href="/stories/villages/"]', at=0.42, sec=0.3)
    f.box('a.linecard[href="/stories/villages/"]', until=f.cue("and those famous") - 0.35)
    f.show('a.linecard[href="/stories/cousins/"]', at=0.6, sec=0.3)
    f.at("famous cousins", lead=0.3); f.box('a.linecard[href="/stories/cousins/"]', until=f.cue("Documents") - 0.15)
    f.go("/artifacts/")
    f.at("the family archive", lead=0.3); f.box(".phead h1", until=f.cue("more than six"))
    f.box(".akpis a", nth=0, until=f.cue("Census pages") - 1.0)
    f.tap("#af-more > summary", wait=200)
    f.show('#af-more [data-f="kind"]', nth=0, at=0.3, sec=0.3)
    for word, kind in (("Census pages", "census"), ("parish registers", "parish-register"), ("ship lists", "passenger"), ("newspapers", "newspaper")):
        f.at(word, lead=0.1); f.box(f'#af-more [data-f="kind"][data-v="{kind}"]', sec=0.75, pad=3)
    f.until(f.cue("with what each") - 0.45)
    f.show("#agrid .acard", nth=0, at=0.16, sec=0.4)
    f.at("what each one says", lead=0.1); f.box("#agrid .acard .ac-ph", nth=0, until=f.cue("and who it names"))
    f.box("#agrid .acard .ac-who", nth=0, until=f.left() + f.t() - 0.1)


def about_number(f, label, what):
    """A number on the About page: (where its row is, the words the page prints it in today), so that the film
    marks what is there on the day it is filmed."""
    n, text = f.page.evaluate("""label => { const rows = [...document.querySelectorAll('dl.kinlist > div')];
        const k = rows.findIndex(d => d.querySelector('dt').textContent.trim() === label);
        return [k + 1, k < 0 ? '' : rows[k].querySelector('dd').textContent]; }""", label)
    m = re.search(what, text)
    if not m:
        f.log.append(f"part {f.part}: About prints no “{label}” number like {what}")
    return f"dl.kinlist > div:nth-child({n}) > dd", (m.group(0) if m else label)


def printed(f, sel, pattern):
    """The words in `sel` that match `pattern`, as the page prints them on the day it is filmed: a count or a date
    that the scene marks, and that the next export may have changed. The pattern itself when the page has none,
    so that the dry run says there was nothing to mark."""
    text = f.page.evaluate("s => (document.querySelector(s) || {}).textContent || ''", sel)
    m = re.search(pattern, text)
    return m.group(0) if m else pattern


def part10(f):      # What it took
    f.use(f.pg); f.go("/artifacts/?kind=parish-register", fade=False, y=lambda: f.y_of("#afilter", pad=90))
    f.at("Many of these"); f.box("#agrid .acard .ac-ph", nth=0, until=f.cue("The Czech parish") - 0.2)        # the first is the entry of 1740
    f.go(f"/artifact/{CZECH_REGISTER}/")
    f.at("had to be found", lead=0.3); f.box(".phead h1", until=f.cue("in old handwriting") - 0.1)
    f.box(".phead .eyebrow", until=f.cue("Latin") + 0.25)
    f.show(".ar-read .note", at=0.14, sec=0.45)
    f.mark(".ar-read .note", "syn po zemřelém Pavlovi Konečném domkáři v B?[unclear]", until=f.cue("then deciphered") - 0.45)
    f.show("#supports", at=0.45, sec=0.45)                                                                 # the entry, read: what the record is cited for
    f.at("then deciphered", lead=0.0); f.box("#supports .uselist li", nth=0, until=f.cue("Ship lists") - 0.2)
    f.go("/numbers/")
    f.show("#crossings", at=0.08, sec=0.5)
    f.at("read line by line", lead=0.3); f.box("#crossings h2", until=f.cue("because the indexes") - 0.4)
    f.show_text("li .xt", "indexed “Vaclav Tanber”", at=0.4, sec=0.6)
    f.at("Tauber turns", lead=0.2); f.mark("li .xt", "indexed “Vaclav Tanber”", until=f.cue("and as Pauber") - 0.45)
    f.show_text("li .xt", "Indexed “Antonia Pauber”", at=0.45, sec=0.35)
    f.mark("li .xt", "Indexed “Antonia Pauber”", until=f.cue("So far:") - 0.2)
    f.go("/about/", y=lambda: f.y_phrase("dl.kinlist dd", " sources — ", at=0.3))                           # the numbers, as About prints them today
    count = lambda label, what: about_number(f, label, what)                                               # noqa: E731
    f.at("over four hundred", lead=0.15); f.mark(*count("Citations", r"\d+ sources"), until=f.cue("five hundred images") - 0.1)
    f.mark(*count("Images", r"\d+"), until=f.cue("and a hundred thousand") - 0.1)
    f.mark(*count("Transcriptions", r"[\d,]+ words"), until=f.cue("of transcriptions") + 0.45)
    f.mark(*count("Research notes", r"[\d,]+ words"), until=f.cue("More than a thousand") - 0.15)
    f.at("More than a thousand", lead=0.1); f.mark(*count("Citations", r"\d+ AI-checked"), until=f.left() + f.t() - 0.1)


def part11(f):      # Living relatives
    f.use(f.pg); f.go(f"/person/{ME}/", fade=False)
    f.at("careful with"); f.box(".phead .eyebrow", until=f.cue("If you're living"))
    f.at("your name,", lead=0.3); f.box(".phead h1", until=f.cue("your family links") - 0.1)
    f.box("#family .kinlist > div", nth=0, until=f.cue("and your roots") - 0.35)
    f.show("section.roots", at=0.25, sec=0.3)
    f.box("section.roots .rbar", until=f.cue("No dates") - 0.5)
    f.scroll(0, 0.4)
    f.at("No dates", lead=0.05); f.mark(".living-note", "nothing else is published for living people", until=f.cue("Children under") - 0.45)
    f.show("#family a.p.minor", at=0.4, sec=0.35)
    f.at("Children under", lead=0.05); f.box("#family a.p.minor", nth=0, until=f.cue("aren't named"), pad=4)
    f.mark("#family p", "Children under 18 are shown as “Living child”, without their names", until=f.cue("If you'd rather") - 0.2)
    f.go("/about/", y=lambda: f.y_phrase("article p", "If you are on this site and would rather not be", at=0.4))
    f.at("rather not be listed", lead=0.3); f.mark("article p", "If you are on this site and would rather not be, or would like a correction, write to Chris.", until=f.left() + f.t() - 0.1)


def part12(f):      # On a phone
    f.use(f.pg); f.standard_text(); f.go("/", fade=False)
    f.until(f.cue("The Menu button") - 0.1)
    f.tap("#menu > summary", wait=200)
    f.at("lists every", lead=0.1); f.box("#menu .menu-list", until=f.cue("and the A plus") - 0.5)
    f.tap("#menu > summary", wait=200, fade=4)
    f.at("A plus", lead=0.35); f.tap("header.top .tsize-one", wait=250, fade=8)
    f.until(f.cue("For our Czech") - 0.1)
    f.go("/cs/")
    f.at("a welcome in", lead=0.2); f.box(".phead h1, article h1", until=f.cue("Look for") - 0.75)
    f.tap("#menu > summary", wait=200)
    f.scroll_el("#menu .menu-panel", 99999, 0.45)
    f.at("Česky,", lead=0.2); f.box("#menu a.menu-cs", until=f.left() + f.t() - 0.1)


def part13(f):      # Can you help?
    f.use(f.pg); f.standard_text(); f.extra_hide[:] = ["article.source .phead .span"]         # an editor's or author's name under a source's title
    f.go("/research/", fade=False)
    f.at("This is never"); f.box(".research .kpis", until=f.cue("The site is rebuilt") - 0.1)
    f.mark(".phead .span", printed(f, ".phead .span", r"the counts come from the research database, updated \d+ \w+ \d{4}"), until=f.cue("A good deal") - 0.2)
    f.go(f"/source/{REUNION_BOOK}/")
    f.at("a reunion book", lead=0.3); f.box(".phead h1", until=f.cue("old papers") - 0.35)
    f.go(f"/source/{PARENTS_PAPERS}/")
    f.box(".phead h1", until=f.cue("a chart typed") - 0.35)
    f.go(f"/source/{FAMILY_CHART}/", y=lambda: f.y_of(".cits h2", pad=18))                                          # its title names living relatives: the film opens the page below it
    f.box(".cits h2", until=f.cue("If you have") - 0.3)
    f.go("/research/")
    f.at("it belongs here", lead=0.3); f.box('.research .kpis a[href="#help"]', until=f.cue("The Research page") + 0.6)
    f.show("#help", at=0.1, sec=0.7)
    f.at("Can you help", lead=0.1); f.box("#help h2", until=f.cue("questions a relative") - 0.1)
    f.box("#help .asklist li", nth=0, until=f.cue("with a photo") - 0.15)
    f.mark("#help > p", "A photograph, a letter, a name or a date is enough to start", until=f.cue("or a name on") + 0.3)
    f.scroll(f.page.evaluate("scrollY") + 520, f.cue("If something is") - 0.45 - f.t())
    f.go("/about/", y=lambda: f.y_phrase("article p", "If you are on this site and would rather not be", at=0.4))
    f.at("or someone is", lead=0.4); f.mark("article p", "or would like a correction, write to Chris.", until=f.cue("Thanks for") - 0.2)
    f.extra_hide[:] = []
    f.go("/")
    f.show(".door", nth=0, at=0.3, sec=0.5)
    f.at("find yourself", lead=0.5); f.mark(".door .dk", "Find yourself", until=f.cue("in it.") + 0.8)
    f.scroll(0, 0.7)


PARTS = [part1, part2, part3, part4, part5, part6, part7, part8, part9, part10, part11, part12, part13]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("site"); ap.add_argument("out"); ap.add_argument("--timing", required=True)
    ap.add_argument("--parts", default=""); ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    timing = json.load(open(a.timing, encoding="utf-8"))
    which = [int(x) for x in a.parts.split(",") if x] or list(range(1, len(PARTS) + 1))
    f = camera.Film(a.site, a.out, script.TEXTS, timing, dry=a.dry)
    try:
        for k in which:
            f.begin(k); PARTS[k - 1](f); f.finish()
    finally:
        f.close()
        print("\n".join(f.log))
        if f.errors:
            print("page errors:", f.errors[:5])


if __name__ == "__main__":
    main()
