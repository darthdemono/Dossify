"""Facts you keep by hand: a CSV of dated lines that no export can regenerate.

Some sources forget.  A tool deletes old transcripts, a calendar feed drops last term, an export is lost.
Because generated blocks are rebuilt from sources every run, a line whose source has forgotten it would
vanish from the journal.  Put it here and it stays.  Each row is `date,time,text`; `time` may be empty.
Nothing is read from a source, nothing is guessed, and a row is shown exactly as written.

Options: files (a file, a folder of CSVs, a glob, or a list of them).
"""

import csv
import glob
import os
import re

from dossify import journal as J
from dossify.journal import Fact

TIER = "core"
_O: dict = {}   # this provider's options, set by the registry before each read


def a_pinned():
    found = set()
    for item in J.listify(_O.get("files")):
        if os.path.isdir(item):
            found.update(glob.glob(os.path.join(item, "*.csv")))
        elif any(ch in item for ch in "*?["):
            found.update(glob.glob(item))
        elif os.path.isfile(item):
            found.add(item)
    out = []
    for path in sorted(found):
        try:
            with open(path, encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
        except (OSError, UnicodeError, csv.Error):
            continue
        for row in rows:
            date, text = (row.get("date") or "").strip(), (row.get("text") or "").rstrip()
            clock = (row.get("time") or "").strip()
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date) and text:
                out.append(Fact(date, clock if re.fullmatch(r"\d{2}:\d{2}", clock) else None, text, "pinned"))
    return out


READERS = {"pinned": a_pinned}
LABELS = {"pinned": "Lines kept by hand because their source no longer holds them."}
