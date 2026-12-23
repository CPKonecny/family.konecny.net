#!/usr/bin/env python3
"""Check the readings in content/artifacts/ before they are merged.

A reading (a "sidecar", content/artifacts/<id>.json) is a researcher's line-by-line account of one record: the
outlines on its image, the transcription, the translations, the facts it states. It sits outside the research
database, so the export's living-person rule never sees it. This check runs on every pull request, beside
tools/check_stories.py, and fails if a reading

  * names anyone who is not shown in full on the site, by Gramps id or in its text (a living relative's name is
    searched for exactly as check_stories.py searches the stories; content/artifacts/living-ok.txt lists the ids
    Chris has agreed to, one per line, with a reason after a '#');
  * is not shaped as content/artifacts/README.md describes (a box outside the image or given in pixels, a line
    that points at no region, a committed image with no word on why it may be public);
  * points at a person, event, place, citation or image the bundle does not have.

The site build makes the same check and leaves a failing reading out, so nothing wrong is published even when the
research database changes under a reading overnight; this command is what tells the researcher before the merge.

    python3 tools/check_artifacts.py

Exit 0 = clean or nothing to check, 1 = at least one reading needs fixing. The work is done by site/artifacts.py.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "site"))
import artifacts  # noqa: E402

if __name__ == "__main__":
    sys.exit(artifacts.main())
