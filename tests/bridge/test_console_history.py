"""Tests for ConsoleHistory: what a client is handed."""

from yade_mcp_bridge.console.history import ConsoleHistory


def _inputs(result):
    return [e["input"] for e in result["entries"]]


class TestConsume:
    def test_returns_new_entries_once(self):
        history = ConsoleHistory()
        history.add("a = 1")
        history.add("a + 1", result=2)

        assert _inputs(history.consume()) == ["a = 1", "a + 1"]
        assert _inputs(history.consume()) == []

    def test_keeps_entries_until_a_client_asks(self):
        # A client that was away gets what it missed: the cursor moves only in consume().
        history = ConsoleHistory()
        history.add("a = 1")
        assert _inputs(history.consume()) == ["a = 1"]

        history.add("b = 2")
        history.add("c = 3")
        assert _inputs(history.consume()) == ["b = 2", "c = 3"]

    def test_keeps_the_newest_entries_over_the_limit(self):
        history = ConsoleHistory(maxEntries=3)
        for i in range(5):
            history.add(f"a = {i}")

        assert _inputs(history.consume()) == ["a = 2", "a = 3", "a = 4"]

    def test_limit_keeps_the_newest_and_drops_the_rest(self):
        history = ConsoleHistory()
        for i in range(5):
            history.add(f"a = {i}")

        assert _inputs(history.consume(limit=2)) == ["a = 3", "a = 4"]
        assert history.consume() == {"entries": []}


class TestInMemory:
    def test_nothing_is_written_to_the_working_directory(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        history = ConsoleHistory()
        history.add("a = 1")

        assert list(tmp_path.iterdir()) == []

    def test_history_file_of_an_older_bridge_is_ignored(self, tmp_path, monkeypatch):
        # Bridges up to 0.12.4 kept the entries in .yade-mcp/console_history.jsonl.
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".yade-mcp").mkdir()
        (tmp_path / ".yade-mcp" / "console_history.jsonl").write_text('{"id": 7, "input": "exit"}\n', encoding="utf-8")

        history = ConsoleHistory()
        history.add("O.iter", result=0)

        assert _inputs(history.consume()) == ["O.iter"]
