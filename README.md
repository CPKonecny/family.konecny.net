# family.konecny.net

The public family-history site, generated from a public-safe export of the Gramps research database and published on GitHub Pages. The public internet never touches the server or the Gramps API: the server exports, pushes; GitHub builds, serves.

```
export/      gramps_export.py (runs on the server), overrides.json, publish.sh, README (runbook)
data/        bundle.json + report.md — written by the export, committed by the server, never by hand
media/       public media files + thumbnails — same
site/        build.py, config.json, templates/, static/ (site.css, site.js, tree.css, tree.js, fonts/) — the generator
content/     about.md, research/ (board.json, frontier.json), stories/ — hand-written (the export never writes here; see the READMEs there)
tools/       checks and repairs run by hand or in the build (check_stories.py runs in both workflows; apply_update.py pulls a code update from a git bundle)
.github/     pages.yml: on every push to main, check the stories, build _site/ and deploy; check.yml: build every pull request
CNAME        family.konecny.net
```

## Who changes what

- **Claude** owns everything that is code: `site/`, `export/`, `tools/`, `.github/`, `site/config.json`. Changes arrive as commits: a git bundle Chris pulls on the server (`python3 tools/apply_update.py <name>`), or a PR Chris merges.
- **Karel** owns research content: `content/stories/`, `content/research/` (`board.json`, and `frontier.json` for the open ends of the tree), the readings in `content/artifacts/` and the cards in `content/timeline/`, by pull request to `main`, content files only. A PR that touches anything outside `content/` is sent back; if content needs a template change, the PR description says so and Claude makes it first.
- **The server** owns `data/` and `media/`: written by the nightly export, never by hand.
- **Chris** merges PRs and approves anything that changes what the site shows about a person.
- **The research database (Gramps) is changed only through proposal files.** A researcher files a proposal; `tools/apply_proposals.py` (the applier, installed on the server with `tools/install_applier.py`) checks and applies it. The file format is in `tools/PROPOSALS.md`. Changes to records already in the tree, and anything about living, recent or private people, wait in `held/` until Chris approves them from the applier's own description of what they do. Nobody edits Gramps by hand except Chris.

`.github/CODEOWNERS` records the same split, and `.github/workflows/check.yml` enforces it: every pull request is built as it would be after merging and shows a tick or a cross; a pull request from a `cursor/` branch fails if it touches anything outside `content/`, and any pull request fails if a research card would be hidden for naming a living person.

Two working rules:

- **One content pull request at a time, against `main`.** No stacking. If the previous one is still open, push to its branch instead of opening another on top of it.
- **Code changes start from the current `main`.** Clone or fetch first, whoever you are — this thread, another Claude session, anyone — and deliver commits (a bundle or a pull request), never loose files copied over the server's clone. On 6 November 2026 an update unzipped over newer files took the Family stories pages down until they were restored the next day. `tools/apply_update.py` merges a bundle with git, so other people's changes are kept or the clash is reported, and nothing is overwritten silently.

## Build locally

```
pip install -r site/requirements.txt
python3 site/build.py            # -> _site/ ; open _site/index.html through any static server
python3 -m http.server -d _site 8000
```

Without `data/bundle.json` the build produces a placeholder site, so Pages and DNS can be set up before the first export lands.

## Configure

`site/config.json` names the site, the private site URL and the lineage routes. A route is a `from` and a `to` person; references can be a Gramps ID (`I0123`), `ancestry:<Ancestry person id>` (works for deceased people, who carry the Ancestry ID attribute) or `name:First Last` (for living people, who carry nothing else). `surnames` colour the people of that line throughout the site. `world_events` feeds the v1 timeline.

## What the site shows

Everything on the person, family, place and source pages comes from `data/bundle.json` (schema in `Konecny_Site_Bundle_Schema`). Living people are name and relationships only; private objects never reach the bundle; record images from Ancestry/FamilySearch are linked to the family login, not copied; every fact shows its citations ranked by tier and its review state as tagged in Gramps. Two sections are hand-written and never touched by the export: the family stories in `content/stories/` and the research board in `content/research/board.json` (the `/research/` page; the flagged-facts list and activity counts on that page are generated). The build drops any story or board text that names a living person in full.

