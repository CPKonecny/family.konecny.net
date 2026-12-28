# Proposals: how research reaches the research database

Nothing is typed into Gramps by an agent. A researcher writes one JSON file per change into
`proposals/inbox/`; `tools/apply_proposals.py` (the applier) checks each file and either applies it,
rejects it, or holds it for Chris. This page is the reference for those files. The applier is the
judge: if this page and the applier disagree, tell Claude.

Version: applier 0.7.3, 27 December 2026.

## Where a file goes, and when

| Folder | Meaning |
|---|---|
| `inbox/` | filed, not yet looked at |
| `applied/` | done; change actions also leave `undo/NAME.undo.json` |
| `rejected/` | not done; `NAME.reason.txt` says why. Fix the file and file it again |
| `held/` | waiting for Chris; `held/_WAITING.txt` lists everything waiting, in the applier's own words |

The applier runs from cron every half hour. Within that time a file has left `inbox/` for one of the
other three folders; if it is still in `inbox/` after an hour, the applier is not running: tell Chris.
A file in `applied/` is in Gramps at once. The public site shows it after the nightly export (03:15).

A file filed again under the same name replaces the one in `held/` and has to be approved again.

## What goes in, and what waits for Chris

Everything goes in at once, with its rating and its caveats written onto the record, except:

1. **Children, and private records.** Someone may be living when the tree has no death, burial or
   cremation for them (an undated one counts) and they were born in the last 100 years, or nothing dates
   them. Since applier 0.7.0 (26 Dec 2026) a file about such a person **goes in at once when they are 18
   or over** and nothing in it is marked private. It waits when:
   - they may be under 18. Their own birth date decides, read as late as it allows: a year alone counts
     as 31 December, `about` adds two years, `after` ten;
   - nothing shows that they are 18. With no birth date the applier takes the latest year they can have
     been born from any dated event of their own, of a family they head, of their children, partner or
     parents (research notes do not count), and from what other files in the same batch say of them: a
     child's birth, their own wedding. If that year is less than 18 years back, or there is nothing to
     go on, the file waits. The public site names a living adult and must never name a child.
     **A husband or wife counts as 18 or over** (0.7.1; Chris, 26 Dec 2026): somebody the tree has as
     a partner in a marriage, the new person of an `add_person` that names a spouse and the spouse it
     names, the partners of an `add_family` filed with its `marriage`, and the two people of a marriage
     filed with `add_event`. It counts across the files of one batch: a husband filed with no date goes
     in when his wife's file names him. A birth date still decides before any of this, and somebody
     whose father or mother by birth was born less than 30 years ago waits whatever they are filed as;
   - the file gives them a birth, baptism or christening date, new or corrected, under which they may
     be under 18, though the tree has them as an adult;
   - the person is private, the file adds a private person, or it marks what it adds about someone who
     may be living as private (`"private": true` on the family, the event or the note);
   - it records a death, burial or cremation for someone the tree has as living. That puts all of their
     details on the public site, so Chris sees it first;
   - they were born in the last 100 years and died before 50 (Chris decides on young deaths; file them
     `"private": true` as before, this is the backstop);
   - it makes a record private or public (`set_private`, `"private"` in a `set`);
   - Chris has tagged the person `ask-chris` in Gramps Web: whatever is about them waits for him.

   **To keep a living adult from waiting, give the birth year the source gives.** Where it gives none,
   an estimate marked `"date_quality": "about"` will do, as for a child; say in the `reasoning` what the
   estimate rests on (a husband's year, a wedding, the eldest child). Someone already in the tree is
   dated the same way with an `add_event` of type `Birth`. A person with no date at all keeps waiting,
   each time, also after Chris has approved them once, unless they are a husband or wife. So name the
   spouse where the paper gives one (`spouse_…` in `relations`): do not leave a married couple as two
   people who only share a child. Two people filed only as the parents of a child, with no date between
   them, wait until Chris has seen them once.
2. **Low confidence.** A claim rated 0 (very low) or 1 (low). A claim with no `citation` stands on the
   Ancestry tree and counts as 1 at most, so it always waits; approved, it goes in cited to the source
   "Konecny Family Tree (Ancestry)", tier `tree`. (About someone who is not in the Ancestry tree it is
   rejected instead: the Ancestry tree cannot be its source.) Evidence for a fact that is already there
   (`add_citation`, `add_media`, `add_note`) and `rate` do not wait for being low: they add no claim.
3. **Merges**: `merge_family`, `merge_event`. **And `move_child`**, whatever its rating: it is the one
   change that takes a link away.
4. **Chris's own line** (him and every ancestor of his in the tree): a correction to a record of his or
   an ancestor's (`update_person`, `update_event`, `update_family` with `set`), and anything that gives
   him or an ancestor new parents (`add_children` or `add_family` with an ancestor as the child).
   Additions about them go in: events, citations, notes, and their brothers, sisters and other marriages.
5. **`review`**, always: the checker's flag never comes off a citation or a fact without Chris.
6. Anything that depends on a person whose own `add_person` is waiting.

The applier looks at held files again at every run, so a file that no longer needs Chris is applied at
the next run without his approval.

Chris sees a description that the applier writes from the file and from Gramps, not the researcher's
summary. Never describe to Chris what a held proposal does from memory: quote `held/_WAITING.txt`.
Proposals that change the same record are marked there to be read together.

## If you are looking for…

| You want to | Use |
|---|---|
| put a person who is already in the tree into a family that exists (`link_child`) | `update_family` with `add_children` |
| take a person out of a family they were put in by mistake, and put them with the right parents (`remove_child`, `reparent`) | `move_child` |
| the same, as an adopted, step or foster child | `update_family` with `add_children` and `rel` (or `father_rel` / `mother_rel`) |
| correct a name, add a suffix, a married name or another name (`rename_person`) | `update_person` |
| correct the sex recorded (`set_gender`) | `update_person`, `set.gender` |
| fill the empty father or mother of a family, or swap the two (`set_family_parents`) | `update_family`, `set.father` / `set.mother` |
| join two families that are really one (`merge_families`) | `merge_family` |
| get rid of a duplicate or empty event (`delete_event`) | `merge_event` |
| correct the date or place of an event that is there | `update_event` |
| keep a person, family, event or note off the public site (`set_private`) | `set_private`; for something new, `"private": true` in the `add_…` file |
| show a child under 18 without their name | nothing: give their birth year, and the applier tags them `minor` |
| record a marriage | `family.marriage` in `add_family`, or `add_event` with type `Marriage` |
| rate a citation that is there, or correct its tier (`rate_citation`, `set_confidence`) | `rate` |
| say why a "needs a look" flag can come off a citation (`close_flag`, `unflag`) | `review` |
| cite who belongs to a family (the source for the links) | `add_citation` with `family` |
| file someone a family paper names who is not in the Ancestry tree | `add_person` with `local_id` and `"ancestry_attached": false` ("Not on Ancestry", below) |
| file a fact that Ancestry does not have, about someone who is in the tree | any action with its own `citation` and `"ancestry_attached": false` |
| say that someone filed without Ancestry is now in the Ancestry tree | `update_person`, `set.ancestry_id` |
| file someone whose surname no source gives | `add_person` with `"surname_unknown": true` |
| take a surname off someone who was filed under a husband's or a parent's | `update_person`, `"set": {"surname_unknown": true}` (0.7.3) |

Three things cannot be asked for: taking a parent out of a family, deleting a person, and changing the
words of a note, a citation's page or a media description that is already there. Write those to Chris; for
a text, the record's ID and the words it should have. (A child can be taken out: `move_child`. An event's
description can be changed with `update_event`, but the old words are kept in a note on the event, so not
when the old words are what has to go.)

