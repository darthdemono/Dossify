import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

from dossify import journal, ledger, unified, workflow
from dossify.config import load_config
from dossify.providers import provider_manifest
from dossify.sources import registry, takeout, chat_exports, meta


def config_for(tmp_path: Path, blocks: str):
    (tmp_path / "Journal").mkdir(exist_ok=True)
    (tmp_path / "dossify.toml").write_text(
        'output_dir = "Journal"\ntimezone = "UTC"\n[journal]\ncache_dir = "cache"\n' + blocks)
    return load_config(tmp_path / "dossify.toml")


def make_repo(path: Path) -> None:
    path.mkdir(parents=True)
    env = {**os.environ, "GIT_AUTHOR_NAME": "Test Person", "GIT_AUTHOR_EMAIL": "t@example.test",
           "GIT_COMMITTER_NAME": "Test Person", "GIT_COMMITTER_EMAIL": "t@example.test"}
    subprocess.run(["git", "init", "-q", str(path)], check=True, env=env)
    (path / "a.txt").write_text("x")
    subprocess.run(["git", "-C", str(path), "add", "."], check=True, env=env)
    subprocess.run(["git", "-C", str(path), "commit", "-q", "-m", "first change"], check=True, env=env)


def test_a_source_runs_only_when_it_has_a_provider_block(tmp_path: Path) -> None:
    make_repo(tmp_path / "code" / "proj")
    off = config_for(tmp_path, "")
    journal.configure(off)
    facts, outcomes, _ = unified.collect(off, journal, [])
    assert facts == [] and outcomes == []
    on = config_for(tmp_path, f'[providers.git]\nroots = ["{tmp_path / "code"}"]\n')
    journal.configure(on)
    facts, outcomes, _ = unified.collect(on, journal, [])
    assert [o.name for o in outcomes] == ["git"] and "proj" in facts[0].text and "first change" in facts[0].text
    disabled = config_for(tmp_path, f'[providers.git]\nenabled = false\nroots = ["{tmp_path / "code"}"]\n')
    assert unified.collect(disabled, journal, [])[0] == []


def test_author_terms_filter_commits(tmp_path: Path) -> None:
    make_repo(tmp_path / "code" / "proj")
    config = config_for(tmp_path, f'[providers.git]\nroots = ["{tmp_path / "code"}"]\nauthor_terms = ["somebody else"]\n')
    journal.configure(config)
    assert unified.collect(config, journal, [])[0] == []


def test_end_to_end_bank_statement_through_a_provider_block(tmp_path: Path, monkeypatch) -> None:
    statements = tmp_path / "statements"
    statements.mkdir()
    (statements / "a.csv").write_text("Date,Amount,Currency,Description\n2026-02-03,-1500,EUR,SHOP ONE\n")
    config = config_for(tmp_path, f'[providers.bank_statements]\nsources = ["{statements}"]\n'
                                  '[providers.bank_statements.names]\n"SHOP ONE" = "Shop One"\n')
    workflow.run(config, apply=True)
    month = (tmp_path / "Journal" / "2026-02.md").read_text()
    assert "Paid 1,500 EUR to Shop One" in month
    assert ledger.latest(workflow.ledger_root(config)).manifest["adapters"][0]["name"] == "bank_statements"


def test_cache_key_changes_with_the_provider_options(tmp_path: Path) -> None:
    config = config_for(tmp_path, "")
    journal.configure(config)
    data = tmp_path / "x.json"
    data.write_text("[]")
    journal.CACHE_SALT = "one"
    assert journal.cached("t", [str(data)], lambda paths: [journal.Fact("2026-01-01", None, "first", "t")])[0].text == "first"
    assert journal.cached("t", [str(data)], lambda paths: [journal.Fact("2026-01-01", None, "second", "t")])[0].text == "first"
    journal.CACHE_SALT = "two"
    assert journal.cached("t", [str(data)], lambda paths: [journal.Fact("2026-01-01", None, "second", "t")])[0].text == "second"


def test_instagram_and_facebook_exports_are_found_by_marker_inside_the_named_folder(tmp_path: Path) -> None:
    root = tmp_path / "exports"
    (root / "ig-download" / "your_instagram_activity").mkdir(parents=True)
    (root / "fb-download" / "your_facebook_activity").mkdir(parents=True)
    meta._O = {"export": [str(root)]}
    assert meta.meta_root("instagram") == str(root / "ig-download")
    assert meta.meta_root("facebook") == str(root / "fb-download")
    meta._O = {"export": [str(root / "ig-download")]}
    assert meta.meta_root("instagram") == str(root / "ig-download")
    meta._O = {"export": [str(tmp_path / "missing")]}
    assert meta.meta_root("instagram") is None
    meta._O = {}
    assert meta.meta_root("instagram") is None


