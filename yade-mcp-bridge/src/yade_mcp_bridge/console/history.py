# encoding: utf-8
# 2026 © Yusong Han <yusong.han.652@gmail.com>
"""Console history storage with JSONL persistence.

Captures user IPython input/output and persists to a JSONL file
(one JSON object per line). Crash-safe: partial writes only lose
the last entry.

The bridge tracks a delivery cursor so the MCP client is stateless —
it just calls consume() and gets whatever is new. The cursor is kept in
memory and starts at the end of the history found on disk: the file may
hold input typed in an earlier YADE process, which is not delivered.
"""

import json
import logging
import os
import time

from ..paths import DATA_DIR

logger = logging.getLogger("MCP-Bridge")

HISTORY_FILENAME = os.path.join(DATA_DIR, "console_history.jsonl")

DEFAULT_MAX_ENTRIES = 500


class ConsoleHistory:
    """Append-only console history with JSONL persistence.

    The delivery cursor (last_delivered_id) lives in this object, so
    entries are not lost if the MCP client disconnects and reconnects
    while the bridge runs. Entries loaded from the file count as
    delivered: they were typed in an earlier process.
    """

    def __init__(self, maxEntries=DEFAULT_MAX_ENTRIES, path=None):
        self._maxEntries = maxEntries
        self._path = path or HISTORY_FILENAME
        self._entries = []
        self._nextId = 1
        self._lastDeliveredId = 0
        self.onNewEntry = None  # callback for push notification

        if not os.path.exists(DATA_DIR):
            os.makedirs(DATA_DIR)

        self._load()
        self._lastDeliveredId = self._nextId - 1
        logger.info(
            "ConsoleHistory initialized (%d entries, cursor=%d)",
            len(self._entries),
            self._lastDeliveredId,
        )

    def add(self, inputText, output="", result=None, success=True):
        """Record a console entry and return it.

        ``inputText`` is the code the user typed, ``output`` the captured
        stdout, ``result`` the expression result (if any), and ``success``
        whether execution succeeded.
        """
        entry = {
            "id": self._nextId,
            "input": inputText,
            "output": output,
            "result": _serialize(result),
            "success": success,
            "timestamp": time.time(),
        }
        self._nextId += 1
        self._entries.append(entry)
        self._appendToFile(entry)
        self._prune()

        if self.onNewEntry:
            try:
                self.onNewEntry(entry)
            except Exception as e:
                logger.error("Console history callback failed: %s", e)

        return entry

    def consume(self, limit=20):
        """Return undelivered entries and advance the cursor.

        The MCP client is stateless — it just calls this and gets whatever
        is new since the last call. At most ``limit`` entries are returned;
        the result dict carries the entries list and cursor metadata.
        """
        entries = [e for e in self._entries if e["id"] > self._lastDeliveredId]

        if len(entries) > limit:
            entries = entries[-limit:]

        if entries:
            self._lastDeliveredId = entries[-1]["id"]

        return {
            "entries": entries,
            "cursor": self._lastDeliveredId,
            "has_more": any(e["id"] > self._lastDeliveredId for e in self._entries),
        }

    def _appendToFile(self, entry):
        try:
            with open(self._path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError as e:
            logger.error("Failed to write console history: %s", e)

    def _load(self):
        """Load entries from JSONL file."""
        if not os.path.exists(self._path):
            return

        entries = []
        maxId = 0
        try:
            # errors="replace": a line cut inside a character must not stop the read.
            with open(self._path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entry = json.loads(line)
                        maxId = max(maxId, entry["id"])
                        entries.append(entry)
                    except (json.JSONDecodeError, TypeError, KeyError):
                        continue  # skip corrupted lines
        except OSError as e:
            logger.warning("Failed to load console history: %s", e)
            return

        if len(entries) > self._maxEntries:
            entries = entries[-self._maxEntries :]

        self._entries = entries
        self._nextId = maxId + 1

    def _prune(self):
        """Remove oldest entries if over limit and rewrite file."""
        if len(self._entries) <= self._maxEntries:
            return

        self._entries = self._entries[-self._maxEntries :]
        self._rewriteFile()

    def _rewriteFile(self):
        try:
            with open(self._path, "w", encoding="utf-8") as f:
                for entry in self._entries:
                    f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError as e:
            logger.error("Failed to rewrite console history: %s", e)


def _serialize(value):
    """Serialize a value for JSON storage."""
    if value is None:
        return None
    if isinstance(value, (str, int, float, bool)):
        return value
    return str(value)