The three typefaces (Bricolage Grotesque, Source Serif 4, IBM Plex Mono — all SIL Open Font License) are served from `site/static/fonts/`; the site makes no third-party requests.

## Reading and tapping

The site is read by people of every age, many of them on a phone, so these hold on every page (site update 25e, 24 Dec 2026; `site/test_site.py` checks the first four on an invented tree):

- **Type.** Every size is in rem. The page's own size is 17px (`html { font-size: 106.25% }` in `site.css`), and “Larger text” makes it 19px or 21px: one attribute on `<html>` (`data-text="l"` or `"xl"`), kept in this browser only (`localStorage`, key `fk-text`, like the light or dark theme) and applied in the head before the page is drawn. Nothing is set under 0.78rem (13px): labels in capitals are for a word or two, never a sentence. The names drawn in the tree and on the map follow the same size (`K` in `tree.js` and `map.js`); the controls of those two pages stop growing at about 17px so that the picture keeps its room.
- **The way around.** One list in `site/templates/base.html` (`navitems`: key, address, name, what is there) writes both the row of ten names (screens 900px wide and more) and the list behind **Menu** (narrower ones), so the two cannot differ. The Menu is a `<details>`: it opens with no script; `site.js` adds Escape, a tap outside, and closing the search box. The text size and the light or dark choice are in the header on a wide screen and at the foot of the Menu on a narrow one, and are shown only where scripts run (`data-needs-js`, with the `js` class the head puts on `<html>`).
- **Things to press** are 44px on a touch screen (`pointer: coarse`) and on any screen under 900px, and at least 34px for a mouse; a link that is a row of a list sits in a row of 40px or more. A link inside a sentence is left to its line.
- **What comes first.** A person's page: the name, the life in a few sentences, the family; the evidence follows. The home page: the search box, “Start here”, then the counter. No page scrolls sideways at 320px, at any text size.
- **Long lists** open on their first screenful with “Show more” and “Show all” under it (`archive.js`: the archive 48 cards, 12 on a phone; the timeline 120 rows, 40 on a phone, in whole decades). The rest is on the page all along (class `paged`, on screen only), so a filter, a link to a decade, the way through a selection and a printed copy all see the whole list, and with no script nothing is held back. Pages longer than about two and a half screens get a “Top” button.
- **The tree and the map on a phone.** The picture, the year, and two buttons (Fly back or Play, and **Options** for the rest: the lines, Evidence, How related?, the regions, Reset); held sideways, the picture takes the left of the screen and the person the right. A tablet held sideways (a finger, under 1200px) has the same two buttons beside the usual side panel. With a mouse everything is on view, in one row under the tree from 1280px. No row of controls slides sideways anywhere, and the picture is placed against the controls as they measure on that screen (`longParams()` in `tree.js`, `fitBox()` in `map.js`).

Measured on the 24 Dec 2026 export, 25 kinds of page at 18 screen sizes and text sizes (320px to 1280px, light and dark): no sideways scroll, no text under 13px (it was up to 45% of a page), no text under 4.5:1 contrast, 98% of controls at 44px on a phone (it was 25%).

## The tree explorer

`/tree/` shows everyone in one picture, three ways. **Long view**: depth is time; the person you stand with is at the front, each generation behind shares the width of the view (father's side left, mother's side right), and the view narrows to the branch you walk into. **Tree**: the same people from above, ancestors up and descendants down, on a true time scale. **Fan**: ancestors in rings, each wedge sized by how much of that branch is known; it opens on the inner rings, where the names can be read, and Fit shows all of it. Any person can be the centre (“Stand here”; in the Tree and Fan views a double-tap too), the lines from `config.json` can be followed like a flight, and the Evidence switch recolours everything by the review state of each person's facts.