## Every file

```json
{
  "proposal_version": 1,
  "agent": "karel",
  "action": "add_event",
  "ancestry_attached": true,
  "reasoning": "What the record says and why it is this person.",
  "confidence": 2,
  "caveats": "What could make this wrong, in a sentence or two (optional).",
  "conflicts": "Optional: what disagrees with it."
}
```

**Every claim is rated.** `add_person`, `add_family`, `add_event`, `update_person`, `update_family`,
`update_event` and `move_child` carry a confidence, 0-4, how sure you are of the claim as a whole (the record and that it
is this person): 0 very low, 1 low, 2 normal, 3 high, 4 very high. Give it once: as `confidence` on the
file, or as the citation's `confidence` (if both are given they must agree). It may not be higher than
the citation's tier allows (below). A claim with no rating is rejected.

**Caveats** are what a reader should know before relying on it: a name spelled differently, an age that
is off, a household that could be a different family, a link that rests on one record. They are written
onto the citation as a public note beginning "Caveat" and shown beside the fact on the public site, so
write them for the family: plain words, no names of living people (a caveat that names one is held back
from the site, like any note). `caveats` may be one text or a list of texts.

`ancestry_attached` says whether the Ancestry tree shows what the file asks for, and must be `true` or
`false`. `true`: it does; for a repair of something that is wrong only in Gramps, `true` means Ancestry
already shows it correctly. `false`: it does not, and the file stands on a citation of its own; when
that is accepted is under "Not on Ancestry", below. Other fields (`created`, `review`, …) are ignored.

