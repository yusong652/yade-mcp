"""YADE Python API browse tool — walks the YADE-native class tree."""

from typing import Any

from fastmcp import FastMCP
from pydantic import Field

from yade_mcp.contracts import build_docs_data, build_error, build_ok
from yade_mcp.knowledge.loader import APILoader


def register(mcp: FastMCP) -> None:
    """Register yade_browse_api tool."""

    @mcp.tool()
    async def yade_browse_api(
        path: str | None = Field(
            None,
            description=(
                "Dot-separated path into YADE's class hierarchy. "
                "Navigation is tree-driven (no class-name shortcuts).\n"
                "- None or '': list top-level categories (engine / functor / "
                "material / shape / ...)\n"
                "- 'engine': list direct sub-trees of Engine (Dispatcher, "
                "GlobalEngine, PartialEngine, ...)\n"
                "- 'engine.GlobalEngine': full docs for GlobalEngine itself, then "
                "its sub-trees (BoundaryController, Collider, PeriodicEngine, ...) "
                "and direct leaf classes (NewtonIntegrator, InteractionLoop, ...)\n"
                "- 'engine.GlobalEngine.NewtonIntegrator': full docs for "
                "NewtonIntegrator\n"
                "- 'functor.LawFunctor.Law2_ScGeom_FrictPhys_CundallStrack': "
                "full docs for a contact law functor\n"
                "- 'module': the Python modules (utils, pack, geom, gridpfacet, "
                "plot, export, ymport, ...) and the math types (minieigenHP)\n"
                "- 'module.pack': the functions and classes of yade.pack\n"
                "- 'module.pack.randomDensePack': full docs for one function\n"
                "- 'module.pack.SpherePack': full docs for a class of the module\n"
                "Every leaf is reached via its parent-class chain or its module."
            ),
        ),
    ) -> dict[str, Any]:
        """Browse YADE's Python API as a YADE-native class tree.

        The tree is rooted in YADE's real inheritance hierarchy: paths
        mirror the class's __mro__ up to its category root. No
        shortcuts — always drill through parents. Functions and helper
        classes of the Python modules (yade.utils, yade.pack, ...) are
        under 'module'.
        """
        normalized = (path or "").strip()
        resolved = APILoader.resolve_path(normalized)
        level = resolved["level"]

        if level == "error":
            details = {
                k: v
                for k, v in resolved.items()
                if k
                in (
                    "category",
                    "tree_path",
                    "available_children",
                    "available_classes",
                    "available_functions",
                    "available",
                )
            }
            return build_error(
                code="invalid_path",
                message=resolved["error"],
                details=details or None,
            )

        if level == "root":
            return await _browse_root()

        if level == "tree_node":
            return await _browse_tree_node(resolved["category"], resolved["tree_path"])

        if level == "class":
            return await _browse_class(
                resolved["category"],
                resolved["tree_path"],
                resolved["class_name"],
            )

        if level == "function":
            return await _browse_function(
                resolved["category"],
                resolved["tree_path"],
                resolved["function_name"],
            )

        return build_error("unknown_level", f"Unknown path level: {level}")


async def _browse_root() -> dict[str, Any]:
    """List every top-level category."""
    categories = APILoader.list_categories()
    entries = [{"entry_type": "category", **cat} for cat in categories]
    return build_ok(
        build_docs_data(
            source="python_api",
            action="browse",
            entries=entries,
            summary={
                "count": len(entries),
                "hint": "Browse a category (e.g. 'engine') to drill into its tree",
            },
        )
    )