def test_takeout_accepts_one_account_or_a_folder_of_accounts(tmp_path: Path) -> None:
    one = tmp_path / "one"
    (one / "Takeout").mkdir(parents=True)
    many = tmp_path / "many"
    for name in ("alice", "bob"):
        (many / name / "Takeout").mkdir(parents=True)
    takeout._O = {"export": [str(one)]}
    assert [label for label, _ in takeout.takeout_accounts()] == ["one"]
    takeout._O = {"export": [str(many)]}
    assert [label for label, _ in takeout.takeout_accounts()] == ["alice", "bob"]
    takeout._O = {"export": [str(many), str(tmp_path / "absent")]}
    assert len(takeout.takeout_accounts()) == 2


def test_chat_exports_use_the_named_folder_directly(tmp_path: Path) -> None:
    (tmp_path / "discord").mkdir()
    chat_exports._O = {"export": str(tmp_path / "discord")}
    assert chat_exports.export_dirs("discord") == [str(tmp_path / "discord")]
    chat_exports._O = {"export": str(tmp_path / "nope")}
    assert chat_exports.export_dirs("discord") == []


def test_timezone_history_picks_the_zone_that_applied(tmp_path: Path) -> None:
    (tmp_path / "Journal").mkdir(exist_ok=True)
    (tmp_path / "dossify.toml").write_text(
        'output_dir = "Journal"\ntimezone = "Europe/Budapest"\n[[timezone_history]]\n'
        'until = "2025-08-31T00:00:00+00:00"\nzone = "Asia/Dhaka"\n')
    journal.configure(load_config(tmp_path / "dossify.toml"))
    assert journal.local_of(datetime(2025, 8, 30, 20, 0, tzinfo=UTC)) == ("2025-08-31", "02:00")   # Dhaka, UTC+6
    assert journal.local_of(datetime(2025, 9, 1, 20, 0, tzinfo=UTC)) == ("2025-09-01", "22:00")    # Budapest, UTC+2


def test_secret_comes_from_the_environment_or_a_command_never_the_file(monkeypatch) -> None:
    monkeypatch.setenv("DOSSIFY_TEST_KEY", " from-env ")
    assert journal.secret({"api_key_env": "DOSSIFY_TEST_KEY"}) == "from-env"
    assert journal.secret({"api_key_env": "UNSET_VAR_XYZ"}) is None
    assert journal.secret({"api_key_command": ["printf", "from-command"]}) == "from-command"
    assert journal.secret({"url_command": ["printf", "u"]}, "url") == "u"
    assert journal.secret({"api_key": "plain text in the file"}) is None
    assert journal.secret({"api_key_command": ["definitely-not-a-command-xyz"]}) is None
    # Bug: the output of a failing command was used as the credential.
    assert journal.secret({"api_key_command": ["sh", "-c", "echo vault is locked; exit 7"]}) is None


def test_the_retired_rules_file_names_where_to_look(tmp_path: Path) -> None:
    (tmp_path / "dossify.toml").write_text('output_dir = "J"\n[journal]\nrules_file = "Journal Rules.json"\n')
    with pytest.raises(ValueError, match="docs/MIGRATING.md"):
        load_config(tmp_path / "dossify.toml")


def test_every_bundled_reader_is_listed_documented_and_tiered() -> None:
    listed = {p["name"] for p in provider_manifest()}
    readers = set(registry.readers())
    assert readers <= listed, f"readers missing from the provider list: {sorted(readers - listed)}"
    assert set(registry.tiers().values()) == {"core", "optional"}
    for name, (module, _fn) in registry.readers().items():
        assert module.__doc__
        assert name in module.READERS and module.LABELS


def test_providers_doc_matches_the_source_modules() -> None:
    doc = (Path(__file__).parent.parent / "docs" / "PROVIDERS.md").read_text(encoding="utf-8")
    from dossify.providers import typed_options_markdown

    assert registry.options_markdown() in doc and typed_options_markdown() in doc


def test_example_config_loads_and_every_active_block_is_a_known_provider() -> None:
    example = Path(__file__).parent.parent / "dossify.example.toml"
    config = load_config(example)
    known = {p["name"] for p in provider_manifest()} | set()
    assert set(config.providers) <= known
    assert config.output.profile == "journal" and config.privacy.preset == "balanced"


