# The site: what was added in December 2026

How the pages under `site/` are made is in the top-level `README.md` ("Build locally", "What the site shows", "The tree
explorer", "The map and the lifelines"). This file describes the pieces added with site update 23 (16 December 2026):
the header and search, the hubs for lines and records, a page for every research card, the nightly checks on the data,
and the opt-in merge of content pull requests. It lives here, not in the top-level README, so that update 23 and the
applier update before it (22) merge in either order; fold it into the README when both are in.

| File | What it does |
|---|---|
| `site/sitedata.py` | the data behind search, On this day, the numbers page, places by town, the research cards, a life in a few sentences |
| `site/checks.py` | the nightly consistency checks and the three worklists; what a citation counts as; the open ends of the direct line; also a command (`python3 site/checks.py`, `--csv`, `--level`, `--frontier`) |
| `site/flags.py` | Why a source “needs a look” and what would settle it (update 25l): the readings in `content/research/flags.json`, the checker's own account from its note (`Kind:`, `To settle:`, or no remark left; update 25m), the fallback by verdict, the list at `/research/health/#flagged`; described in the top-level README; also a command, and with `--review` the writer of review proposals for the flags with nothing left to settle |
| `site/roots.py` | Roots: where a person's ancestors were born, with lands that are said together grouped (updates 25i to 25k); described in the top-level README; also a command (`python3 site/roots.py I0141`) |
| `site/gitlog.py` | what changed when, read from git: how many people each period added, and when each research card was last edited (update 24) |
| `site/test_site.py` | tests for both, and for the privacy rules of the pages they feed (`python3 site/test_site.py`) |
| `site/static/search.js`, `pages.js`, `pages.css` | search in the browser; the research filters, sort and staleness labels, and On this day; the styles for all of it |
| `site/templates/` | new: `lines`, `records`, `numbers`, `search`, `cs`, `health`, `research_card`, `_brief`; rewritten: `base`, `home`, `research`, `places` |

## Finding things: the header, search, the hubs

Every page has the same header: Family tree, People, Stories, Map, Timeline, Documents, Family lines, Sources, Research, About, a search box, the text size and light or dark. On a screen under 900px the ten names are a list behind the Menu button and the search box opens from the magnifier; the footer repeats everything in four columns. The rules for type and for things to press are in the main README under “Reading and tapping”.

- **Search** (`site/static/search.js`, `/data/search.json`, about 75 KB, written by `search_index()` in `site/sitedata.py`). One index holds everyone's name as the site shows it, with married and alternate names; every town; every source title; and the stories, lines and research questions. It is fetched the first time a search box is used and searched in the browser: nothing typed is sent anywhere, and there is still no third-party request. Accents are folded (“Stitna” finds Štítná), every word typed must match, and `/search/?q=…` lists everything. The living are in the index by name only, as everywhere; children under 18 are not in it at all. `site/test_site.py` checks both.
- **`/lines/`** is the hub for the lineage routes, **`/records/`** for sources, places and how to read a fact. Places and Sources light up “Sources” in the row of names and in the Menu.
- **`/places/`** shows each town once, by country. The database keeps a place record for every way a record spells a town (“Two Rivers, Wisconsin”, “Two Rivers, Manitowoc County, Wisconsin, USA”); `place_groups()` gathers them with the same rule the map uses (`checks.town_of`), and a town's entry opens to its records. `/places/#t-two-rivers-united-states` links to a town.
- **A life in a few sentences** opens each person page (`templates/_brief.html`, `brief()` in `sitedata.py`): born, arrived, married, died, built from the facts the page already shows. Nothing is written for the living.
- **A living relative's page is marked `noindex`** and left out of `sitemap.xml`: it is a name and family links, for the family, not for search engines. `base.html` decides that from the page's own data, so no template has to remember it. People shown in full, the lines, stories and research cards are in the sitemap.
- **`/numbers/`** counts the family each night: every dated crossing (one row per person; a census year that disagrees with the passenger list is said beside it, not listed as another crossing), the longest lives, the largest families, the names we keep using, and where and when we were born. Only people shown in full are counted in anything with a date or a place.
- **“On this day in the family”** on the home page reads `/data/days.json` (exact birth, marriage and death dates of people shown in full) against the visitor's own date, so it is right at midnight wherever they are.
- **`/cs/`** is a short guide in Czech for the relatives in the Czech Republic. Its two paragraphs of family facts are written out in the template (`templates/cs.html`), not generated: change them there if the research changes them.
- `site/static/pages.css` holds the styles for all of this and loads after `site.css`; it restyles nothing about a fact, an evidence ladder or a citation.

## The research board, card by card

`/research/` is an index: each card is its id, line, status, title and one or two sentences, with filters for line and status (and “asking for help”). The index line is the card's `short` field if it has one, otherwise the first sentence or two of its `summary` (`short_text()`). `/research/#R35` still lands on the card, so older links and the tree's brick-wall markers work.

Each card has its own page, `/research/R35/`: the whole summary, the ask, the people, the researcher's detail broken into paragraphs (the words are untouched), and two parts nobody keeps by hand:

- **Newest notes in the research database**: the latest dated research notes about the card's people, straight from the bundle: the notes on the people themselves and, since update 24, the notes on the citations of those people, of their events and of the families they head, each linked to where it is shown. A card that has not been edited for three weeks still shows what was found last night.
- **Flagged by the checker**: the facts on those people that carry a needs-a-look stamp.

### When a question was last worked on (update 24)

“Worked on” means research was done, and nothing else. `research_notes()` in `site/sitedata.py` collects the research notes that begin with a date (`2026-12-13 (karel): …`) and a name on the `researchers` list in `site/config.json`; a dated research note with no name counts; the checker's `Validator (…)` notes and the applier's rating lines (`… rated record, 3 (high). …`) never do, and notes on an event or a family itself (the applier's record of a merge or a correction) are not read. A card's **last worked on** is the newest such note about its people, or the card's own `last_worked` field if that is later. The export time, a rebuild and the database's own “changed” stamps play no part, so the date cannot move unless research was recorded.

**Card updated** is when the card's own entry in `board.json` last changed. `gitlog.card_dates()` walks the file's history and dates each card by the last commit that altered that card, so an edit to one card, or a reformat of the file, does not touch the others. A card's `updated` field can only make it later.

`staleness()` turns the first date into the label on the index: `Worked 3d ago` (a week or less), `Quiet 19d` (up to thirty days), `Stale: 51d` (longer), `Not yet worked` (no date), `Settled 14 Aug` (finished). The build writes the label for the day it ran; `pages.js` works it out again from the date in the page, so a visitor on Friday does not read Tuesday's count. The index can be sorted stalest first, and the filters and the sort are kept in the address (`/research/?line=wood&sort=stale`), so a filtered board can be linked to. Without JavaScript the board stays in its own order with the labels as built.

## The counter on the home page (update 24)

Under the masthead: how many people are on the site, how many were added in the last day, week and month, and how many people's records changed in the same periods. Two different measures, kept apart on purpose:

- **Added** comes from the history of `data/bundle.json`: the people in tonight's export who were not in the export that was current when the period began (`gitlog.added_since()`). It counts new people and nothing else.
- **Changed** comes from the database's own “last changed” stamp on each record, as the activity table on `/research/health/` always has: an edit counts as much as a new record, which is why that table is now headed “edited or added”.

The same “People added” row leads the activity table, where the last column reads “since 26 Oct” until the database is a year old (its stamps begin on the day it was imported).

`gitlog.py` needs the full history. Where there is none (a folder that is not a checkout, the shallow checkout of the pull-request check, a bundle outside the repository) every function answers “not known”: the “People added” row and the stories' date are left out, and the cards show no “updated” date. The site build (`pages.yml`) fetches the whole history, so the live site has them.

## Checks on the data

`site/checks.py` reads the bundle for things that cannot be right or that someone should look at: dates in the wrong order, a parent too young or no longer alive, a marriage that does not fit, people shown as living who certainly are not, two dates on record for one birth, a date stored as text, a nickname, rank or married name inside a name, people linked to no one, people shown in full with no dates, a direct ancestor's birth or death with no source, places the map cannot find, and one town recorded many ways. Each check has a level: *cannot be right*, *needs a decision*, *housekeeping*.

- The build runs them on every night's export and shows the result at **`/research/health/`**, with the checker's flagged facts, the share of each line's facts that have a source, and the activity table (these last three used to be on `/research/`).
- `python3 site/checks.py` prints the same list; `--csv worklist.csv` writes it as a worklist with what a proposal file would have to do for each finding. It changes nothing.
- A living person or a child under 18 is never the subject of a finding. The one list that names people shown as living is of people who certainly are not (the husband, wife or parent of someone born so long ago that they would be over 110).
- `tools/check_tree.py` (unlinked people, split families, doubled events, with the repairing proposal) is still there; the checks page is the standing list, that tool the repair kit.

### The worklists (update 25f)

Three of the checks are not errors. They list where the evidence is thin, and came from Karel's note of 24 December 2026 (research mechanics adapted from the Tracery genealogy toolkit). Their keys are the note's names, and `--csv` carries the key in its last column.

| key | level | what it lists |
|---|---|---|
| `tree-parent` | needs a decision | a child's link to a father or mother for which everything cited (on the family, on the child, on the child's birth or baptism) is an online tree or a Find a Grave memorial. One row for each child in each family. A link with nothing cited is uncited, not tree-only, and is not listed |
| `confirmed-no-original` | worklist | a person shown in full who is a direct ancestor of the starting person, or has a citation rated high or very high (confidence 3 or 4), and has no original record cited for themselves, for an event of theirs, for a family they head or for its events. The direct line comes first, the nearest generation first. It overlaps “a direct ancestor's birth or death with no source”, which asks only about those two events |
| `derivative-alongside-original` | worklist | an event, or a person's own list of sources, that cites an original record and also an index entry, a Find a Grave memorial or an online tree. A compiled work beside a record is left alone. Nothing is removed by it: a gravestone can give dates the record lacks, and the applier has no action that takes a citation off a fact |

- **A fourth level, `work` (“worklist”),** sits between *needs a decision* and *housekeeping*. It is counted in neither headline number (the checks page's “need a decision”, the research page's “cannot be right or need a decision”), so those numbers still mean what they did.
- **What a citation counts as** is one rule, `kind_of()` in `site/checks.py`: *original* when it is rated `record`, or its source is marked original (`source_type`); *Find a Grave* by the source's title, whatever the tier, unless the title says the item was only transcribed there (an obituary keeps its own tier); otherwise its tier. A citation with no tier counts as the estimate its page shows marked “est.” (`estimate_tier()`, which moved here from `build.py`, so the evidence ladders and the worklists cannot disagree): an imported census or newspaper with no image attached is an index entry until someone rates it.
- Each row links the sources it weighed, each with what it was counted as, so a wrong tier is one click from the list.
- The same privacy rule as every check: the subject is always a person shown in full, and a parent shown by name only is not named in a `tree-parent` row.

## The edge of the tree (update 25f)

**`/research/frontier/`**, “Parents still to find”: every direct ancestor of the starting person (`root_person` in `site/config.json`) whose father or mother is not on record, the nearest generation first and, within a generation, the father's side first.

- `open_slots()` in `site/checks.py` reads the gaps from the bundle each night (`python3 site/checks.py --frontier` prints them); nothing is kept by hand for the list itself. A parent is missing when the family the person was born into has nobody in that place, or the person has no such family. Only people shown in full are listed: nothing is said about a living ancestor.
- What a researcher has judged about a gap is in `content/research/frontier.json` (`frontier()` in `site/sitedata.py`; the rules are in `content/research/README.md`): one of seven states for the father or the mother (`unassessed`, `open`, `stalled`, `brick_wall`, `disputed`, `probable`, `confirmed`), a research card, a one-line note. A gap nobody has listed is “Not yet looked at”. The cards that are open on the person are linked without being listed.
- A gap marked `brick_wall` is shown as stalled until five different searches are logged as negative findings on its card (`WALL_AVENUES`), and the page says how many there are.
- The nearest generations are open on the page and the rest fold away (about thirty people open, never fewer than two generations); each generation is a `<details>`, so nothing needs a script.
- An entry that is not shaped as the README says is dropped and the build says so; the pull-request check fails on that line (`warning: frontier … dropped`), the nightly build goes on. An entry that no longer applies is only reported.
- The research page has a tile for it and the checks page a link; it is in the sitemap. With no `root_person` there is no page.

## A card's searches, and the record that would settle it (update 25f)

Two optional fields on a research card (`content/research/README.md`):

- **`negatives`**: searches that were run and found nothing, each with its date, what was searched, the years, the query and whether a control search for a known name succeeded (`control_ok`: true, false or null). `card_negatives()` in `site/sitedata.py` checks them; the card's page lists them under “Searched, and not found”. The newest one's date counts as work on the question, like `last_worked`. `avenues()` counts the different sources searched, leaving out any whose control failed.
- **`deciding_record`**: one line naming the record that would settle the question. Shown under the summary of an open card, and beside the gap on `/research/frontier/` when `frontier.json` names the card.
- Both are read by the living-name check (`card_text()`), and by the export's scan for children's names, like every other word of a card.

## Content pull requests can merge themselves (off until switched on)

A board or story pull request changes `content/` only, and `check.yml` builds it as it would be after merging: the stories name no living person, no card is hidden, no child is named, nothing outside `content/` is touched. What the check cannot judge is whether the research in it is right; that is the reason for a person to read it first, and the reason this is a switch and not the rule. Without it, the board on the live site is as old as the last click: the 26 November 2026 pull request was still open, and still growing, on 16 December. `.github/workflows/automerge.yml` merges such a pull request as soon as its check passes, then starts the site build. **It does nothing until the repository variable `AUTO_MERGE_CONTENT` is set to `true`** (GitHub → Settings → Secrets and variables → Actions → Variables). It merges only a pull request from a `karel/` or `cursor/` branch of this repository, to `main`, not a draft, unchanged since its check ran, and touching nothing outside `content/`; anything else waits for Chris as before. (`check.yml` now holds `karel/` branches to `content/` only, as it always has `cursor/` branches, and runs `site/test_site.py` on every pull request.) The workflow has not yet run on GitHub: the first merge after switching it on is worth watching in the Actions tab.
