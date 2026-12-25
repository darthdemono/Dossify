import sqlite3

from dossify import journal
from dossify.sources import medialedger


def test_watches_and_listens_become_facts(tmp_path, monkeypatch) -> None:
    db = tmp_path / "ml.sqlite3"
    con = sqlite3.connect(db)
    con.executescript("""
        create table users_user(id integer, username text);
        create table catalog_work(id integer, kind text, title text);
        create table catalog_edition(id integer, work_id integer);
        create table catalog_part(id integer, work_id integer, edition_id integer, number integer);
        create table ledger_experience(user_id integer, work_id integer, edition_id integer, part_id integer,
            started_at text, ended_at text, revoked_at text, superseded_by_id integer);
        create table listens_listen(user_id integer, listened_at text, artist text, track text, release text,
            deleted_at text);
        insert into users_user values (1, 'me');
        insert into catalog_work values (1, 'movie', 'Heat'), (2, 'anime', 'Bleach');
        insert into catalog_part values (7, 2, null, 3);
        insert into ledger_experience values (1, 1, null, null, null, '2026-01-02 10:00:00', null, null),
            (1, null, null, 7, null, '2026-01-02 11:00:00', null, null);
        insert into listens_listen values (1, '2026-01-02 12:00:00', 'A', 'x', 'R', null),
            (1, '2026-01-02 12:03:00', 'A', 'y', 'R', null);
    """)
    con.commit()
    con.close()
    monkeypatch.setattr(journal, "TZ_DEFAULT", __import__("zoneinfo").ZoneInfo("UTC"))
    monkeypatch.setattr(journal, "TZ_HISTORY", [])
    monkeypatch.setattr(medialedger, "_O", {"db": str(db), "user": "me"})
    texts = [f.text for f in medialedger.a_medialedger()]
    assert texts == ["Watched Heat", "Watched Bleach, part 3",
                     "Tracks scrobbled:\n    - 12:00 - 2 tracks from R by A"]
