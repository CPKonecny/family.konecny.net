# The archive: readings of records (`content/artifacts/<id>.json`)

What `/artifacts/` and `/artifact/<id>/` show. The archive itself needs nothing from this folder: every image and every
transcription in the research database is a record there already, with what its citation says. A file here is a
**reading**: one researcher's line-by-line account of one record. It adds the outlines on the image, the transcription
line by line, the translations, the facts the record states and the old words explained.

Karel adds readings by pull request, like the stories and the board. Claude owns the page code and the check. Nothing
here changes the research database, and the nightly export never writes to this folder.

## Which record a file reads

The file's name is the record's id, and `id` inside it says the same.

| name | a reading of |
|---|---|
| `O0032.json` | an image in the research database (the media id). The same image imported twice is one record: a reading under either id goes to it, and one reading is enough |
| `C1566.json` | a citation's transcription, where there is no image |
| `A-some-name.json` | a document that is not in the research database: a family paper, a photograph of a page. It brings its own image, under `files/` |

The id of a record is in its page's address (`/artifact/O0032/`) and in its eyebrow line.

## Fields

| field | needed | meaning |
|---|---|---|
| `schema` | yes | `"artifact-1"` |
| `id` | yes | the file's name without `.json` |
| `media_checksum` | for `O…` | the image's `checksum` in `data/bundle.json` on the day the outlines were drawn. If the image is later replaced in the research database, the page says so and stops drawing the outlines until this is brought up to date; the words stay |
| `title` | for `A-…` | one line, family-readable. For `O…` and `C…` it replaces the title taken from the source |
| `kind` | no | `parish-register`, `civil`, `census`, `military`, `naturalization`, `passenger`, `newspaper`, `gravestone`, `directory`, `probate`, `family-papers`, `letter`, `photo`, `compiled`, `other`. Without it the kind is read from the source's title |
| `date` | no | the date of the record itself: `YYYY`, `YYYY-MM` or `YYYY-MM-DD` |
| `place` | no | a place id from the bundle (`P0123`) |
| `languages` | no | the languages the record is written in: `la`, `de`, `cs`, `fr`, `da`, `en` … |
| `people` | no | `[{"id": "I0037", "role": "the child"}]`: who the record is about. Only people shown in full on the site |
| `citations` | no | for `A-…`: the citation ids that carry this document as evidence, if any. For `O…` and `C…` the site knows them |
| `regions` | no | the outlines: `{"r": "r1", "box": [x, y, width, height], "certainty": "certain"}`. See below |
| `lines` | no | the reading, in order: `{"r": "r1", "orig": "…", "en": "…", "cs": "…", "certainty": "probable"}` |
| `facts` | no | what the record states: `{"r": "r1", "type": "Birth", "date": "1864-01-29", "person": "I0037", "event": "E0456", "text": "born 29 January 1864", "cs": "narozen 29. ledna 1864"}`. Only `text` is required |
| `glosses` | no | old words: `{"term": "domkář", "en": "cottager", "cs": "majitel domku bez polí"}`. Each term is underlined where it stands in a line's `orig` |
| `summary` | no | `{"en": "…", "cs": "…"}`: two or three sentences on what the record is |
| `by` | with a reading | who made it: `[{"who": "karel", "date": "2026-12-27", "did": "transcribed, translated, outlined"}]`. `who` is a name on the researcher list in `site/config.json` |
| `checked_by` | no | a second reader, in the same form. Until there is one the page says “No second reader has checked this reading or its translation yet” |
| `file`, `rights`, `living_checked`, `redactions`, `pixels` | `A-…` only | see “A document of its own” |

Unknown fields fail the check, so a typing mistake is caught.

## Outlines

- A `box` is `[x, y, width, height]` as **fractions of the image**, from 0 to 1, measured from its top left corner. Not
  pixels: fractions still fit when the image is shown smaller. A box at pixel (336, 1270), 1230 wide and 260 high, on
  an image 3000 by 4176 is `[0.112, 0.304, 0.41, 0.062]`.
- Each region has a name (`r`) that the lines and facts use. Several lines may share a region; the outline then leads to
  the first of them. An outline that no line and no fact uses is not drawn.
- `certainty` is `certain`, `probable` or `unclear`: a solid, dashed or dotted outline, and the same mark on the line.
  On a line it says how sure the reading of the words is.
- **Outlines are drawn only on an image the page shows.** For an image that stays behind the family login the reading
  shows its words, translations and facts, and the outlines wait. Draw them first for images that are or will be public.

## Writing a line