def test_durations_and_clock_times_are_different_helpers() -> None:
    # They once shared a name, so a 34 minute call rendered as the time of day "06:34".
    assert journal._dur(5) == "0 min" and journal._dur(34 * 60) == "34 min" and journal._dur(3700) == "1 h 02 min"
    journal.TZ_DEFAULT = __import__("zoneinfo").ZoneInfo("UTC")
    journal.TZ_HISTORY = []
    assert journal._clock(3600 * 5 + 60) == "05:01"


def test_a_lone_number_under_a_pdf_line_is_the_original_charge_only_when_asked(tmp_path: Path) -> None:
    from dossify import bank_statements as bank

    text = "Opening Balance 1,000.00\n05-Mar-2026   PRCR/SHOP   100.00   900.00\n              260.00\n"
    plain = bank.parse_pdf_text(text, bank.Source(tmp_path, "BDT", True, ("PRCR",)))
    assert plain[0].charged is None
    asked = bank.parse_pdf_text(text, bank.Source(tmp_path, "BDT", True, ("PRCR",), "HUF"))
    assert asked[0].charged == 260.0
    assert bank.describe(asked[0], lambda s: "Shop") == "Paid 100 BDT at Shop (260 HUF as charged)"


def test_pinned_lines_survive_exactly_as_written(tmp_path: Path) -> None:
    from dossify.sources import pinned

    (tmp_path / "keep.csv").write_text("date,time,text\n2026-09-06,14:17,Kept line\n2026-09-07,,No clock\nbad,12:00,Skipped\n2026-09-08,12:00,\n")
    pinned._O = {"files": str(tmp_path)}
    assert [(f.date, f.time, f.text) for f in pinned.a_pinned()] == [
        ("2026-09-06", "14:17", "Kept line"), ("2026-09-07", None, "No clock")]
    pinned._O = {}
    assert pinned.a_pinned() == []


def test_remembered_keeps_what_a_forgetful_source_dropped_and_newest_wins(tmp_path: Path) -> None:
    config = config_for(tmp_path, "")
    journal.configure(config)
    key = lambda f: (f.date, f.time, f.text.rsplit(" (", 1)[0])
    first = [journal.Fact("2026-01-01", "10:00", "Session A (10 messages)", "x"),
             journal.Fact("2026-01-02", "11:00", "Session B (5 messages)", "x")]
    assert len(journal.remembered("t", first, key)) == 2
    later = [journal.Fact("2026-01-01", "10:00", "Session A (40 messages)", "x")]      # B was deleted, A grew
    merged = journal.remembered("t", later, key)
    assert [f.text for f in merged] == ["Session A (40 messages)", "Session B (5 messages)"]


def test_the_elte_timetable_memory_round_trips(tmp_path: Path) -> None:
    from dossify.integrations import elteportal as elte

    config = config_for(tmp_path, "")
    journal.configure(config)
    memory = elte._timetable_memory()
    assert memory.load() == []
    facts = elte.timetable("BEGIN:VEVENT\nDTSTART:20260310T080000Z\nSUMMARY:Lecture\nEND:VEVENT\n", "2026-10-07", "x", journal.TZ_DEFAULT)
    memory.save(facts)
    memory.save([])
    assert [f.display for f in elte._timetable_memory().load()] == ["Scheduled: Lecture"]


@pytest.mark.parametrize("name", sorted(registry.readers()))
def test_every_reader_runs_without_a_name_or_import_error(name: str, tmp_path: Path, monkeypatch) -> None:
    """A moved or cleaned-up module must not reference a name it no longer has."""
    config = config_for(tmp_path, "")
    journal.configure(config)
    monkeypatch.setattr(journal, "OS_LOG_DIR", str(tmp_path))
    module, reader = registry.readers()[name]
    module._O = {"projects_dir": str(tmp_path), "file": str(tmp_path / "none"), "profiles": str(tmp_path),
                 "remember": False, "dir": str(tmp_path / "none")}
    try:
        reader()
    except (NameError, AttributeError, ImportError, TypeError) as exc:
        pytest.fail(f"{name} is broken: {type(exc).__name__}: {exc}")


def test_relative_paths_in_a_provider_block_resolve_against_the_config_folder(tmp_path: Path) -> None:
    config = config_for(tmp_path, "")
    journal.configure(config)
    assert journal.listify("data/x.csv") == [str(tmp_path.resolve() / "data" / "x.csv")]
    assert journal.listify(["/abs/y", "~"])[0] == "/abs/y" and journal.listify(None) == []


def test_bank_contact_match_is_exact(tmp_path):
    from dossify.sources import banks
    banks._CONTACTS = {"Ann Example"}
    try:
        assert banks.contact_name("Ann Example") == "Ann Example"
        assert banks.contact_name("ANN EXA") is None
        assert banks.contact_name("Ann") is None
    finally:
        banks._CONTACTS = None