async def _browse_tree_node(category: str, tree_path: list[str]) -> dict[str, Any]:
    """List a tree node's contents: the node's own class docs first, then children and leaves."""
    contents = APILoader.list_node_contents(category, tree_path)
    if contents is None:
        return build_error(
            "tree_node_not_found",
            f"Tree node not found: {category}{'.' + '.'.join(tree_path) if tree_path else ''}",
            details={"category": category, "tree_path": tree_path},
        )

    display_path = category + ("." + ".".join(tree_path) if tree_path else "")
    entries: list[dict[str, Any]] = []

    # Self class as the first entry, so the browse response is "here is the
    # node itself, and here is what hangs under it". A class with subclasses
    # has no leaf path of its own, so its full docs come here.
    self_class = contents.get("self_class")
    if self_class is not None:
        self_entry: dict[str, Any] = {
            "entry_type": "self",
            "name": self_class["name"],
            "path": display_path,
            "has_docs": self_class.get("has_docs", False),
        }
        self_doc = APILoader.load_class(category, self_class["name"])
        if self_doc:
            # A module's functions follow as entries of their own.
            self_entry["doc"] = {key: value for key, value in self_doc.items() if key != "functions"}
        entries.append(self_entry)

    children_count = 0
    leaf_count = 0
    for cls in contents["entries"]:
        is_subtree = cls.get("has_children", False)
        if is_subtree:
            children_count += 1
        else:
            leaf_count += 1
        entry: dict[str, Any] = {
            "entry_type": "tree_node" if is_subtree else "class",
            "name": cls["name"],
            "path": f"{display_path}.{cls['name']}",
            "description": cls.get("description", ""),
            "has_docs": cls.get("has_docs", False),
        }
        for field in ("parent", "attribute_count", "method_count"):
            if field in cls:
                entry[field] = cls[field]
        for field in ("function_count",):
            if field in cls:
                entry[field] = cls[field]
        if is_subtree:
            entry["descendant_count"] = cls["descendant_count"]
        entries.append(entry)

    functions = contents.get("functions") or []
    for func in functions:
        entries.append(
            {
                "entry_type": "function",
                "name": func["name"],
                "path": f"{display_path}.{func['name']}",
                "signature": func["signature"],
                "description": func["description"],
            }
        )

    return build_ok(
        build_docs_data(
            source="python_api",
            action="browse",
            entries=entries,
            summary={
                "count": len(entries),
                "category": category,
                "tree_path": tree_path,
                "display_path": display_path,
                "sub_node_count": children_count,
                "leaf_count": leaf_count,
                "function_count": len(functions),
                "hint": "Drill into a tree_node to see its subtree, or into a class or function for full docs",
            },
        )
    )


async def _browse_class(category: str, tree_path: list[str], class_name: str) -> dict[str, Any]:
    """Return the full class documentation JSON."""
    doc = APILoader.load_class(category, class_name)
    if not doc:
        return build_error(
            "class_not_found",
            f"No documentation for '{class_name}' in {category}",
            details={
                "category": category,
                "tree_path": tree_path,
                "class_name": class_name,
            },
        )

    display_path = category + ("." + ".".join(tree_path) if tree_path else "")
    display_path = f"{display_path}.{class_name}"
    return build_ok(
        build_docs_data(
            source="python_api",
            action="browse",
            entries=[
                {
                    "entry_type": "class_doc",
                    "path": display_path,
                    "doc": doc,
                }
            ],
            summary={"count": 1, "class": class_name, "display_path": display_path},
        )
    )


async def _browse_function(category: str, tree_path: list[str], function_name: str) -> dict[str, Any]:
    """Return one module function's full documentation."""
    doc = APILoader.load_function(category, tree_path[-1], function_name)
    if not doc:
        return build_error(
            "function_not_found",
            f"No documentation for '{function_name}' in {'.'.join([category, *tree_path])}",
            details={"category": category, "tree_path": tree_path, "function_name": function_name},
        )

    display_path = ".".join([category, *tree_path, function_name])
    return build_ok(
        build_docs_data(
            source="python_api",
            action="browse",
            entries=[{"entry_type": "function_doc", "path": display_path, "doc": doc}],
            summary={"count": 1, "function": function_name, "display_path": display_path},
        )
    )