The long view always grows upward, and it can be turned round on anyone. Looking back, a person's ancestors rise above them, the oldest furthest up. Double-tap anyone in the picture (or, for the person you are passing, press the button under the picture or `T`) and the tree turns round on them: they go to the centre and everyone who came after them rises above instead, the youngest furthest up. A second double-tap, on them or on anyone now in view, turns it back to that person's ancestors, so you can walk back a few generations, turn, go along another branch and turn again. The button names what the turn would show (“40 descendants”, “19 ancestors”). Anyone else in the picture can always be turned on, because the person at the centre is one of their family that way; only the centre itself can have no one on record the other way, and then the button is greyed out. The way you came stays marked until you stand with someone else, and the browser's Back button returns to the person you were standing with before the turn. A route never stops on a child under 18.

**How are we related?** The button under the picture names what the person you are with is to you (or, until you have said who you are, to the person the site starts from): “William Konecny is Greta’s 2× great-uncle. They both descend from Petr Pavel Konečný and Anna Tauber Konecny.” The long view turns round on the ancestor the two share, with the way up to each of them lit (the Tree view puts that ancestor at the centre, the two lines running down), and the card lists the way from one to the other; “Compare with someone else” turns the search box into the second person. Blood relationships come first (the nearest shared ancestors, half relations where only one is shared); failing that one marriage or partnership, at either end or in the middle (“the niece of Lillian G. Wacek, the wife of Christopher’s 2× great-uncle”); two partners of one person are named through that person (“the wife of Marjorie’s husband, Frank Konecny”). A person's ancestry is the family they were born into, as everywhere in the tree; where a second, adoptive family is on record it is followed only when nothing else joins the two people, and the relationship is then said to be by adoption (“daughter by adoption”, “grandfather by adoption”). Husband and wife are said only where a marriage of two people both shown in full is on record; otherwise the word is partner. A child under 18 is never one of the two and can never be on the way. The link is `/tree/#kin-I0141-I0233` (what the second is to the first; `-tree` on the end for the tree view); `/tree/#kin-I0233`, which every person page carries, means “to me”.

**One step at a time.** Beside the name are **Father**, **Mother** and **Children** (`steps()` in `tree.js`): a press walks to that person where they are in the picture and otherwise stands with them, so the whole tree can be walked with no dragging. A parent is the one the person was born to where two families are on record; several children open the list of them; a child under 18 is never named or stepped to.

**This is me.** Under “More about them” on anyone's panel (on a wide screen the whole panel is on view). The choice is kept in this browser only (`localStorage`, key `tx-me`, like the light or dark theme) and sent nowhere. The tree then opens on you, “Start from me” returns to you, and relationships are named from you (“Your great-grandfather”, “To you: second cousin once removed”).

**Brick walls.** Where a line stops with no parents on record there is a short bar across its end, red and with a question mark where a research card is open on that person. A tap on it opens the panel at the question, with the link to the card.

- `site/static/tree.js` draws it all on one canvas, with no library and no third-party request. `site/static/tree.css` holds the page chrome; every class starts with `tx-`. `site/templates/tree.html` is the page. The page asks for both by content (`/static/tree.js?v=…`, from `asset()` in `site/build.py`), so after an update a reload brings the page and its script together instead of pairing the new page with a script the browser kept.
- The data is `/data/tree.json` (about 100 KB), written by `tree_data()` in `site/build.py` from the same bundle as the rest of the site: names and family links for everyone; years, towns, first crossing, review counts and open research cards only for people shown in full. A family carries its two partners, its children, and a married flag only where both partners are shown in full. A living person is a name and family links, a child under 18 the “Living child” placeholder. The export test checks that. Names in the panel, the lists and the search are the ones the rest of the site shows (“First (Birth) Married”); the picture labels people by first name and birth surname, as a pedigree does.
- Living and undated people have no public year. They are placed by generation from their nearest dated relatives, drawn hollow, and no year line is drawn from the first of them onward. **The year readout above the picture never shows a year beside one of them**: it shows a year only while the person you are with is shown in full, says “Now” beside a living person (a dash beside the few placed before 1900 who simply have no dates on record), and on the way from someone shown in full to someone who is not it holds at the first one's own year instead of counting on toward the other's place. The label at the young end of the year slider is a year only when the person there is shown in full. `yearShown()` in `tree.js` is the one place this is decided.
- Links in: `/tree/#long-I0145` (also `tree-` and `fan-`) opens a view on a person; `/tree/#long-I0141-wood` also follows that line; `/tree/#ahead-I0145` is the long view turned round on that person, showing the people who came after. Person pages, line pages and the home page link this way.
- In the explorer the Morris line has its own colour (`--t-morris` in `tree.css`), because a tree rooted on one of the children shows both sides at once. Elsewhere on the site it still borrows the Wood colour from `config.json`.

