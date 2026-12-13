"""YADE API documentation loader — cached JSON docs organised as a YADE-native class tree.

Classes hang under their category by inheritance. Python modules (yade.utils,
yade.pack, ...) hang under ``module``: each is a tree node whose doc lists its
functions, with the classes the module defines as leaves beside them.
"""

import json
import re
from functools import cache, lru_cache
from pathlib import Path
from typing import Any

# Class docs live flat at {category}/{class_name}.json; the tree structure
# (YADE's class hierarchy) is metadata in index.json, not nested directories.
DOCS_ROOT = Path(__file__).parent / "resources" / "python_api_docs"

# A listing or a search hit shows one sentence of a description, up to this
# many characters; the full text is in the entry's own doc.
_SUMMARY_CAP = 160

# A full stop after one of these does not end the sentence.
_ABBREVIATIONS = ("e.g.", "i.e.", "cf.", "etc.", "vs.", "resp.", "Fig.", "Eq.", "al.")

_SENTENCE_END = re.compile(r"[.!?](?=\s)")

# Serializable gives every class dict() and updateAttrs(): documented once, at runtime.Serializable.
_BASE_OF_EVERYTHING = "Serializable"

# Keys of a stored doc that browse does not return: the path says them, or they are entries of the node.
_NOT_IN_A_DOC = ("name", "category", "parent", "kind", "functions", "classes", "search_keywords")


def first_sentence(text: str) -> str:
    """First sentence of ``text`` on one line; past the cap it is cut at a word and ends in '...'."""
    paragraph = " ".join(text.strip().split("\n\n", 1)[0].split())
    sentence = paragraph
    for match in _SENTENCE_END.finditer(paragraph):
        start = paragraph[: match.end()]
        # A one-word opening ("EXPERIMENTAL.", "Attention!") says nothing alone: go on to the next stop.
        if " " in start and not start.endswith(_ABBREVIATIONS):
            sentence = start
            break
    if len(sentence) <= _SUMMARY_CAP:
        return sentence
    return sentence[:_SUMMARY_CAP].rsplit(" ", 1)[0] + " ..."


