# Timeline cards (`cards.json`)

What `/timeline/` shows between the events. The timeline needs nothing from this folder: every dated event of a person
shown in full is on it already, and so are the family stories that carry a year (the military entries by their `lead`,
the ships by their arrival). A card here adds a story at a year: a deed, a fire, a move, a photograph's occasion.

Karel adds cards by pull request, like the board. Claude owns the page code.

```json
{"items": [
  {"id": "T01", "year": 1931, "title": "The deed to the lake field",
   "text": "Anton bought the field below the farm from the parish. The deed names the price and the two witnesses.",
   "line": "konecny", "people": ["I0001"], "href": "/artifact/A-lake-field-deed-1931/", "from": "Family papers"}
]}
```

| field | needed | meaning |
|---|---|---|
| `id` | yes | `T01`, `T02` …: stable, never reused |
| `year` | yes | where the card stands |
| `title` | yes | one line, family-readable |
| `text` | no | two or three sentences; the page cuts it at about 400 characters |
| `line` | no | `konecny`, `tauber`, `wood`, `toepel`, `hansen`, `morris`: the card takes that line's colour and its filter |
| `people` | no | Gramps ids of people shown in full, linked under the card |
| `href` | no | a page on this site to open from the title (`/artifact/…/`, `/stories/…/`, `/research/R35/`); an address elsewhere is not linked |
| `from` | no | a short label above the title (“Family papers”, “The Chicago Tribune”) |

Rules, as for the research board:

- No living person's full name, and nothing dated or located about a living person. The build leaves out a card whose
  text gives a living person's full name, and a pull request with one fails its check.
- Never a child under 18, not even by first name. The nightly export finds a card that names one, by its `id`.
- Say where it comes from: link the record in `href`, or name the source in `text`.
- A story with a `lead` year in `content/stories/stories.json` is on the timeline already; do not repeat it here.
