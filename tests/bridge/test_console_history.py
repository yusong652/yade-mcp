"""Tests for ConsoleHistory: what a client is handed, and from which process."""

import json

import pytest
from yade_mcp_bridge.console.history import ConsoleHistory


@pytest.fixture
def historyPath(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return str(tmp_path / ".yade-mcp" / "console_history.jsonl")


def _inputs(result):
    return [e["input"] for e in result["entries"]]


class TestConsume:
    def test_returns_new_entries_once(self, historyPath):
        history = ConsoleHistory(path=historyPath)
        history.add("a = 1")
        history.add("a + 1", result=2)

        assert _inputs(history.consume()) == ["a = 1", "a + 1"]
        assert _inputs(history.consume()) == []

    def test_keeps_entries_until_a_client_asks(self, historyPath):
        # A client that was away gets what it missed: the cursor moves only in consume().
        history = ConsoleHistory(path=historyPath)
        history.add("a = 1")
        assert _inputs(history.consume()) == ["a = 1"]

        history.add("b = 2")
        history.add("c = 3")
        assert _inputs(history.consume()) == ["b = 2", "c = 3"]


class TestRestart:
    def test_input_of_the_previous_process_is_not_delivered(self, historyPath):
        old = ConsoleHistory(path=historyPath)
        old.add("O.load('scene.yade')")
        old.add("exit")  # typed after the last tool call: never delivered

        new = ConsoleHistory(path=historyPath)

        assert _inputs(new.consume()) == []

    def test_input_of_the_new_process_is_delivered(self, historyPath):
        old = ConsoleHistory(path=historyPath)
        old.add("exit")

        new = ConsoleHistory(path=historyPath)
        entry = new.add("O.iter", result=0)

        assert _inputs(new.consume()) == ["O.iter"]
        assert entry["id"] == 2  # ids go on from the file

    def test_history_file_keeps_the_old_entries(self, historyPath):
        old = ConsoleHistory(path=historyPath)
        old.add("exit")

        new = ConsoleHistory(path=historyPath)
        new.add("O.iter")

        with open(historyPath, encoding="utf-8") as f:
            assert [json.loads(line)["input"] for line in f] == ["exit", "O.iter"]

    def test_cursor_file_of_an_older_bridge_is_ignored(self, historyPath, tmp_path):
        # Bridges up to 0.10.4 kept the cursor in console_cursor.json.
        old = ConsoleHistory(path=historyPath)
        old.add("a = 1")
        old.add("exit")
        (tmp_path / ".yade-mcp" / "console_cursor.json").write_text('{"last_delivered_id": 1}', encoding="utf-8")

        new = ConsoleHistory(path=historyPath)

        assert _inputs(new.consume()) == []


class TestDamagedFile:
    # A line that is not an entry must not stop the start of the bridge.
    @pytest.mark.parametrize(
        "damaged",
        [
            b'{"id": 2, "input": "O.it',  # cut in ASCII
            '{"id": 2, "input": "print(\'球\')"'.encode()[:-4],  # cut inside a character
            b"5",  # valid JSON, not an object
            b'{"id": "x"}',  # id is not a number
            b'{"input": "no id"}',
            b"\x00" * 16,
        ],
    )
    def test_damaged_line_is_skipped(self, historyPath, damaged):
        old = ConsoleHistory(path=historyPath)
        old.add("a = 1")
        with open(historyPath, "ab") as f:
            f.write(damaged + b"\n")

        new = ConsoleHistory(path=historyPath)
        entry = new.add("O.iter", result=0)

        assert entry["id"] == 2  # ids go on from the last good line
        assert _inputs(new.consume()) == ["O.iter"]
