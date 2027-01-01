# encoding: utf-8
# 2026 © Yusong Han <yusong.han.652@gmail.com>
"""Console input of the user, held in memory until the MCP client takes it.

The MCP client is stateless — it just calls consume() and gets whatever
is new.
"""

import time
from collections import deque

DEFAULT_MAX_ENTRIES = 500


class ConsoleHistory:
    """Console entries that no client has taken yet, the newest ``maxEntries``.

    They wait here, so nothing is lost if the MCP client disconnects and
    reconnects while the bridge runs.
    """

    def __init__(self, maxEntries=DEFAULT_MAX_ENTRIES):
        self._entries = deque(maxlen=maxEntries)

    def add(self, inputText, output="", result=None, success=True):
        """Record a console entry.

        ``inputText`` is the code the user typed, ``output`` the captured
        stdout, ``result`` the expression result (if any), and ``success``
        whether execution succeeded.
        """
        entry = {
            "input": inputText,
            "output": output,
            "result": _serialize(result),
            "success": success,
            "timestamp": time.time(),
        }
        self._entries.append(entry)

    def consume(self, limit=20):
        """Take the entries added since the last call, at most the newest ``limit``."""
        entries = []
        try:
            while True:
                entries.append(self._entries.popleft())
        except IndexError:
            pass
        return {"entries": entries[-limit:]}


def _serialize(value):
    """Serialize a value for JSON."""
    if value is None:
        return None
    if isinstance(value, (str, int, float, bool)):
        return value
    return str(value)