People are named by `{"ancestry_id": "212806949341"}`, by `{"gramps_id": "I0238"}`, or by
`{"local_id": "CZ-0014"}` for someone who was filed without the Ancestry tree. In `add_person` and
`add_family` the fields are plain strings and come in the same three spellings: `father_ancestry_id`,
`father_gramps_id` or `father_local_id`, and so on. Families, events and notes are named by Gramps ID
(`"F0183"`, `"E1555"`, `"N0012"`).

Dates are text in quotes: `"1898"`, `"1898-07"` or `"1898-07-04"`, with optional `"date_quality"`:
`exact`, `about`, `before`, `after`, `estimated`, `calculated`. `between` is not supported. A date
written any other way (`"abt 1880"`, `"4 July 1898"`, a bare number, a month 13, a day in the future)
rejects the file; nothing of it is written.

A `citation` is:

```json
{
  "source_title": "Manitowoc Herald-Times",
  "page": "16 April 1979, p. 3",
  "tier": "index",
  "confidence": 2,
  "repository": "2manitowoc.com",
  "transcription": "the words as written",
  "image": "karl-obit.png",
  "url": "https://…", "date": "1979-04-16", "author": "", "pubinfo": "",
  "source_type": "", "information": "", "evidence": "", "ancestry_record_id": ""
}
```

The first four are required. The highest confidence each tier may claim: `record` 4 (and it needs an
`image`, a file put in the inbox beside the proposal), `compiled` 3, `index` 2, `oral` 2, `tree` 1,
`ai-draft` 0.

## Not on Ancestry

Gramps is the record. From applier 0.6.0 nothing has to be in the Ancestry tree first, as long as the
file carries a source of its own and says so: `"ancestry_attached": false`.

**When `false` is accepted**

* The file has a `citation` of its own: a family paper, a letter, what a relative says, a register, a
  newspaper. Any tier; the rating rules are the same.
* Not when the citation is the Ancestry tree itself. Not when the record was found on Ancestry (the
  citation has an `ancestry_record_id`, a `url` on Ancestry, or Ancestry as its `repository`): what is
  found on Ancestry is attached there first and filed with `true`, as before.
* A claim with no citation cannot say `false`: with none it would be cited to the Ancestry tree.
* `add_note` may say `false` for a person who is not in the Ancestry tree (and, as before, any AI-draft
  research note may).
* `set_private`, `merge_family` and `merge_event` change Gramps only and say `true`, as before.

**A person who is not in the Ancestry tree** is filed with a `local_id` in place of the `ancestry_id`:

```json
{
  "proposal_version": 1, "agent": "karel", "action": "add_person", "ancestry_attached": false,
  "reasoning": "The chart puts him under her as her eldest son.",
  "person": {"local_id": "CZ-0014", "first_name": "Josef", "surname": "Novák", "gender": "M",
             "birth": {"date": "1901"}, "death": {"date": "1970-03-01"}},
  "relations": {"mother_gramps_id": "I0123"},
  "citation": {"source_title": "Chart of the Novák family, drawn by a cousin, 2011", "page": "left branch",
               "tier": "compiled", "confidence": 3}
}
```

* **The local ID is yours to give**: capital letters and digits in two to four groups joined by
  hyphens, a letter first (`CZ-0014`, `WOOD-031`). A code, not a name. One person, one local ID, for
  good: it is kept on the person in Gramps (the attribute "Local ID"). The same ID filed again is the
  same person, and is rejected as already there.
* **Look first.** Before you give anyone a local ID, look for them in the tree (the site's search, or
  `data/bundle.json`). If they are there, do not add them again: name them by Gramps ID.
* **The applier looks too.** A new person with the name of someone already in the tree (case and
  accents aside, married names included) and nothing to tell the two apart (the sex, or a year of
  birth or death more than two years off) is rejected, and the reason says who they look like. If
  they are that person, use the Gramps ID. If they are someone else, add `"not_same_as": ["I0123"]` to
  `person` and say why in `reasoning`; Chris is shown it. For a namesake who is new in the same batch,
  put their local ID (or Ancestry ID) in the list.
* **Naming people.** For someone already in the tree the Gramps ID is the safe choice: it is on their
  page, living people included. A local ID is needed only for someone new in the same batch, who has
  no Gramps ID yet. Name each person one way: `father_gramps_id` and `father_local_id` together are
  rejected, and so is a Gramps ID in `father_ancestry_id`.