- `orig` is the record's own words, as written. Use the conventions already in the transcriptions: `[?]` for a character
  that cannot be read, `(?)` after an uncertain reading. Do not correct or modernize spelling here.
- `en` and `cs` are translations of that line: English, and present-day Czech for the relatives in the Czech Republic.
  Give both where you can; a line with only one keeps it whichever language the reader picks.
- A reader chooses English, Česky or the original alone. `/artifact/O0032/?lang=cs` opens the record in Czech, with the
  labels around the reading in Czech too.

## Who may be named

The same rules as the stories and the board, with one more.

- **A reading links only people shown in full.** `people[].id` and `facts[].person` must be people whose own pages show
  their dates. A reading that links a living person or a child under 18 is left out whole.
- **No living person's full name anywhere in the words**: not in `orig`, the translations, the summary, a fact or a
  gloss. An obituary's list of survivors, a census line for a child who is alive today: leave those lines out of the
  reading and say so in the summary (“the list of survivors is not transcribed here”). The check searches for every
  living relative's name exactly as it does in the stories. If Chris agrees that someone may be named, put their Gramps
  id in `living-ok.txt` in this folder, one per line, with the reason after a `#`.
- **Never a child under 18, not even by first name.** The nightly export, which knows the children's names, reads every
  file here; a reading that names one is left out and listed in the export's report.
- **Events a record states but the site does not publish** (a living person's birth on a census page) are not facts to
  list. `facts[].event` must be an event in the bundle.

## A document of its own (`A-…`)

For a paper the family holds, a page photographed on a visit, or an archive's image whose terms allow it to be shown.

```json
{
  "schema": "artifact-1",
  "id": "A-lake-field-deed-1931",
  "title": "The deed to the lake field, 1931",
  "kind": "family-papers",
  "date": "1931-05-02",
  "file": "files/lake-field-deed-1931.jpg",
  "rights": {"source": "Held by the family; photographed by Karel, October 2026", "reason": "published with Chris's leave"},
  "living_checked": true,
  "redactions": [{"box": [0.1, 0.82, 0.5, 0.05], "why": "a living witness's name and address"}],
  "people": [{"id": "I0001", "role": "the buyer"}],
  "regions": [{"r": "r1", "box": [0.08, 0.12, 0.84, 0.09]}],
  "lines": [{"r": "r1", "orig": "Sold this day to A. Lindqvist, farmer", "cs": "Prodáno tohoto dne A. Lindqvistovi, rolníkovi"}],
  "facts": [{"r": "r1", "type": "Property", "date": "1931-05-02", "person": "I0001", "text": "bought the lake field"}],
  "by": [{"who": "karel", "date": "2026-12-27", "did": "photographed, transcribed, translated, outlined"}],
  "checked_by": []
}
```

- `file` is a JPEG or PNG in `files/`, at most 2,400 px on its long edge and about 500 KB, with a copy 800 px on its
  long edge beside it, named with `-800` before the extension (`lake-field-deed-1931-800.jpg`), as the story photos are.
- `rights` is required: where the image comes from and why it may be public. Either one sentence, or `source` and
  `reason`. It is shown under the image.
- `living_checked` must be `true`: someone looked at the image itself, not its transcription, for the names, faces and
  addresses of living people.
- **A redaction is burned into the file.** Black out the part in the image you commit, and its `-800` copy. Never rely
  on the page to cover it: the file is public the moment it is merged. `redactions` records what was covered and why.
- `file` is only for `A-…`. An image that is in the research database is made public there, by Chris, in
  `export/overrides.json` (`public_media`), never by committing a copy of it here.
- Scans downloaded from Ancestry, FamilySearch or Newspapers.com are never committed, whatever the age of the original.

## What the check does

`python3 tools/check_artifacts.py` runs on every pull request, beside the stories check, and fails on:

- a reading that links or names anyone not shown in full (marked `PRIVACY`);
- a reading that is not shaped as above: a box outside the image or in pixels, a line or fact pointing at a region that
  is not there, a file with no rights, lines with no `by`;
- a pointer to a person, event, place, citation or image the bundle does not have.

The site build makes the same check every night. If the research database changes under a reading (an event merged
away, a person marked private), the build drops the broken pointer and keeps the words, or leaves the reading out if it
would name someone it may not, and says which in its log. The record's own page is always there.

A reading does not move a research card's “last worked on” date: that is still a dated research note in the database,
or the card's `last_worked`.

## One pull request at a time

As for the board and the stories: one open pull request against `main`, content only. A handful of readings of one
household is a good size. Run the check and the build before asking for a merge:

```
python3 tools/check_stories.py && python3 tools/check_artifacts.py && python3 site/build.py
```
