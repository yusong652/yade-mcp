"""YADE's example scripts as a tree: the examples/ directory of the source, directories and scripts.

One JSON per top-level entry of examples/ (see scripts/refresh_docs). A path is
the path under examples/, as YADE's own documentation cites it:
``pfacet/gts-pfacet.py``. An ``examples/`` in front is accepted.
"""

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from yade_mcp.knowledge.loader import first_sentence

EXAMPLES_ROOT = Path(__file__).parent / "resources" / "examples_docs"


def is_script(node: dict[str, Any]) -> bool:
    """A node is a script or a directory; only a directory has entries."""
    return "entries" not in node


class ExamplesLoader:
    """Loads and caches the examples."""

    @staticmethod
    @lru_cache(maxsize=1)
    def load_index() -> dict[str, Any]:
        """index.json: the trunk commit the examples were read at, and the top-level entries in listing order."""
        index_path = EXAMPLES_ROOT / "index.json"
        if not index_path.exists():
            return {"entries": []}
        result: dict[str, Any] = json.loads(index_path.read_text(encoding="utf-8"))
        return result

    @staticmethod
    @lru_cache(maxsize=1)
    def load_root() -> dict[str, Any]:
        """examples/ itself as one directory node."""
        index = ExamplesLoader.load_index()
        entries = [
            json.loads((EXAMPLES_ROOT / f"{name}.json").read_text(encoding="utf-8")) for name in index["entries"]
        ]
        root: dict[str, Any] = {"entries": entries}
        if index.get("files"):
            root["files"] = index["files"]
        return root

    @staticmethod
    def resolve_path(path: str) -> dict[str, Any]:
        """Walk ``path`` down the tree, whatever the case of its segments.

        Returns ``segments`` (the names as they are, as far as the path was valid) and
        ``node`` (where they lead). A segment that matches nothing adds ``error``;
        ``node`` is then the last valid one.
        """
        node = ExamplesLoader.load_root()
        wanted = [part.strip() for part in path.split("/") if part.strip()]
        if wanted and wanted[0].casefold() == "examples":
            del wanted[0]
        segments: list[str] = []
        for segment in wanted:
            below = node.get("entries", [])
            match = next((child for child in below if child["name"].casefold() == segment.casefold()), None)
            if match is None:
                return {"segments": segments, "node": node, "error": f"Path segment not found: {segment}"}
            node = match
            segments.append(node["name"])
        return {"segments": segments, "node": node}

    @staticmethod
    def list_entries(node: dict[str, Any]) -> list[dict[str, Any]]:
        """What a directory holds: a directory with the number of scripts below it, a script with what it says of itself."""
        entries = []
        for child in node.get("entries", []):
            entry: dict[str, Any] = {"name": child["name"]}
            if is_script(child):
                description = first_sentence(child.get("header", ""))
                if description:
                    entry["description"] = description
            else:
                entry["count"] = ExamplesLoader._count_scripts(child)
            entries.append(entry)
        return entries

    @staticmethod
    def _count_scripts(node: dict[str, Any]) -> int:
        return sum(1 if is_script(child) else ExamplesLoader._count_scripts(child) for child in node["entries"])

    @staticmethod
    def walk_scripts() -> list[tuple[list[str], dict[str, Any]]]:
        """Every script with the names leading to it, in listing order."""
        found: list[tuple[list[str], dict[str, Any]]] = []

        def visit(node: dict[str, Any], above: list[str]) -> None:
            for child in node["entries"]:
                names = [*above, child["name"]]
                if is_script(child):
                    found.append((names, child))
                else:
                    visit(child, names)

        visit(ExamplesLoader.load_root(), [])
        return found

    @staticmethod
    def clear_cache() -> None:
        """Clear the cached examples (tests/dev only)."""
        ExamplesLoader.load_index.cache_clear()
        ExamplesLoader.load_root.cache_clear()