* **A claim about someone who is not in the Ancestry tree always needs a citation**, whatever the file
  says about Ancestry.
* **If they are added to the Ancestry tree later**, record it: `update_person` with
  `"set": {"ancestry_id": "…"}` and `"ancestry_attached": true`. That needs no rating and no citation.
  The local ID stays. Adding them a second time with `add_person` under the Ancestry ID is rejected,
  and the reason points here.

Chris can list who is in the tree and not in the Ancestry tree, and which applied files said `false`:
`python3 apply_proposals.py --no-ancestry`.

## Additions

### add_person

```json
{
  "action": "add_person",
  "person": {
    "ancestry_id": "212815086130", "first_name": "Caroline M.", "surname": "Karl", "gender": "F",
    "married_surname": "Langenkamp", "suffix": "", "call_name": "", "nickname": "",
    "birth": {"date": "1919-04-06", "place": "Kewaunee, Wisconsin", "description": ""},
    "death": {"date": "2006-12-13", "place": "Wauwatosa, Wisconsin"},
    "private": false
  },
  "relations": {
    "father_ancestry_id": "212814968024", "mother_ancestry_id": "212814977135",
    "spouse_ancestry_id": "",
    "father_rel": "Birth", "mother_rel": "Birth"
  },
  "citation": { }
}
```

* `surname` is the **birth** surname and may be empty if it is not known; then give `married_surname`.
  A woman is entered under her birth name with the married name as `married_surname`, whatever she
  was known as. If no source gives either, say `"surname_unknown": true` and file the first name
  alone. Never guess a surname from a husband's or a parent's.
* Someone who is not in the Ancestry tree has a `local_id` in place of the `ancestry_id`, and parents
  and a spouse may be named by Gramps ID or local ID: `father_gramps_id`, `spouse_local_id` and so on
  ("Not on Ancestry", above). `not_same_as` is explained there too.
* `suffix` is `"Jr."`, `"III"` and the like.
* **A new person must be linked to someone**: a father, mother or spouse in `relations`, or an
  `add_family` / `update_family` in the same batch that places them. A person on their own is
  rejected.
* Name **both** parents when both are known and in the tree. A child filed with the father only goes
  into a father-only family, apart from the couple's family; that is how split families were made.
* `father_rel` / `mother_rel`: `Birth` (default), `Adopted`, `Stepchild`, `Foster`, `Sponsored`,
  `Unknown`. A child adopted by a stepfather is `"father_rel": "Adopted", "mother_rel": "Birth"`.
* Parents and spouses may be new people in the same batch; the applier works out the order. If the
  proposal of someone they depend on is rejected, they are rejected too. (Two new spouses who name
  each other are the exception: if the second fails, the first is already in, and the log carries a
  WARNING to link them later with `add_family`.)
* `"private": true` marks the person and their birth and death events private. A family the applier
  makes with them in it (with a spouse, or with the other parent of a child) is private too.

### add_family

Links people who are already in the tree. At least one parent; children are linked by birth.

```json
{
  "action": "add_family",
  "family": {
    "father_ancestry_id": "212811655300", "mother_ancestry_id": "212811655323",
    "children_ancestry_ids": ["212815100001", "212815100002"],
    "marriage": {"date": "1947-12-27", "place": "Manitowoc, Wisconsin", "description": ""},
    "private": false
  },
  "citation": { }
}
```

If the couple already has a family the children are added to it; otherwise the family is made.
A family is private when `private` is true or when either partner is private; one made earlier in
the same batch (when the second of the couple was added) counts as new. On a family that was in the
tree before the batch, `"private": true` is not applied but rejected: use `set_private` for that. Every ID given must
be in the tree. A child who already has a father or mother by birth in another family is rejected:
use `update_family` with a relationship, or `merge_family`. Parents and children may be named by
Gramps ID or local ID as well: `father_gramps_id`, `mother_local_id`, `children_gramps_ids`,
`children_local_ids`.

`marriage` is optional and needs both partners and a `citation`. If the family already has a marriage
of that date (or of that year, when only a year is given) the citation is added to it and no second
one is made. With no children listed, the file simply records the couple and their marriage.

### add_event

```json
{
  "action": "add_event",
  "subject": {"gramps_id": "I0393"},
  "event": {"type": "Death", "date": "1953-01-15", "place": "Manitowoc, Wisconsin",
            "description": "", "role": "Primary", "private": false},
  "citation": { }
}
```

* A citation is required.
* Marriage, divorce and the like go on the couple's family: add `"spouse": {"ancestry_id": "…"}` if
  the subject has more than one family.