class APILoader:
    """Loads and caches YADE Python API documentation."""

    @staticmethod
    @lru_cache(maxsize=1)
    def load_index() -> dict[str, Any]:
        """Load the master index file with category descriptions and trees."""
        index_path = DOCS_ROOT / "index.json"
        if not index_path.exists():
            return {"categories": {}}
        with open(index_path, encoding="utf-8") as f:
            result: dict[str, Any] = json.load(f)
            return result

    # ------------------------------------------------------------------
    # Category-level access
    # ------------------------------------------------------------------

    @staticmethod
    def list_categories() -> list[dict[str, Any]]:
        """List the top-level categories: name, description and the number of leaves below."""
        categories = APILoader.load_index().get("categories", {})
        return [
            {
                "name": name,
                "description": info.get("description", ""),
                "count": APILoader._count_leaves(name, info.get("tree") or {}),
            }
            for name, info in categories.items()
        ]

    @staticmethod
    @cache
    def category_root(category: str) -> str | None:
        """The class a category is the subtree of (Engine for 'engine'); None when it has several roots."""
        classes = set(APILoader.load_index().get("categories", {}).get(category, {}).get("classes", []))
        roots = [
            name
            for name in sorted(classes)
            if (APILoader.load_class(category, name) or {}).get("parent") not in classes
        ]
        return roots[0] if len(roots) == 1 else None

    # ------------------------------------------------------------------
    # Tree navigation
    # ------------------------------------------------------------------

    @staticmethod
    def get_tree_node(category: str, tree_path: list[str]) -> dict[str, Any] | None:
        """Walk the category tree to ``tree_path`` (empty = category root); None if missing."""
        index = APILoader.load_index()
        categories = index.get("categories", {})
        cat_info = categories.get(category)
        if cat_info is None:
            return None
        node = cat_info.get("tree") or {"direct_classes": [], "children": {}}
        for segment in tree_path:
            children = node.get("children") or {}
            if segment not in children:
                return None
            node = children[segment]
        return node

    @staticmethod
    def _count_leaves(category: str, node: dict[str, Any]) -> int:
        """Leaves below a node: the classes with no subclass, and the functions of the modules."""
        children = node.get("children") or {}
        total = sum(1 for name in node.get("direct_classes", []) if name not in children)
        for name, child in children.items():
            total += len((APILoader.load_class(category, name) or {}).get("functions") or [])
            total += APILoader._count_leaves(category, child)
        return total

    @staticmethod
    def list_node_contents(category: str, tree_path: list[str]) -> dict[str, Any] | None:
        """What a tree node holds: ``self_class``, the class the node is (None at a category), and ``entries``.

        Entries come in listing order: sub-trees (with ``count``, the leaves below), leaf
        classes, then a module's functions (with ``signature``).
        """
        node = APILoader.get_tree_node(category, tree_path)
        if node is None:
            return None

        children = node.get("children") or {}
        entries: list[dict[str, Any]] = []

        for child_name, child_node in children.items():
            entry = APILoader._listing_entry(child_name, APILoader.load_class(category, child_name))
            functions = (APILoader.load_class(category, child_name) or {}).get("functions") or []
            entry["count"] = len(functions) + APILoader._count_leaves(category, child_node)
            entries.append(entry)

        for class_name in node.get("direct_classes", []):
            if class_name not in children:
                entries.append(APILoader._listing_entry(class_name, APILoader.load_class(category, class_name)))

        # A module node also offers its functions, each browsable on its own.
        if tree_path:
            module_doc = APILoader.load_class(category, tree_path[-1]) or {}
            for func in module_doc.get("functions") or []:
                entry = APILoader._listing_entry(func.get("name", ""), func)
                entry["signature"] = func.get("signature", "")
                entries.append(entry)

        return {"self_class": tree_path[-1] if tree_path else None, "entries": entries}

    @staticmethod
    def _listing_entry(name: str, doc: dict[str, Any] | None) -> dict[str, Any]:
        """A listing entry: the name, and the first sentence of the description when there is one."""
        entry: dict[str, Any] = {"name": name}
        description = first_sentence((doc or {}).get("description") or "")
        if description:
            entry["description"] = description
        return entry

    # ------------------------------------------------------------------
    # Class-level access
    # ------------------------------------------------------------------

    @staticmethod
    def load_class(category: str, class_name: str) -> dict[str, Any] | None:
        """Load the full class documentation JSON, or None if undocumented."""
        doc_path = DOCS_ROOT / category / f"{class_name}.json"
        if not doc_path.exists():
            return None
        with open(doc_path, encoding="utf-8") as f:
            result: dict[str, Any] = json.load(f)
            return result

    @staticmethod
    def load_function(category: str, module_name: str, function_name: str) -> dict[str, Any] | None:
        """Load one function's documentation from its module doc, or None."""
        doc = APILoader.load_class(category, module_name) or {}
        for func in doc.get("functions") or []:
            if func.get("name") == function_name:
                result: dict[str, Any] = {**func, "module": doc.get("module", module_name)}
                return result
        return None

    @staticmethod
    def present_class(category: str, doc: dict[str, Any], above: str) -> dict[str, Any]:
        """A stored class or module doc as browse returns it; ``above`` is the path segment before the class.

        Left out: what the path says (name, category, a parent that is the segment above),
        what the node lists as entries (a module's functions and classes), and the members
        every class gets from Serializable. Members that come from the category's root class
        are given by name under ``inherited``; those from the classes in between stay in full,
        since a class cannot be used without them (FrictMat needs ElastMat's young and poisson).
        """
        root = APILoader.category_root(category)
        shown: dict[str, Any] = {key: value for key, value in doc.items() if key not in _NOT_IN_A_DOC}

        # "instance" is the Boost.Python wrapper base, not a YADE class.
        parent = doc.get("parent") or ""
        if parent and parent not in (above, root, "instance"):
            shown["parent"] = parent

        inherited: dict[str, list[str]] = {}
        for key in ("attributes", "methods"):
            kept = []
            for member in doc.get(key) or []:
                origin = member.get("inherited_from")
                if origin == _BASE_OF_EVERYTHING:
                    continue
                if origin is not None and origin == root:
                    inherited.setdefault(origin, []).append(member["name"])
                else:
                    kept.append(member)
            shown[key] = kept
        if inherited:
            shown["inherited"] = inherited
        # A class with nothing of its own to say under a key does not carry the key.
        return {key: value for key, value in shown.items() if value not in ("", [], None)}

    # ------------------------------------------------------------------
    # Path resolution
    # ------------------------------------------------------------------

    @staticmethod
    def _find_class_path_segments(
        node: dict[str, Any],
        class_name: str,
        prefix: list[str] | None = None,
    ) -> list[str] | None:
        """Return path segments from ``node`` down to ``class_name``, or None."""
        current = prefix or []

        if class_name in (node.get("direct_classes") or []):
            return current + [class_name]

        for child_name, child_node in (node.get("children") or {}).items():
            if child_name == class_name:
                return current + [child_name]
            found = APILoader._find_class_path_segments(
                child_node,
                class_name,
                current + [child_name],
            )
            if found is not None:
                return found

        return None

    @staticmethod
    def build_browse_path(category: str, class_name: str) -> str | None:
        """Return a valid ``yade_browse_doc`` dotted path for a documented class."""
        cat_info = APILoader.load_index().get("categories", {}).get(category)
        if cat_info is None:
            return None

        tree = cat_info.get("tree") or {"direct_classes": [], "children": {}}
        segments = APILoader._find_class_path_segments(tree, class_name)
        if segments is None:
            return None
        return ".".join([category, *segments])

    @staticmethod
    def resolve_path(path: str) -> dict[str, Any]:
        """Parse a dotted path into a target with level root | tree_node | class | function | error."""
        if not path:
            return {"level": "root"}

        segments = path.split(".")
        category = segments[0]
        index = APILoader.load_index()
        categories = index.get("categories", {})

        if category not in categories:
            return {
                "level": "error",
                "error": f"Category not found: {category}",
                "available": list(categories.keys()),
            }

        # Walk remaining segments through the tree. No class-name fallback:
        # a leaf is only reachable via its full parent chain.
        rest = segments[1:]
        node = categories[category].get("tree") or {"direct_classes": [], "children": {}}
        walked: list[str] = []

        for i, segment in enumerate(rest):
            children = node.get("children") or {}
            direct_classes = node.get("direct_classes") or []

            if segment in children:
                node = children[segment]
                walked.append(segment)
                continue

            if segment in direct_classes:
                # Must be the last segment — classes are leaves.
                if i != len(rest) - 1:
                    return {
                        "level": "error",
                        "error": f"'{segment}' is a leaf class; cannot descend further",
                        "category": category,
                        "tree_path": walked,
                    }
                return {
                    "level": "class",
                    "category": category,
                    "tree_path": walked,
                    "class_name": segment,
                }

            # A module node's functions are leaves too.
            module_doc = (APILoader.load_class(category, walked[-1]) or {}) if walked else {}
            function_names = [f.get("name", "") for f in module_doc.get("functions") or []]
            if segment in function_names:
                if i != len(rest) - 1:
                    return {
                        "level": "error",
                        "error": f"'{segment}' is a function; cannot descend further",
                        "category": category,
                        "tree_path": walked,
                    }
                return {
                    "level": "function",
                    "category": category,
                    "tree_path": walked,
                    "function_name": segment,
                }

            # Not found at this node — produce a helpful error.
            error: dict[str, Any] = {
                "level": "error",
                "error": f"Path segment not found: {segment}",
                "category": category,
                "tree_path": walked,
                "available_children": list(children.keys()),
                "available_classes": list(direct_classes),
            }
            if function_names:
                error["available_functions"] = function_names
            return error

        # Consumed all segments and landed on a tree node.
        return {
            "level": "tree_node",
            "category": category,
            "tree_path": walked,
        }

    # ------------------------------------------------------------------
    # Testing helper
    # ------------------------------------------------------------------

    @staticmethod
    def clear_cache() -> None:
        """Clear cached index (tests/dev only)."""
        APILoader.load_index.cache_clear()
        APILoader.category_root.cache_clear()
