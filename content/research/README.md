# The research board (`board.json`), the edge of the tree (`frontier.json`) and the flags (`flags.json`)

What `/research/` shows. One entry per question or piece of work. Karel updates it by pull request as part of the daily routine; Chris edits it directly when he likes. Claude owns the page code.

Fields:

| field | required | meaning |
|---|---|---|
| `id` | yes | `R01`, `R02` … — stable; never reuse a number |
| `status` | yes | `now` (being worked on), `next` (queued), `open` (known, not started), `stuck` (tried, blocked), `done` |
| `line` | yes | `konecny`, `tauber`, `wood`, `toepel`, `hansen`, `morris`, or `all` |
| `title` | yes | one line, family-readable |
| `summary` | yes | two to four sentences in plain words: what the question is and why it matters. Aim for under 500 characters; a summary that has grown past 800 belongs in `detail` |
| `short` | no | one sentence, under 200 characters, for the index: where the question stands today. Without it the index shows the first sentence or two of `summary` |
| `detail` | no | the researcher’s detail — registers, signatures, search order; shown collapsed |
| `ask` | no | what a family member could provide; the page lists these first, with a mail link |
| `owner` | no | `Karel`, `Chris`, `family` … |
| `people` | no | Gramps IDs of published people to link (`I0145`) |
| `since`, `done` | no | ISO dates; `done` on finished items (the page keeps the last ten) |
| `last_worked` | no | ISO date research was last done on this question, for work that left no dated note in the database: an archive visit, a letter sent, a search that found nothing. The page shows whichever is later, this or the newest research note (see “Last worked on” below) |
| `last_worked_by` | no | who did that work (`karel`, `woodside` …); shown beside the date when `last_worked` is the one used. A researcher’s name, or a first name: a living relative’s full name here gets the card left out, as in any other field |
| `updated` | no | ISO date the card’s wording last changed. Normally left out: the page reads it from this file’s history, card by card. Set it only to show a later date than that |
| `deciding_record` | no | one line: the single record that would settle the question, and where it should be. For a contested card. Shown on the card’s page under the summary (not on a settled card), and beside the gap on `/research/frontier/` when `frontier.json` names this card |
| `negatives` | no | searches that were run and found nothing, so that nobody runs them again: a list, one entry per search (see “Searched, and not found” below) |

Rules:

- No living person’s dates, places or details. First names and relationships are fine (“Jody’s parents”); the build drops any entry whose text contains a living person’s full name and says so in the log.
- Never name a child under 18, not even by first name (“a grandchild” is fine). The nightly export finds entries that give a child’s full name, and the site drops those entries.
- The page shows when the cards last changed (the date of the last commit to this file), beside the date of the research database. A review that changes nothing keeps the old date, so say so in the daily report instead.
- `now` means being worked on this week and holds at most four items; `next` is the queue; `open` is the normal resting state for a known question, and most items should sit there. Do not retire a status.
- Write progress into the entry, not a status report: say what was found and what is still missing, not what was filed when.
- Change another entry's wording only to correct a fact or to remove a living person's details.
- Write for the family, not the archive: the `summary` should make sense to a cousin; put signatures and image numbers in `detail`.
- Mark items `done` rather than deleting them, and keep the summary describing what was found.
- The “Flagged by the checker” list and the activity counts are generated from the database; they are not in this file. They are on `/research/health/`, with the nightly consistency checks.
- Every card has its own page (`/research/R35/`), and the index shows only the id, the title and a line or two. Lead the `summary` with where the question stands now, then what is still missing; keep the record-by-record account in `detail`, which the card's page breaks into paragraphs.
- A card's page also shows, without anyone editing the card, the newest dated research notes about the people in `people` (notes that begin `2026-12-13 (karel): …`, on the person or on a source cited for them) and the facts flagged on them. So list in `people` everyone the question is about, and put each day's finds in the database notes first: the card then needs changing only when the state of the question changes.

## “Last worked on” and “card updated”

Every card shows two dates, and neither is typed in by hand unless you want it to be.