* If the person already has an event of that type and date, the citation is added to it and no second
  event is made. A year-only proposal joins any event of that type in that year.
* For birth, death, burial, cremation, baptism and christening the applier also fills in an empty
  placeholder left by the import, and sharpens a year-only event of the same year, instead of adding
  a second one. A different date is kept as a second event: that is evidence, not a duplicate. If the
  date in the tree is simply wrong and should be replaced, that is `update_event`.
* `"private": true` keeps the event off the public site whatever happens to the person.

### add_citation, add_note, add_media

```json
{"action": "add_citation", "subject": {"ancestry_id": "…"}, "event_gramps_id": "E1556", "citation": { }}
{"action": "add_citation", "family": "F0155", "citation": { }, "caveats": "…"}
```

```json
{"action": "add_note", "subject": {"ancestry_id": "…"},
 "note": {"type": "Research", "text": "RESEARCH SUMMARY — …", "tier": "ai-draft", "private": false}}
```

```json
{"action": "add_media", "subject": {"ancestry_id": "…"}, "citation": {"image": "stone.png", "…": "…"}}
```

Without `event_gramps_id` the citation goes on the person; with `family` (and no subject) it goes on
the family: the source for who belongs to it. `note` may also be plain text. A research
note with `"tier": "ai-draft"` and no citation, event or media may say `"ancestry_attached": false`
whoever it is about; any other note may say it only for a person who is not in the Ancestry tree.

## Changes

A change goes in at once like anything else, unless it falls under one of the points above, and leaves
`undo/NAME.undo.json` so that Chris can put it back.

### rate

A new tier, confidence and caveats for citations that are already in the tree: the rating pass. Up to
100 in one file; it never waits for Chris, because it claims nothing.

```json
{"action": "rate", "reasoning": "Why, for all of them (each may give its own).", "ratings": [
  {"citation": "C0001", "tier": "index", "confidence": 2, "caveats": "Index only; no image seen."},
  {"citation": "C0002", "tier": "record", "confidence": 4, "image": "c0002.png",
   "transcription": "the words as written", "reasoning": "The image names him, his wife and the farm."}]}
```

`tier` and `confidence` follow the same table as a citation's. `record` needs the record's image: on
the citation already, or as `image` (a file in the inbox beside the proposal). A transcription or an
image also lets the validator check the citation. `ancestry_attached` is not needed.

### review

Closes the checker's flag on citations: the tag `needs-human`, which the site stamps "needs a look".
The checker sets it on a citation, and on the facts the citation is cited on, whenever it has a remark.
A review says, for each citation, why the flag can go. It **always waits for Chris**: nothing else
takes a flag off. Up to 100 citations in one file. `ancestry_attached` is not needed.

```json
{"proposal_version": 1, "agent": "karel", "action": "review",
 "reasoning": "The reason for every citation below that gives none of its own.",
 "reviews": [
  {"citation": "C0133", "why": "The census lists her as Smith, her married name, which the tree has."},
  {"citation": "C0140", "why": "The tree was corrected on 27 Dec (update_event, E0072): the record and the tree now agree."},
  {"citation": "C0151"}]}
```

Each item has `citation` and, unless the file's `reasoning` is the reason, `why`: one or two plain
sentences. Nothing else is read (`reason`, `note` and the like are rejected, so that a reason is never
dropped unseen).

What Chris sees before he approves: each citation with its source and page, what it is cited on, what
the checker said of it and when, and the reason. A citation that the checker did not find to support
its fact (any verdict but `supports` or `consistent`) is marked `!`: closing it says that this has been
put right, so say how in `why`.

What approval does:

- the citation loses `needs-human` and is tagged `ai-validated` (the site: "AI-checked"). One tagged
  `reviewed` keeps that tag and gets no other;
- the reason stays on the citation as a note: `Flag closed (2026-12-27, approved by Chris): … Proposed
  by karel in FILE.` The site shows it with the citation's other notes;
- an event or a family that the citation is cited on loses the flag too, **unless another citation there
  still carries one**. Close that one as well, in the same file or a later one, and the fact follows;
- a citation that is no longer flagged is skipped. If one of its facts is still flagged and no flagged
  citation is left on it, naming the citation closes the flag on the fact;
- `--undo` puts all of it back. Undo reviews in the reverse of the order they went in.

Close a flag only when nothing is left to settle: the record and the tree agree, and what the checker
remarked on is ordinary for the kind of record (a married name that the tree has, a census age within
three years, another spelling, a stamped page number), or the tree or the citation has since been put
right. **A flag on an open question stays.** So does one on a record that is attached to the wrong fact:
no action takes a citation off a fact yet, so add a caveat with `rate` and leave the flag.

