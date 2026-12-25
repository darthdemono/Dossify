"""Watches, plays, reads and listens from a MediaLedger SQLite database.

Options: db, user."""

import os
import sqlite3
from collections import defaultdict

from dossify import journal as J
from dossify.journal import Fact

TIER = "optional"

_O: dict = {}   # this provider's options, set by the registry before each read

VERBS = {"game": "Played", "boardgame": "Played", "manga": "Read", "book": "Read", "comic": "Read",
         "music": "Listened to"}
BULK = 8        # this many records in one minute is an import, not an evening


def _local(stamp):
    """Django stores naive UTC."""
    return J.iso_local(stamp.replace(" ", "T") + "+00:00") if stamp else (None, None)


def _watches(con, user):
    rows = con.execute(
        """select coalesce(x.ended_at, x.started_at), w.kind, w.title, pw.kind, pw.title, p.*
           from ledger_experience x
           join users_user u on u.id = x.user_id
           left join catalog_work w on w.id = x.work_id
           left join catalog_edition e on e.id = x.edition_id
           left join catalog_part p on p.id = x.part_id
           left join catalog_work pw on pw.id = coalesce(p.work_id, e.work_id)
           where x.revoked_at is null and x.superseded_by_id is null and u.username = ? order by 1""", (user,))
    names = [c[0] for c in rows.description]
    buckets = defaultdict(list)
    for row in rows:
        date, time = _local(row[0])
        if not date:                      # an undated record says nothing about a day
            continue
        kind, title = (row[1], row[2]) if row[2] else (row[3], row[4])
        part = dict(zip(names[5:], row[5:]))
        number = part.get("number")
        if number is not None and row[4]:
            title = "%s, part %s" % (title, number)
        if time == "00:00":               # a date without a clock
            time = None
        buckets[(date, time)].append("%s %s" % (VERBS.get(str(kind).lower(), "Watched"), title or "an untitled work"))
    out = []
    for (date, time), items in buckets.items():
        if len(items) >= BULK:
            out.append(Fact(date, time, "MediaLedger: %d titles recorded at once, a bulk import" % len(items),
                            "medialedger"))
        else:
            out.extend(Fact(date, time, text, "medialedger") for text in dict.fromkeys(items))
    return out


def _listens(con, user):
    byday = defaultdict(list)
    for stamp, artist, track, release in con.execute(
            """select l.listened_at, l.artist, l.track, l.release from listens_listen l
               join users_user u on u.id = l.user_id
               where l.deleted_at is null and u.username = ? order by l.listened_at""", (user,)):
        date, time = _local(stamp)
        if date:
            byday[date].append((time, artist, release, track))
    out = []
    for date, items in byday.items():
        runs = []                         # consecutive plays by one artist are one line
        for time, artist, release, track in items:
            if runs and runs[-1][1] == artist:
                runs[-1][2].append(release)
                runs[-1][3].append(track)
            else:
                runs.append((time, artist, [release], [track]))
        lines = []
        for time, artist, releases, tracks in runs:
            who = artist or "unknown artist"
            albums = [a for a in dict.fromkeys(releases) if a]
            if len(tracks) == 1:
                what = "%s by %s" % (tracks[0], who)
            elif len(albums) == 1:
                what = "%d tracks from %s by %s" % (len(tracks), albums[0], who)
            else:
                what = "%d tracks by %s" % (len(tracks), who)
            lines.append("    - %s - %s" % (time, what))
        out.append(Fact(date, None, "Tracks scrobbled:\n" + "\n".join(lines), "medialedger_music"))
    return out


def a_medialedger():
    db = os.path.expanduser(str(_O.get("db") or ""))
    user = str(_O.get("user") or "")
    if not db or not user or not os.path.exists(db):
        return []
    con = sqlite3.connect("file:%s?mode=ro" % db, uri=True)
    try:
        return _watches(con, user) + _listens(con, user)
    finally:
        con.close()


READERS = {"medialedger": a_medialedger}
LABELS = {"medialedger": "Watches, plays and reads recorded in MediaLedger.",
          "medialedger_music": "Listening history recorded in MediaLedger."}