## The map and the lifelines

`/map/` is one page with two views of the same years and one year control (slider, Play, arrow keys; the year is in the address, `/map/#map-1913`, `/map/#lives-1913`).

- **Map**: where everyone was in that year. A person is at the place of their latest dated record, and before their first located record at that first place; a long move leaves an arc for a few years. Marks are sized by how many people are there and coloured by line; a tap lists who was there, with links. “Go to” has the regions; drag and pinch or `+`/`−` for anywhere else. The database's several records of one town (a ward, a house, a street) are gathered under one mark and named by `map_town()` in `site/build.py`.
- **Lifelines**: every life with a date on record as a bar from birth to death, grouped by line, the oldest line first, world events ruled across. A bar that fades at one end has no date there. A tap on a life gives the person; a tap on the scale moves the year.
- The data is `/data/lives.json` (about 45 KB), written by `lives_data()` in `site/build.py` from the facts the person pages show: years of birth and death, and dated events at a place that has coordinates. **Only people shown in full are in it.** The living and children under 18 are not on the map or among the lifelines at all, because the site shows no dates or places for them. The export test checks that.
- The outlines are `site/static/atlas.json` (68 KB): Natural Earth 1:50m countries and lakes and the US Census Bureau's state borders, all public domain, clipped and simplified once by `tools/make_atlas.py` (the commands are at its head). The site still makes no third-party requests: there is no map service. Borders and coastlines are today's, and the page says so.
- `site/static/map.js` draws both views on one canvas; the page shares its frame and styles with the tree explorer (`tree.css`). The projection is an equal-area cone over the North Atlantic, turned so that north is up wherever you look.

## The archive

`/artifacts/` is every record the research holds, one card each; `/artifact/<id>/` is one record: what was read from it, who it names, every citation drawn from it with its tier, confidence and review state, and what it is cited for.

