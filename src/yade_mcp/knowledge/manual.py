"""YADE's manual as a tree of sections: the user manual, the DEM formulation and the topic guides.

One JSON per rst file of doc/sphinx, its sections nested as the headings are
(see scripts/refresh_docs). A path is the file's name, then the section titles,
joined by '/': ``formulation/Motion integration/Numerical damping``.
"""

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

MANUAL_ROOT = Path(__file__).parent / "resources" / "manual_docs"

_NOT_A_LETTER_OR_DIGIT = re.compile(r"[^a-z0-9]+")


def _key(name: str) -> str:
    """What a path segment is matched by: its letters and digits, case ignored."""
    return _NOT_A_LETTER_OR_DIGIT.sub(" ", name.casefold()).strip()


def _name(node: dict[str, Any]) -> str:
    """A file goes by its name, a section by its title."""
    return str(node.get("name") or node["title"])


class ManualLoader:
    """Loads and caches the manual."""

    @staticmethod
    @lru_cache(maxsize=1)
    def load_index() -> dict[str, Any]:
        """index.json: the trunk commit the manual was read at, the files in order, and where each label leads."""
        index_path = MANUAL_ROOT / "index.json"
        if not index_path.exists():
            return {"files": [], "labels": {}}
        result: dict[str, Any] = json.loads(index_path.read_text(encoding="utf-8"))
        return result

    @staticmethod
    @lru_cache(maxsize=1)
    def load_root() -> dict[str, Any]:
        """The whole manual as one node whose sections are the files."""
        files = []
        for name in ManualLoader.load_index()["files"]:
            doc = json.loads((MANUAL_ROOT / f"{name}.json").read_text(encoding="utf-8"))
            files.append({"name": name, **doc})
        return {"sections": files}

    @staticmethod
    def resolve_path(path: str) -> dict[str, Any]:
        """Walk ``path`` down the tree.

        Returns ``segments`` (the names as the manual writes them, as far as the path
        was valid) and ``node`` (where they lead). A segment that matches nothing adds
        ``error``; ``node`` is then the last valid one.
        """
        node = ManualLoader.load_root()
        segments: list[str] = []
        for segment in (part.strip() for part in path.split("/")):
            if not segment:
                continue
            match = next((child for child in node["sections"] if _key(_name(child)) == _key(segment)), None)
            if match is None:
                return {"segments": segments, "node": node, "error": f"Path segment not found: {segment}"}
            node = match
            segments.append(_name(node))
        return {"segments": segments, "node": node}

    @staticmethod
    def list_entries(node: dict[str, Any]) -> list[dict[str, Any]]:
        """What is below a node: each section's name, and how many leaf sections it holds.

        A file also carries its title as ``description``: its name is a file name
        (``mpy``), which does not say what it is about.
        """
        entries = []
        for child in node["sections"]:
            entry: dict[str, Any] = {"name": _name(child)}
            if "name" in child:
                entry["description"] = child["title"]
            if child["sections"]:
                entry["count"] = ManualLoader._count_leaves(child)
            entries.append(entry)
        return entries

    @staticmethod
    def _count_leaves(node: dict[str, Any]) -> int:
        return sum(ManualLoader._count_leaves(child) if child["sections"] else 1 for child in node["sections"])

    @staticmethod
    def walk() -> list[tuple[list[str], dict[str, Any]]]:
        """Every file and section with the names leading to it, in reading order."""
        found: list[tuple[list[str], dict[str, Any]]] = []

        def visit(node: dict[str, Any], above: list[str]) -> None:
            for child in node["sections"]:
                names = [*above, _name(child)]
                found.append((names, child))
                visit(child, names)

        visit(ManualLoader.load_root(), [])
        return found

    @staticmethod
    def clear_cache() -> None:
        """Clear the cached manual (tests/dev only)."""
        ManualLoader.load_index.cache_clear()
        ManualLoader.load_root.cache_clear()
