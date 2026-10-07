"""Conversations with AI assistants, from the data download each service lets you request.

Point it at the unzipped download of each assistant.  Three layouts are understood, found by shape and
not by name: a list of conversations holding `chat_messages` with a `sender`; a list holding a `mapping`
of messages built from `fragments` (a fragment of type REQUEST is your message); and a `conversations`
object whose `entries` each carry a `query`.  The journal gets one line per day and assistant: how many
messages you sent and in how many conversations.  Your words are never written; conversation titles only
appear with `titles = true`.  An export taken twice, or two exports of the same assistant, count once.

Options: export (a list; each a folder, or a table with path and label), titles (default false).
"""

import glob
import hashlib
import json
import os
from collections import defaultdict
from datetime import datetime

from dossify import journal as J
from dossify.journal import Fact, local_of, plural

TIER = "core"
_O: dict = {}   # this provider's options, set by the registry before each read

SEP = "\x1f"


def _when(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def conversations(data):
    """Yield (conversation id, title, [timestamps of the messages you sent]) for any supported layout."""
    if isinstance(data, dict) and isinstance(data.get("conversations"), list):
        for c in data["conversations"]:
            stamps = [e.get("created_at") for e in c.get("entries") or [] if isinstance(e, dict)]
            yield str(c.get("context_uuid") or c.get("uuid") or ""), str(c.get("context_title") or ""), stamps
        return
    for c in data if isinstance(data, list) else []:
        if not isinstance(c, dict):
            continue
        if isinstance(c.get("chat_messages"), list):
            stamps = [m.get("created_at") for m in c["chat_messages"] if isinstance(m, dict) and m.get("sender") == "human"]
            yield str(c.get("uuid") or ""), str(c.get("name") or ""), stamps
        elif isinstance(c.get("mapping"), dict):
            stamps = []
            for node in c["mapping"].values():
                message = (node or {}).get("message") or {}
                if any(f.get("type") == "REQUEST" for f in message.get("fragments") or [] if isinstance(f, dict)):
                    stamps.append(message.get("inserted_at"))
            yield str(c.get("id") or ""), str(c.get("title") or ""), stamps


def _build(path, label):
    """One raw fact per message you sent: date, clock, then label, conversation and title."""
    data = J.jload(path)
    out = []
    for cid, title, stamps in conversations(data):
        for stamp in stamps:
            moment = _when(stamp)
            if moment is None:
                continue
            day, clock = local_of(moment)
            out.append(Fact(day, clock, SEP.join((label, cid, title)), "ai_chats_raw"))
    return out


def _entries():
    for item in J.listify(_O.get("export")):
        if isinstance(item, dict):
            yield os.path.expanduser(str(item.get("path") or "")), str(item.get("label") or "")
        else:
            yield item, ""


def a_ai_chats():
    raw = set()
    for folder, label in _entries():
        label = label or os.path.basename(folder.rstrip("/")).title() or "AI"
        found = set(glob.glob(os.path.join(folder, "**", "conversations*.json"), recursive=True))
        for path in sorted(found):
            tag = "aichats-" + hashlib.sha1(("%s|%s" % (path, label)).encode()).hexdigest()[:12]
            raw.update(J.cached(tag, [path], lambda paths, p=path, l=label: _build(p, l)))
    by_day = defaultdict(lambda: defaultdict(lambda: [0, defaultdict(list)]))
    for f in sorted(raw):
        label, cid, title = f.text.split(SEP, 2)
        bucket = by_day[f.date][label]
        bucket[0] += 1
        bucket[1][cid].append((f.time or "", title))
    show_titles = bool(_O.get("titles"))
    out = []
    for date, labels in sorted(by_day.items()):
        parts = ["%s (%s, %s)" % (label, plural(n, "message"), plural(len(convs), "conversation"))
                 for label, (n, convs) in sorted(labels.items())]
        head = "AI chats: " + ", ".join(parts)
        if show_titles:
            lines = ["%s · %s%s" % (min(t for t, _ in rows), min(ttl for _, ttl in rows) or "untitled", " (%s)" % label)
                     for label, (_n, convs) in sorted(labels.items()) for rows in convs.values()]
            out.append(J.nest(date, head, sorted(lines), "ai_chats") or Fact(date, None, head, "ai_chats"))
        else:
            out.append(Fact(date, None, head, "ai_chats"))
    return out


READERS = {"ai_chats": a_ai_chats}
LABELS = {"ai_chats": "Messages sent to AI assistants, read from their data downloads."}