- **One artifact is one record** (`site/artifacts.py`, `collect()`): every media object with the same file (one census page imported for three people), with all the citations that carry it; a citation's transcription where there is no image, together with any other citation that carries the same words; and a document a researcher commits with a reading of its own (`A-…`). A page reference alone joins nothing: the Ancestry import gives every record of a collection the same one. The artifact's id is the lowest media id, or the lowest citation id; the other ids redirect.
- **What is said about a record is read from the database**, never typed again: the kind (census, parish register, newspaper …) from the source's title, the year from the citation's date, else from a year its page or description gives (one that a fact it is cited for also carries, if there is one; never a span, nor the day it was looked up), the place from the facts it is cited for, else the country its citation names, the line from the people it names.
- **People.** Only people shown in full are listed with a record. The bundle holds no citation, event or image of a living person in the first place; the filter is a second lock, and the export test's tree checks it.
- **Images.** An image is shown only if the export published it (`access: "public"`, set by Chris in `export/overrides.json`, `public_media`) or a researcher committed it under `content/artifacts/files/` with its rights said. Everything else is a card that says the image is on the family side, with the link to it there. Scans from Ancestry, FamilySearch and newspaper archives stay behind the login.
- **Readings** (`content/artifacts/<id>.json`, the rules in `content/artifacts/README.md`): a researcher's line-by-line account of one record. The page draws the outlines on the image as percentages (plain links, so each leads to its line with no script), the lines with their certainty, the translations (English, Česky, or the original alone: three radio buttons and CSS, so it works with no script), the facts and the old words. `?lang=cs` opens a record in Czech, labels included (`data-cs` on each label; `site/static/archive.js`).
- **The check.** `check_sidecar()` sorts what is wrong with a reading into three: it names someone who is not shown in full, by id or in its words (the whole reading is left out); it is not shaped as the README says (left out); it points at something the bundle no longer has (the pointer is dropped, the words kept). `tools/check_artifacts.py` runs it on every pull request and fails on any of the three; the build runs it every night and never stops for it, so a change in the research database cannot take the site down or put a name up. The nightly export's scan of `content/` for children's names covers this folder as it covers the stories: a reading that names a child is marked by its file and left out.
- **A reading whose image changed** (its `media_checksum` no longer the bundle's) keeps its words, says so, and draws no outlines until it is renewed.
- The gallery is plain HTML: every card is on the page in date order. `archive.js` shows the first 48 (12 on a phone) with “Show more” under them, and adds the filters (line, kind, century, country, language, what there is to see, a person: `/artifacts/?person=I0145`), the order, the index view and a text filter; the choice is kept in the address. A visitor who opens a record from a filtered gallery gets “earlier” and “later” within that selection (kept in `sessionStorage`, sent nowhere).
- Data: `/data/artifacts.json` (about 60 KB: id, title, year, kind, line, country, languages, what there is to see, the ids of the people named). The search index carries the records too (`docs`).
- Styles: `site/static/archive.css`, loaded by the archive and the timeline only.

## The timeline

`/timeline/` is every dated event of a person shown in full, once (a marriage is one row with both partners), oldest first, by decade, with its review stamp and the tier of its best source; the family stories that carry a year (the military entries by their `lead`, the ships by their arrival); the cards in `content/timeline/cards.json` (rules in `content/timeline/README.md`); and the world events from `site/config.json`, ruled across.

- `site/timeline.py`, `collect()`. The same people as the map and the lifelines: the living and children under 18 have no dates on this site, so nothing of theirs is here. A family's event is left out unless both partners are shown in full. A person is listed with an event only as its principal (not as a witness or godparent).
- The page is plain HTML in date order. `archive.js` shows the first decades (about 120 rows, 40 on a phone) with “Show more” under them; a century button or a link to a decade further down brings everything up to it. It adds: all events or the stories only, a line, a kind of event, only facts someone or something has checked, newest first. The choice is kept in the address (`/timeline/?line=wood&kind=x`).
- Each decade links to its year on the map (`/map/#map-1913`); each event to its people, its place and its best citation.

## Roots

“A quarter Czech, an eighth German”: where a person's ancestors were born, worked out from the tree (`site/roots.py`, site updates 25i and 25j). It is the paper trail, not DNA and not citizenship, and it always shows the part the tree cannot answer yet.

- **The sum.** A person's roots are half the father's and half the mother's, by birth, as far back as the tree goes. Where a line stops because a parent is not on record, that half counts for the land where the last person was born, if that is outside North America. A line that stops with somebody born in the United States or Canada, or with nobody's birthplace to go on, is “not traced yet”.
- **Two softenings**, because the oldest generations often have no birthplace of their own. Somebody with no birth on record who lived in one land abroad (a residence, a census, a marriage; not a death, a burial, military service or a port of departure) counts as from there. Somebody with nothing on record whose child was born abroad counts with that child.
- **Birth only.** An adoptive parent, a step-parent or a foster parent is not followed. With no birth parent on record nothing is said.
- **Lands.** `roots.land_of()` reads a place name: the countries of `sitedata.country_of()`, with Bohemia and Moravia told apart. A birthplace whose name says no country is listed in the build's warnings and counts as not traced until the place is put right.
- **What is shown.** Each land with its share and the people it comes through: on each line, the nearest ancestor born there. The untraced part lists the people its lines stop at, which is the list of what to look for.
- **Where.** On a person's own page, after the family, when at least one line reaches a land: somebody who has died and, since 26 Dec 2026 (Chris's decision, update 25j), a living adult alike. A living adult's block is read from ancestors shown in full and says so; the note at the top of the page names Roots as the one thing shown beyond the name and the family links. A living adult with roots but nothing traced gets a link to `/roots/` instead, which says where the lines stop. `/roots/` looks anyone up in `/data/roots.json`: `/roots/#I0123` is a person, `/roots/#F0045` what a couple's children inherit; with no address it shows whoever the visitor told the tree they are (“This is me”), or the site's starting person.
- **The living and children.** A living person is passed through: their own birthplace is not in the export and is never read, on their own page as anywhere else, so a living person's block holds lands, shares and the names of relatives who are on the site already, and no date or town. A child under 18 has no page, is never the subject and is in nothing the page is given. A couple's entry says what their children inherit without naming a child. Living pages stay out of search engines (`noindex`), as before.
- **The data file** (about 115 KB) holds lands, shares and names only: no date and no town.
- `python3 site/roots.py I0141` prints one person's roots and the birthplaces that name no country.

