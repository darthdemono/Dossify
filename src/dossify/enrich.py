"""Enrich People.json from friend lists: a username and a display name seen together on one site.

A list says "on Instagram, @handle is shown as Display Name".  If either half already belongs to exactly
one person in People.json, the other half is added to that person.  Nothing else happens:

* matching is exact, character for character: no case folding, no Unicode normalisation, never fuzzy;
* a username or name that points at two people, or at two different people from the same entry, is
  reported and left alone;
* nobody is created, nothing is removed, and an entry that matches nobody is only counted;
* a person can rule things out with ``not_instagram_usernames``, ``not_instagram_names``,
  ``not_facebook_usernames`` or ``not_facebook_names``; those are never added, and the report says so;
* only the flat name and username lists are written; no paired (handle, display) records are made.

Lists understood: the Instagram relationships export (``relationships_followers`` and
``relationships_following``), the Facebook friends export (``friends_v2``), or any list of
``{"name", "username"}`` rows with ``--site``.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

SITES = {
    "instagram": ("instagram_names", "instagram_usernames"),
    "facebook": ("facebook_names", "facebook_usernames"),
}


@dataclass(frozen=True)
class Entry:
    site: str
    name: str
    username: str
    source: str


@dataclass
class Report:
    entries: int = 0
    names_added: list[tuple[str, str, str]] = field(default_factory=list)       # person, site, name
    usernames_added: list[tuple[str, str, str]] = field(default_factory=list)   # person, site, username
    pairs_added: list[tuple[str, str, str]] = field(default_factory=list)       # person, handle, display
    weak: list[tuple[str, str, str, str]] = field(default_factory=list)         # added on a one-word display name
    refused: list[str] = field(default_factory=list)          # matched, but People.json says it is not theirs
    conflicts: list[str] = field(default_factory=list)
    ambiguous: list[str] = field(default_factory=list)
    unmatched: int = 0

    @property
    def changed(self) -> bool:
        return bool(self.names_added or self.usernames_added or self.pairs_added)


def load_entries(path: Path, site: str | None = None) -> list[Entry]:
    data = json.loads(path.read_text(encoding="utf-8"))
    rows: list[tuple[str, dict]] = []
    if isinstance(data, dict) and ("relationships_followers" in data or "relationships_following" in data):
        for key in ("relationships_followers", "relationships_following"):
            rows += [("instagram", r) for r in data.get(key) or []]
    elif isinstance(data, dict) and "friends_v2" in data:
        rows += [("facebook", r) for r in data["friends_v2"]]
    elif isinstance(data, list):
        if site not in SITES:
            raise ValueError(f"{path.name} is a plain list; say which site with --site instagram|facebook")
        rows += [(site, r) for r in data]
    else:
        raise ValueError(f"{path.name} is not a friend list Dossify recognises")
    out, seen = [], set()
    for kind, row in rows:
        if site and kind != site:
            raise ValueError(f"{path.name} holds {kind} data but --site says {site}")
        if not isinstance(row, dict):
            continue
        username, name = str(row.get("username") or "").strip(), str(row.get("name") or "").strip()
        if username and (kind, username) not in seen:
            seen.add((kind, username))
            out.append(Entry(kind, name, username, path.name))
    return out


def _norm(value: str) -> str:
    """Exact: the string as written.  No case folding, no Unicode normalisation, no trimming, no fuzziness."""
    return value


def _add(values: list[str], value: str) -> bool:
    if value and _norm(value) not in {_norm(v) for v in values if v}:
        values.append(value)
        return True
    return False


def enrich(people: dict[str, dict], entries: list[Entry]) -> tuple[dict[str, dict], Report]:
    """Return an enriched copy of ``people`` and what was done.  ``people`` itself is not touched."""
    people = json.loads(json.dumps(people))
    report = Report(entries=len(entries))
    everyone: dict[str, set[str]] = defaultdict(set)      # any name any person is known by, on any site
    for person, record in people.items():
        everyone[_norm(person)].add(person)
        for key in ("instagram_names", "facebook_names", "nextcloud_names"):
            for name in record.get(key) or []:
                if name:
                    everyone[_norm(name)].add(person)
        for pair in record.get("instagram") or []:
            if pair.get("display"):
                everyone[_norm(pair["display"])].add(person)
    for site, (names_key, users_key) in SITES.items():
        user_index: dict[str, set[str]] = defaultdict(set)
        name_index: dict[str, set[str]] = defaultdict(set)

        def index(person: str, record: dict) -> None:
            for username in record.get(users_key) or []:
                user_index[_norm(username)].add(person)
            for name in record.get(names_key) or []:
                if name:
                    name_index[_norm(name)].add(person)
            if site == "instagram":
                for pair in record.get("instagram") or []:
                    if pair.get("handle"):
                        user_index[_norm(pair["handle"])].add(person)
                    if pair.get("display"):
                        name_index[_norm(pair["display"])].add(person)

        for person, record in people.items():
            index(person, record)
        seen_pairs: dict[str, list[tuple[str, str]]] = {}      # person -> (username, display) seen together
        # Matching always uses People.json as it was when the run began, so the result does not depend on
        # the order of the list.  A later run sees the enriched file and may follow one more step.
        for entry in (e for e in entries if e.site == site):
            users = user_index.get(_norm(entry.username), set())
            named = name_index.get(_norm(entry.name), set()) if entry.name else set()
            label = f"{site} @{entry.username} ({entry.name or 'no display name'})"
            if len(users) > 1:
                report.ambiguous.append(f"{label}: the username belongs to {', '.join(sorted(users))}")
            elif len(users) == 1:
                (person,) = users
                rivals = (named | (everyone.get(_norm(entry.name), set()) if entry.name else set())) - {person}
                if rivals:
                    report.conflicts.append(
                        f"{label}: the username is {person}'s but the display name is {', '.join(sorted(rivals))}'s")
                    continue
                record = people[person]
                if entry.name and entry.name in (record.get("not_" + names_key) or []):
                    report.refused.append(f"{label}: {person} is recorded as not using the display name `{entry.name}`")
                elif entry.name and _norm(entry.name) != _norm(entry.username) and _add(record.setdefault(names_key, []), entry.name):
                    report.names_added.append((person, site, entry.name))
                if entry.name:
                    seen_pairs.setdefault(person, []).append((entry.username, entry.name))
            elif len(named) > 1:
                report.ambiguous.append(f"{label}: the display name belongs to {', '.join(sorted(named))}")
            elif len(named) == 1:
                (person,) = named
                if entry.username in (people[person].get("not_" + users_key) or []):
                    report.refused.append(f"{label}: {person} is recorded as not owning `@{entry.username}`")
                elif _add(people[person].setdefault(users_key, []), entry.username):
                    report.usernames_added.append((person, site, entry.username))
                    if len(entry.name.split()) < 2:
                        report.weak.append((person, site, entry.username, entry.name))
                    seen_pairs.setdefault(person, []).append((entry.username, entry.name))
            else:
                report.unmatched += 1
    return people, report


def report_markdown(report: Report, sources: list[str], applied: bool) -> str:
    lines = ["---", "title: People enrichment report", f"datetime: {__import__('datetime').datetime.now().replace(microsecond=0).isoformat()}",
             "description: SENSITIVE. What a friend-list enrichment of People.json added, and what it refused to guess.",
             "tags:", "  - Contacts", "---", "", "# People enrichment report", "",
             "**SENSITIVE.** Names and account handles of other people.", "",
             f"- Sources: {', '.join(sources)}", f"- Entries read: {report.entries}",
             f"- Written to People.json: {'yes' if applied else 'no (dry run)'}",
             f"- Display names added: {len(report.names_added)}", f"- Usernames added: {len(report.usernames_added)}",
             f"- Account/display pairs added: {len(report.pairs_added)}",
             f"- Refused because People.json rules it out: {len(report.refused)}", f"- Conflicts left alone: {len(report.conflicts)}", f"- Ambiguous, left alone: {len(report.ambiguous)}",
             f"- Entries that matched nobody (nobody is created): {report.unmatched}", ""]
    for title, rows in (("Display names added", [f"{p}: {s} `{n}`" for p, s, n in report.names_added]),
                        ("Usernames added (matched by display name)", [f"{p}: {s} `@{u}`" for p, s, u in report.usernames_added]),
                        ("Check these: added on a one-word display name",
                         [f"{p}: {s} `@{u}` because the display name is `{n}`" for p, s, u, n in report.weak]),
                        ("Pairs added", [f"{p}: `@{h}` is shown as `{d}`" for p, h, d in report.pairs_added]),
                        ("Refused: People.json says it is not theirs", report.refused),
                        ("Conflicts", report.conflicts), ("Ambiguous", report.ambiguous)):
        if rows:
            lines += [f"## {title}", ""] + [f"- {row}" for row in rows] + [""]
    return "\n".join(lines).rstrip() + "\n"
