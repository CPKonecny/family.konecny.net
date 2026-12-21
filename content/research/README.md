# The research board (`board.json`)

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
- A card's page also shows, without anyone editing the card, the newest dated research notes on the people in `people` (notes that begin `2026-12-13 (karel): …`) and the facts flagged on them. So list in `people` everyone the question is about, and put each day's finds in the database notes first: the card then needs changing only when the state of the question changes.