## Finding things from the keyboard

The search box in the header is also the way around the site: **⌘K** (Ctrl K) opens it from any page, the tree and the map included; `/` as before. A first character narrows it: `@` people, `#` places, `!` records in the archive, `?` stories, lines and research, `>` places to go (and the theme, the text size, and print). Arrows move, Enter opens, ⌘ or Ctrl with Enter opens a new tab. The index (`/data/search.json`, about 145 KB) now carries the archive's records, each with its year, the first people it names and its town. The ten sections have a row of their own under the brand on a screen 900px wide or more, and are the list behind Menu on a narrower one (see Reading and tapping).

## Roadmap

- **v0** (this): lineage routes, person and family pages with evidence ladders, citation and source pages with transcriptions, places, family stories, the research board, about.
- **Tree explorer** (25 Nov 2026): long view, tree and fan on one engine; stand with anyone; follow a line; evidence colouring. The long view always grows upward, and a double-tap turns it round on anyone: their ancestors, or everyone who came after them.
- **On the same engine** (26 Nov 2026): how are we related, with the relationship in words and lit in the picture; this is me; brick walls that open their research card.
- **Map and lifelines** (26 Nov 2026): where the family was year by year, and every dated life on one time scale, sharing one year control.
- **The archive, the timeline, ⌘K** (23 Dec 2026, site update 25): every record as an artifact with its page; readings with outlines, translations and facts in `content/artifacts/`; every dated event on one scroll; the search box as the way around.
- **Easier to read and to tap** (24 Dec 2026, site update 25e): Menu on narrow screens and plainer names (Documents, Sources, Family lines); 17px type with nothing under 13px, and Larger text; 44px controls; the story first on a person's page and “Start here” first on the home page; Father, Mother and Children buttons on the tree, with the lesser controls behind Options; Show more on the archive and the timeline.
- **Research mechanics** (24 Dec 2026, site update 25f): three worklists on the checks page (a parent link resting only on a tree or Find a Grave; a direct ancestor with no original record; an index or a memorial cited beside the record); negative findings and the deciding record on a research card; `/research/frontier/`, the parents still to find, nearest generation first. See `site/README.md`.
- **Roots** (26 Dec 2026, site updates 25i and 25j): where each person's ancestors were born, by the paper trail, with what is not traced always shown; on a person's own page, for the dead and for living adults (25j), and at `/roots/` for anyone and for a couple's children.
- **Next:** a page “How to use this site” with a narrated tour; then the explorer: a person drawer with tabs, every path between two people, fan depth and a fan rooted on a family, the map for all years with towns clustered, journeys. The printable family book that stood here was taken off the list on 26 Dec 2026.
- **Later**: the tree's year and the map's year linked both ways; story chapters that fly a line with its story alongside.
- **v2**: name and place evolution, period map overlays.