A file whose citations are all closed already is rejected with "nothing to close". The checker files
reviews of its own when it has read a flagged citation again and has no remark left (`agent`:
`validator`), and Claude may file one from its reading of the checker's notes (`agent`: `claude`).
Every other action is Karel's alone.


### update_person

```json
{
  "action": "update_person",
  "subject": {"gramps_id": "I0401"},
  "set": {
    "surname": "Suchomel", "married_surname": "Wacek",
    "first_name": "Anna", "suffix": "", "call_name": "", "nickname": "",
    "also_known_as": ["Annie Wacek", {"first_name": "Anna", "surname": "Sukomel"}],
    "gender": "F", "private": true, "prefer_event": "E0123"
  },
  "citation": { }
}
```

Give only what changes. `first_name`, `surname` and `suffix` correct the main (birth) name.
`married_surname` and `also_known_as` add alternate names if they are not there yet. `prefer_event`
makes one of several births or deaths the main one shown. `citation` is optional and goes on the
person. Filing the same change twice does nothing the second time.

`"set": {"surname_unknown": true}` takes the birth surname off (0.7.3). It is for someone who was filed
under a surname no source gives her: a wife under her husband's, a child under a parent's. Say the
married name in the same file if it is not on the record yet:

```json
"set": {"first_name": "Bertha Marie", "surname_unknown": true, "married_surname": "Hansen"}
```

The birth name is then the first name alone, as `add_person` files it with `"surname_unknown": true`.
`--held` says whether the surname that comes off stays on the record as a married or other name. An
empty `"surname": ""` is still rejected, so that a surname never goes by accident; `surname_unknown`
together with `surname` is rejected too. When a record gives the birth surname later, `"surname"` puts
it on.

`"set": {"ancestry_id": "212806949341"}` records that someone who was filed without the Ancestry tree
has since been added to it ("Not on Ancestry", above). On its own it needs no rating and no citation.
An Ancestry ID that is there is never replaced, and one that another person has is rejected.

### update_family

```json
{
  "action": "update_family",
  "family": {"gramps_id": "F0183"},
  "set": {"mother": {"gramps_id": "I0401"}, "private": false, "type": "Married"},
  "add_children": [
    {"gramps_id": "I0407"},
    {"ancestry_id": "…", "father_rel": "Adopted", "mother_rel": "Birth"},
    {"ancestry_id": "…", "rel": "Adopted"}
  ],
  "citation": { }
}
```

* `family` may also be `{"father": {…}, "mother": {…}}` when exactly one family has those parents.
* `add_children` links people already in the tree. For a child already in the family it corrects the
  relationship; if the relationship is already as given, nothing happens. `rel` sets both sides.
* `set.father` / `set.mother` fill an empty place. Giving both, the other way round, swaps them.
  **Nobody is ever replaced**: taking a parent out is done by Chris. A parent who is filled in becomes
  the parent of every child already in the family, so the source has to say so for each of them.
* A person has one father and one mother by birth. Linking a child by birth to a second set of
  parents is rejected; so is linking a child into two families that share a parent (merge them).
  If the first set of parents is the mistake, do not add a second: move the child (`move_child`).
* A child is never taken out of a family here: `remove_children` is rejected.
* If the couple already has another family, the applier says to merge instead.
* `type`: `Married`, `Unmarried`, `Civil Union`, `Unknown`.

### move_child

Takes a person out of a family in which they were recorded as a child by mistake and, where the right
parents are known, puts them there. One file for each child.

```json
{
  "action": "move_child",
  "child": {"gramps_id": "I0160"},
  "from": {"gramps_id": "F0081"},
  "to": {"mother": {"gramps_id": "I0159"}},
  "confidence": 3,
  "citation": { },
  "caveats": "Her father is not named in anything read."
}
```

* `from` is the family the person is a child in now, by Gramps ID.
* `to` is where they belong: a family's Gramps ID (`"F0123"`), or its parents as
  `{"father": {…}, "mother": {…}}`, either of which may be left out. If one family has exactly those
  parents, it is used; if none has, one is made; if several have, give the Gramps ID. Name only the
  parents the source names: a family with one parent is right when only one is known.
* With no `to` the link is only taken away. That is rejected when it would leave the person tied to
  nobody (no other parents, no family of their own): name where they belong, or write to Chris.
* The person goes in by birth unless `rel` (or `father_rel` / `mother_rel`) says otherwise. The rule of
  one father and one mother by birth applies to the family they join; the one they leave no longer counts.