- **Last worked on** is when research was last done on the question. The site takes the newest research note that begins with a date, `2026-12-13 (karel): …`, and is attached to a person in the card's `people`, or to a citation of that person, of one of their events, or of a family they head. The name in brackets must be on the `researchers` list in `site/config.json`; a dated research note with no name counts as well. Three kinds of note never count: the checker's (`Validator (…): …`); the line the applier writes when a citation is rated (`… (karel): rated record, 3 (high). …`), because the rating pass goes through hundreds of old citations and would mark every question as worked on while none moved; and a transcript or a citation note, whatever it begins with (the note's type must be Research). A date that has not come yet is left out, and the build log says so. If `last_worked` is later than every such note, it is used instead.
- **Card updated** is when the card's own entry in this file last changed: the date of the last commit that altered that entry, or `updated` if that is later. Editing R35 does not move R02's date, and reformatting the file moves none.
- Neither date is moved by the nightly export, by a rebuild, or by an edit elsewhere in the database. A person's record being edited is not research; a dated research note is.
- From the first date the index labels each open card: `Worked 3d ago` up to a week, `Quiet 19d` up to thirty days, `Stale: 51d` after that, and `Not yet worked` when there is no date at all. “Stalest first” on `/research/` sorts by it. Settled cards show `Settled 14 Aug` instead.
- A card with nothing in `people` can only get a date from `last_worked` or from a negative finding, so it reads `Not yet worked` until it has one. When a new teammate starts leaving notes under a new name, add the name to `researchers` (ask Claude; the list is in the code's lane), or the notes will not count.
- The date of a card's newest negative finding counts as work too: a search that found nothing is research done that day. No `last_worked` is needed for it.

## Searched, and not found (`negatives`)

```json
"negatives": [
  {"date": "2026-11-09", "source": "Vermont, Vital Records, 1720–1908 (FamilySearch index)",
   "years": "1780–1795", "query": "Samuel Wood; Brattleboro, Marlboro", "control_ok": true}
]
```

| field | needed | meaning |
|---|---|---|
| `date` | yes | the day the search was run, `YYYY-MM-DD`; not later than tomorrow |
| `source` | yes | what was searched: the index, register, site or archive, named so that someone else would know it again |
| `years` | no | the years the search covered |
| `query` | no | the names, spellings and places searched for |
| `control_ok` | no | `true` only when a control search succeeded: a name or place the index is known to hold, in those years, was found. `false` when the control found nothing either (the index does not cover them, so the empty result says nothing). `null`, or left out, when no control was recorded |

- A negative is a search that ran and came up empty. A search that was blocked, broken, signed out or behind a paywall is not one: leave it out, and say what stopped it in `detail`.
- The page lists them newest first under “Searched, and not found”, each with what its control search showed.
- Each different `source` whose control did not fail counts as one search tried on the question. `/research/frontier/` says that count beside a gap that names the card, and a gap is not called a brick wall on fewer than five.
- The words are read for living people's names and children's names like the rest of the card.
- An entry with no date, no source, a date that is not `YYYY-MM-DD` or has not come yet, or a `control_ok` that is not `true`, `false` or `null`, is dropped and the build log says why. So is a `deciding_record` that is not one line of text. A pull request with one fails its check; the nightly build goes on without it.

## The edge of the tree (`frontier.json`)

`/research/frontier/` (“Parents still to find”) lists every direct ancestor of the starting person whose father or mother is not on record, the nearest generation first. The list itself comes from the research database every night and needs nothing from this folder. `frontier.json` holds only what a researcher has judged about a gap:

```json
{"items": [
  {"person": "I0387", "father": "probable", "mother": "probable", "card": "R39",
   "note": "The 1759 baptism names both parents; they are not in the tree yet."}
]}
```

| field | needed | meaning |
|---|---|---|
| `person` | yes | the Gramps ID of the ancestor whose parent is missing (the child, not the parent) |
| `father`, `mother` | one of them | the state of that gap: one of the seven words below |
| `card` | no | the research card where the work on this gap is written up. Its `deciding_record` and its count of searches are shown beside the gap |
| `note` | no | one line for the family, in plain words |

| word | on the page | when |
|---|---|---|
| `unassessed` | Not yet looked at | nobody has judged the gap. This is what every gap shows until it is listed here, so it never needs writing |
| `open` | Open | there are leads to follow |
| `stalled` | Stalled | no way forward for now |
| `brick_wall` | Brick wall | a documented dead end. Not before five different searches are logged as `negatives` on the gap's `card`: until then the page shows the gap as Stalled and says how many are logged |
| `disputed` | Disputed | a parent has been proposed, and the case is contested |
| `probable` | Probable | the records point to a parent, but no original record says so yet |
| `confirmed` | Confirmed | an original record names the parent; adding them to the tree is all that is left |

- One entry per person. The research cards that are open on the person are linked on the page without being listed here; `card` puts one of them first.
- When the parent is added to the research database the gap leaves the page that night, and the entry is no longer used (the build log says so): take it out at the next edit.
- An entry is dropped, and a pull request with it fails its check, when it names no person or one who is not on the site, gives a word that is not one of the seven, lists a person twice, or has a `note` that names a living person. The nightly build goes on without the entry.
- Only people shown in full are ever listed on the page. An entry for a living ancestor is ignored: the site says nothing about the living beyond a name.
- The same rules as the board for names: no living person's full name, and no child under 18 at all. A child's name anywhere in the file takes all the hand-kept states off the page until it is removed.

## Why a source needs a look (`flags.json`)

The checker stamps a source “needs a look” whenever it has a remark to make. Its note says what it saw; it does not say what would settle it, and often nothing needs settling (a married name, a census age a year out). `flags.json` holds one reading per flagged citation, and the pages print it under the fact, on the source's page and at `/research/health/#flagged`. Since site update 25l; the code is `site/flags.py`.

```json
{"read": "2026-12-26", "by": "claude",
 "items": [
  {"id": "C0133", "note": "2026-10-28", "kind": "ok", "why": ["m"]},
  {"id": "C0147", "note": "2026-10-28", "kind": "open",
   "settle": "The 1881 census has him born in Quebec; the tree says Vermont. A baptism, or the birthplace given in his other censuses and at his death, would decide."}
 ]}
```

| field | meaning |
|---|---|
| `id` | the citation |
| `note` | the date in the heading of the checker's note the reading was made from (`Validator (…, 2026-10-28): …`). When the checker looks again and leaves a newer note, the reading stops counting until it is read again |
| `kind` | `ok` nothing more to find · `detail` a date, number or word in the citation, its transcription or a note to correct · `part` the source covers part of the fact, or is attached to a fact it says nothing about · `wrong` the image or entry is not the one cited, or is about someone else · `fix` the tree is wrong on a point and the record in hand shows how · `open` two records disagree, or nothing ties the record to the person, or a word needs a second reading |
| `why` | for `ok` only, one or more of: `m` a married name the tree already has · `a` an age or year of birth within three years · `s` a spelling, an initial or a familiar form of the name · `p` a page number · `t` the record contradicts itself and the rest agrees with the tree · `l` the last home, or Bohemia said for Moravia |
| `settle` | for every other kind: one or two plain sentences, what is wrong and what would put it right. If the family might know, say so |
| `read`, `by` | when the file was last gone through, and by whom; shown on the checks page |

Rules:

- A reading clears nothing. A flag comes off in one way: a `review` proposal says why it can, and Chris approves it (`tools/PROPOSALS.md`, “review”; applier 0.7.0). The reading then simply stops being used, and `python3 site/flags.py data/bundle.json content` lists it as no longer needed.
- A reading of kind `ok` is the reason a flag can be closed. `python3 site/flags.py --review` writes the `review` proposals for all of them at once, signed with the file's `by`; it leaves out a source that the checker thought might be someone else's (verdict not “supports” or “consistent”, or confidence 0 or 1), which the checker should read again first. For any other kind, close the flag only once the thing is settled (the tree corrected, the citation repaired), and say in `why` what was done.
- `by` must be `karel` or `claude` for `--review` to sign the proposals. Change it, and `read`, when you go through the file.
- When a flag is dealt with, leave the reading until the flag itself is gone.
- A new flag has no reading. Since validator 0.6.0 the checker's note says what kind the flag is and what would settle it, and the page prints that; a reading made from that note replaces the checker's words with yours. For a note older than that the page says only what the verdict allows, and the list shows it as “not sorted yet”.
- When the checker has read a flagged source again and has no remark left, the page says so and that the stamp waits for Chris: the checker has filed the `review` itself.
- No living person's full name and no child's name, as on the board: the build drops a reading that names a living person, and the export marks one that names a child.
- A reading with a field missing or a `kind` or `why` that is not in the table is dropped, and the build log says which.
