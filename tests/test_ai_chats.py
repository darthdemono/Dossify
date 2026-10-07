import json
from pathlib import Path

from dossify import journal
from dossify.config import load_config
from dossify.sources import ai_chats


def setup_journal(tmp_path: Path) -> None:
    (tmp_path / "Journal").mkdir(exist_ok=True)
    (tmp_path / "dossify.toml").write_text('output_dir = "Journal"\ntimezone = "UTC"\n[journal]\ncache_dir = "cache"\n')
    journal.configure(load_config(tmp_path / "dossify.toml"))


def write(path: Path, data) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


CLAUDE_STYLE = [{"uuid": "c1", "name": "Plan a trip", "chat_messages": [
    {"sender": "human", "created_at": "2026-03-05T20:24:24.290156Z", "text": "secret words"},
    {"sender": "assistant", "created_at": "2026-03-05T20:24:30Z", "text": "reply"},
    {"sender": "human", "created_at": "2026-03-05T20:30:00Z", "text": "more"}]}]
MAPPING_STYLE = [{"id": "d1", "title": "Fix a bug", "mapping": {
    "root": {"message": None},
    "1": {"message": {"inserted_at": "2025-01-28T00:23:05.460000+08:00", "fragments": [{"type": "REQUEST", "content": "q"}]}},
    "2": {"message": {"inserted_at": "2025-01-28T00:24:00+08:00", "fragments": [{"type": "RESPONSE", "content": "a"}]}}}}]
ENTRIES_STYLE = {"conversations": [{"context_uuid": "p1", "context_title": "Search", "entries": [
    {"query": "q1", "created_at": "2026-06-02T20:33:42.549590Z"}, {"query": "q2", "created_at": "2026-06-02T21:00:00Z"}]}]}


def run(tmp_path: Path, entries, **extra):
    setup_journal(tmp_path)
    ai_chats._O = {"export": entries, **extra}
    return ai_chats.a_ai_chats()


def test_three_layouts_are_counted_by_the_messages_you_sent(tmp_path: Path) -> None:
    write(tmp_path / "x" / "claude" / "conversations.json", CLAUDE_STYLE)
    write(tmp_path / "x" / "deep" / "conversations.json", MAPPING_STYLE)
    write(tmp_path / "x" / "pplx" / "conversations-2026.json", ENTRIES_STYLE)
    facts = run(tmp_path, [{"path": str(tmp_path / "x" / "claude"), "label": "Claude"},
                           {"path": str(tmp_path / "x" / "deep"), "label": "DeepSeek"},
                           {"path": str(tmp_path / "x" / "pplx"), "label": "Perplexity"}])
    assert {f.date: f.text for f in facts} == {
        "2026-03-05": "AI chats: Claude (2 messages, 1 conversation)",
        "2025-01-27": "AI chats: DeepSeek (1 message, 1 conversation)",       # 00:23 at +08:00 is the 27th in UTC
        "2026-06-02": "AI chats: Perplexity (2 messages, 1 conversation)"}


def test_message_text_and_titles_never_appear_unless_titles_is_on(tmp_path: Path) -> None:
    write(tmp_path / "c" / "conversations.json", CLAUDE_STYLE)
    plain = run(tmp_path, [{"path": str(tmp_path / "c"), "label": "Claude"}])
    assert "secret words" not in plain[0].text and "Plan a trip" not in plain[0].text
    titled = run(tmp_path, [{"path": str(tmp_path / "c"), "label": "Claude"}], titles=True)
    assert "Plan a trip" in titled[0].text and "secret words" not in titled[0].text


def test_overlapping_exports_count_each_message_once_and_labels_merge(tmp_path: Path) -> None:
    write(tmp_path / "a" / "conversations.json", CLAUDE_STYLE)
    write(tmp_path / "b" / "conversations-newer.json", CLAUDE_STYLE)
    facts = run(tmp_path, [{"path": str(tmp_path / "a"), "label": "Claude"}, {"path": str(tmp_path / "b"), "label": "Claude"}])
    assert [f.text for f in facts] == ["AI chats: Claude (2 messages, 1 conversation)"]


def test_a_missing_folder_or_odd_file_is_skipped(tmp_path: Path) -> None:
    write(tmp_path / "odd" / "conversations.json", {"unexpected": True})
    assert run(tmp_path, [str(tmp_path / "nope"), str(tmp_path / "odd")]) == []
    ai_chats._O = {}
    assert ai_chats.a_ai_chats() == []