* **It always waits for Chris**, whatever its rating. `held/_WAITING.txt` names the person, the family
  they leave with the children who stay there, and the family they join.
* Cite what shows that the old link is wrong. The citation goes on the family the person joins, or on
  the person when there is none. A note on the person says which family they were recorded in before.
* Nothing else moves: the person's own marriage and children, their events and their other records
  stay as they are, and so do the other children of the family they leave, in their order.
* A parent filed in the same batch (`add_person`) may be named in `to`; the move waits until that
  person is in the tree.
* Filed again after it was applied, it does nothing. `--undo` puts every link back and removes a
  family that the move made.

### update_event

Corrects an event that is already there: its date, place or description, or whether it is private.

```json
{
  "action": "update_event",
  "subject": {"gramps_id": "I0393"},
  "event": {"type": "Birth"},
  "set": {"date": "1866-05-30", "date_quality": "exact", "place": "Bohemia"},
  "citation": { }
}
```

* The event is named by Gramps ID (`"event": "E1601"`) or, when the ID cannot be seen, by its type:
  `{"type": "Birth"}` if the person has one birth, `{"type": "Residence", "date": "1910"}` (the date it
  has **now**) if there are several. For a family's event give `"family": {"gramps_id": "F0032"}` in
  place of `subject`.
* `set` may hold `date` (with `date_quality`), `place`, `description`, `private`. Give only what
  changes. A date or place cannot be taken away, only replaced.
* A new date or place needs a `citation`; it is added to the event beside the ones already there.
* What the event said before is kept in a note on it, with the name of the proposal file.
* If the event already says what is asked, nothing is done and no citation is added.
* Use this when the value in the tree is wrong or less exact than the record. When two records simply
  disagree, file the second one with `add_event`: both stay, as evidence.

### merge_family

```json
{"action": "merge_family", "keep": {"gramps_id": "F0183"}, "drop": {"gramps_id": "F0185"}}
```

Folds `drop` into `keep`: children, events, citations, notes and media move over and `drop` is
deleted. Allowed only when the two share a parent and no place holds two different people: each of
father and mother must be the same person in both, or missing in one (the family kept then gets that
parent). Two families with different fathers are not duplicates and are rejected.

### merge_event

```json
{"action": "merge_event", "subject": {"gramps_id": "I0059"}, "keep": "E1555", "drop": "E0240"}
```

```json
{"action": "merge_event", "family": {"gramps_id": "F0072"}, "keep": "E0700", "drop": "E0912"}
```

```json
{"action": "merge_event", "subject": {"gramps_id": "I0062"}, "type": "Birth"}
```

Folds a duplicate event into the one kept: its citations, notes and media move over, and what the
kept event lacks (date, place, description) is filled from it. This is also how an empty or duplicate
event is removed; nothing is ever simply deleted. Both must be events of the person or family named,
and of the same type. Keep the fuller one.

With `type` in place of `keep` and `drop`, the applier takes the two events of that type that the
person has (there must be exactly two) and keeps the fuller one. That is for people whose event IDs
are not in the published bundle. It is refused if the two have different dates: which date stands is
a research decision, so name `keep` and `drop`.

If the two have different dates or different place records the proposal is rejected unless it says
`"allow_different": true`; then a note on the kept event records what the dropped one said.

### set_private

```json
{"action": "set_private", "records": ["I0123", "F0045", "E0678", "N0012"], "private": true}
```

Marks people, families, events and notes private (`true`) or public again (`false`). `records` are
Gramps IDs; a person may also be given as `{"ancestry_id": "…"}`. Only what is listed changes.

* A private person is left off the public site altogether, and so is everything that hangs only on
  them, so their events need not be listed.
* A private **family** takes the link away as well: the partners no longer show as a couple and the
  children show no parents, while each of them is still listed by name. To keep a household off the
  site, list the people.
* `"private": false` puts things on the public site. Chris sees exactly what, and decides.

## Rules the applier cannot check

* Take relationships from the source itself, page open, never from a summary of it.
* What you find on Ancestry is attached on Ancestry first, as before. `"ancestry_attached": false` is
  for what Ancestry does not have: family papers, letters, what relatives say, archives read elsewhere.
* Before you add anyone without an Ancestry ID, look for them in the tree. The applier's own check
  goes by the name and the dates on record, and cannot know a nickname or a second marriage.
* From family papers (the Reunion Book, letters): names, relationships, and dates and places of
  birth, marriage and death only. No health, cause of death, character, work or addresses.
