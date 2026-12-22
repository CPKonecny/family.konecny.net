#!/usr/bin/env python3
"""What changed when, read from git: who is new on the site, when each research card was last edited, when a
folder last changed.

The nightly export commits data/bundle.json, and Karel's board updates commit content/research/board.json, so the
history of those two files is a dated record the site can read at build time. The Pages build checks out the
whole history. Where there is none (a file outside a git checkout, or a shallow checkout such as the
pull-request check's) every function here answers "not known" and the page leaves the line out; nothing is
guessed from a timestamp that means something else.
"""
from __future__ import annotations

import json
import os
import subprocess

GRACE = 6 * 3600        # an export made up to six hours after a window began still counts as its starting point


def _git(repo: str, *args: str, timeout: int = 120) -> str | None:
    """What git prints, or None if it fails. Read as UTF-8 whatever the locale: the files are UTF-8."""
    try:
        r = subprocess.run(["git", "-C", repo, *args], capture_output=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None


def repo_of(path: str) -> tuple[str | None, str | None]:
    """(top of the git checkout, the path inside it) for a file or folder whose whole history is at hand;
    (None, None) outside a checkout or in a shallow one."""
    full = os.path.realpath(path)
    start = full if os.path.isdir(full) else os.path.dirname(full)
    top = (_git(start, "rev-parse", "--show-toplevel") or "").strip()
    if not top:
        return None, None
    if (_git(top, "rev-parse", "--is-shallow-repository") or "").strip() != "false":
        return None, None
    rel = os.path.relpath(full, os.path.realpath(top))
    if rel.startswith(".."):
        return None, None
    return top, rel.replace(os.sep, "/")


def commits(top: str, rel: str) -> list[tuple[int, str]]:
    """[(commit time, hash)] of the commits that changed a path, newest first."""
    rows = []
    for line in (_git(top, "log", "--format=%ct %H", "--", rel) or "").splitlines():
        when, _, rev = line.partition(" ")
        if when.isdigit() and rev:
            rows.append((int(when), rev))
    return rows


def people_at(top: str, rev: str, rel: str) -> set | None:
    """The ids of everyone in the bundle as it was committed in `rev`."""
    raw = _git(top, "show", f"{rev}:{rel}")
    if raw is None:
        return None
    try:
        people = json.loads(raw).get("people") or {}
        return set(people) if isinstance(people, dict) else {p.get("id") for p in people}
    except (ValueError, AttributeError, TypeError):
        return None


def added_since(current_ids, ref: float, days: list, snapshots: list, load) -> dict:
    """{window in days: how many of today's people were not yet on the site when the window began}.

    snapshots is [(time, key)] newest first and load(key) gives the ids of that export. The starting point of a
    window is the last export made before it began (or within GRACE after, so that two nightly runs a few seconds
    apart count as a day apart). None where the history does not reach back that far: a count from a later
    starting point would say less than its label. Someone taken off the site since is not counted."""
    out, seen = {}, {}
    current = set(current_ids)
    for d in days:
        start = ref - d * 86400 + GRACE
        key = next((k for t, k in snapshots if t <= start), None)
        if key is None:
            out[d] = None
            continue
        if key not in seen:
            seen[key] = load(key)
        out[d] = None if seen[key] is None else len(current - seen[key])
    return out


def added_since_start(current_ids, snapshots: list, load) -> int | None:
    """How many of today's people were not in the first export there is."""
    if not snapshots:
        return None
    first = load(snapshots[-1][1])
    return None if first is None else len(set(current_ids) - first)


def _cards(raw: str | None) -> dict | None:
    if raw is None:
        return None
    try:
        return {str(it.get("id")): it for it in json.loads(raw).get("items") or [] if isinstance(it, dict)}
    except (ValueError, AttributeError):
        return None


def _blobs(top: str, names: list) -> dict:
    """{name: text, or None if there is no such file} for many "commit:path" names, read in one git process."""
    if not names:
        return {}
    try:
        r = subprocess.run(["git", "-C", top, "cat-file", "--batch"], input=("\n".join(names) + "\n").encode(),
                           capture_output=True, timeout=300)
    except (OSError, subprocess.SubprocessError):
        return {}
    if r.returncode != 0:
        return {}
    out, data, i = {}, r.stdout, 0
    for name in names:
        j = data.find(b"\n", i)
        if j < 0:
            break
        head = data[i:j].split()
        i = j + 1
        if len(head) == 3 and head[2].isdigit():                 # "<hash> <type> <size>", then the content
            size = int(head[2])
            out[name] = data[i:i + size].decode("utf-8", "replace") if head[1] == b"blob" else None
            i += size + 1
        else:                                                     # "<name> missing"
            out[name] = None
    return out


def card_dates(board_path: str) -> dict:
    """{card id: ISO time of the last commit that changed that card's own entry in board.json}.

    Each commit that touched the file is compared with the one before it, card by card, so a commit that edits
    R35 moves R35 and nothing else, and reordering the file or changing its spacing moves nothing."""
    top, rel = repo_of(board_path)
    if not top:
        return {}
    try:
        with open(board_path, encoding="utf-8") as f:
            wanted = set(_cards(f.read()) or {})
    except OSError:
        wanted = set()
    log = [line.partition(" ")[::2] for line in (_git(top, "log", "--format=%H %aI", "--", rel) or "").splitlines()]
    out = {}
    for at in range(0, len(log), 40):                             # newest first, forty commits at a time
        part = log[at:at + 40]
        got = _blobs(top, [n for rev, _when in part for n in (f"{rev}:{rel}", f"{rev}^:{rel}")])
        for rev, when in part:
            new = _cards(got.get(f"{rev}:{rel}"))
            if new is None:
                continue
            old = _cards(got.get(f"{rev}^:{rel}")) or {}
            for cid, card in new.items():
                if cid not in out and old.get(cid) != card:
                    out[cid] = when
        if wanted and wanted <= set(out):
            break
    return out


def last_commit(path: str) -> str | None:
    """ISO time of the last commit that changed a file or anything under a folder."""
    top, rel = repo_of(path)
    if not top:
        return None
    return (_git(top, "log", "-1", "--format=%aI", "--", rel) or "").strip() or None