* Living adults go in with `"private": false`, and since applier 0.7.0 without waiting for Chris when
  the tree can show that they are 18 or over, or when they are a husband or wife (0.7.1; see "What goes
  in, and what waits for Chris"). The public
  site shows a living person by name and family links only: no dates, places or details. Make a living
  person private only when Chris has said so for that person.
* Give every child a birth year, an estimate if need be (`"date_quality": "about"`). From the birth date
  the applier tags anyone under 18 `minor`, at every run, private or not, and takes the tag off on
  their 18th birthday; the public site shows a tagged person as "Living child", with no name and no
  page. A child with no birth year can't be judged and would be shown by name, so they go in with
  `"private": true` until a year is known. The tag is the applier's: never add or remove it yourself.
* Someone who died young and whose parents or brothers and sisters are living goes in with
  `"private": true`; Chris decides.
* Never name a child under 18, not even by first name, in a note, an event or media description, or
  anything in `content/`. The export holds back Gramps text that names one, and the site leaves out
  a story section or research card that does.
* Never file a Social Security number, in any field. "Social Security Death Index" and the dates are
  enough; where a transcription has one, write `[number withheld]`.
* Survivors in an obituary who may be living: how many and how related, never their names or where they
  live. The site shows a living relative by name, so a town beside "a daughter" says where she lives.
  Say what is left out where it is left out: `a daughter; a son [names and towns left out]`.
* One batch per household, so that Chris can read what he is approving.

## The rating pass (from 13 December 2026, before new research)

Every entry on the site is to carry a rating. `python3 tools/rating_worklist.py --csv worklist.csv`
lists what has none, Chris's own line first, nearest generation first:

* `rate`: a citation with no tier, imported from the Ancestry tree with Gramps' default confidence.
  Open the record on Ancestry and rate it in a `rate` file, with the transcription, and the image when
  the tier is `record`.
* `cite-fact`: a fact on the site with no citation. `add_citation` on its event with the record that
  shows it; with no record, the Ancestry tree itself (`"tier": "tree"`, confidence 1 at most) and a
  caveat that says so.
* `cite-family`: a family with no source for who belongs to it. `add_citation` with `family`.

Citations that already have a tier and an image or transcription are the validator's: Chris runs it
over them, and it rates those nobody had rated.

## Checking the tree

`python3 tools/check_tree.py` reads the published `data/bundle.json` (no login, changes nothing) and
lists what usually means a proposal went in half-finished: people linked to no one, one-parent
families beside another family of the same parent, and people with two births or deaths, each with
the proposal that repairs it. Run it after a batch has been applied and exported.

## Chris's commands

On the server, in `~/gramps-tools`:

```
python3 apply_proposals.py --held                    # what is waiting, in plain words
python3 apply_proposals.py --approve all             # approve what --held just showed, and apply it
python3 apply_proposals.py --approve NAME            # or one by one (a unique beginning of the name is enough)
python3 apply_proposals.py --reject NAME --reason "why"
python3 apply_proposals.py --undo NAME               # put back what an applied change altered
python3 apply_proposals.py --minors                  # who the site shows as "Living child", and children it can't judge
python3 apply_proposals.py --no-ancestry             # who is in the tree and not in the Ancestry tree
```

To see everything about one person before it goes in, living adult or not, tag them `ask-chris` in Gramps
Web (the person's page, Tags). Take the tag off and their files go in like anyone's. To keep a file in
`held/` from going in by itself when it no longer needs approval, refuse it (`--reject NAME --reason
"parked"`): it can be filed again.

`--approve all` covers only what the last `--held` listed, so nothing that arrived in between is
approved unseen. A `review` is listed like any other file: read the reasons, then approve it or refuse it
as a whole (`--reject NAME --reason "C0133 is still open"` sends it back to be filed again without that one). `--minors` changes nothing: it lists everyone the rule counts as under 18, with the
day each turns 18, then the children in the tree with no birth date at all. `--no-ancestry` changes
nothing either: it lists the people with no Ancestry ID and the applied files that said
`"ancestry_attached": false`, which is the list for bringing the Ancestry tree up to date. An approval is for one file with one content and is kept in
`~/.config/family-site/`, outside the proposals folder. `--undo` refuses if the same records have
been changed again since.

## For Claude

`tools/test_apply_proposals.py` runs the applier against an imitation of the Gramps Web API, and
against a real one when `APPLIER_TEST_API` is set (a scratch tree). Both must be green before a new
applier is installed. `tools/install_applier.py` runs the tests, checks that the applier on the
server is a version the new one was built on, keeps a copy of it, installs the new one, and shows
when cron last ran it.
