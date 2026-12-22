"""``yade_browse_doc``: walk one documentation tree by path."""

from typing import Annotated, Any

from fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field

from yade_mcp.contracts import build_error, build_ok
from yade_mcp.knowledge.examples import ExamplesLoader, is_script
from yade_mcp.knowledge.loader import APILoader
from yade_mcp.knowledge.manual import ManualLoader
from yade_mcp.utils import DocSource

SOURCE_DESCRIPTION = (
    "Documentation tree: 'python_api' (YADE's classes by inheritance, and the functions, classes and variables "
    "of its Python modules), 'manual' (the user manual, the DEM formulation and the topic guides, by section), "
    "'examples' (the scripts of YADE's examples/ directory, by directory)."
)

PATH_DESCRIPTION = (
    "Path inside the selected tree; omit for the top level.\n"
    "- python_api: dot-separated, a class under its parent classes and a function under its module, with no "
    "class-name shortcuts ('engine' lists what derives from Engine, 'engine.GlobalEngine' is GlobalEngine's "
    "own doc and what derives from it, 'engine.GlobalEngine.NewtonIntegrator' one class, "
    "'functor.LawFunctor.Law2_ScGeom_FrictPhys_CundallStrack' a contact law, 'module.pack' the functions "
    "and classes of yade.pack, 'module.pack.randomDensePack' one function, 'module.plot.plots' one module "
    "variable)\n"
    "- manual: '/'-separated, a file's name then section titles, matched without regard to case or "
    "punctuation ('user' is the user manual, 'user/Scene construction/Base engines/Functors choice' one "
    "section, 'formulation/Motion integration/Numerical damping' another)\n"
    "- examples: '/'-separated, the file's path inside YADE's examples/ directory, with or without a leading "
    "'examples/', whatever the case ('pfacet' is a directory, 'pfacet/gts-pfacet.py' one script, "
    "'examples/triax-tutorial/script-session1.py' another)"
)


def register(mcp: FastMCP) -> None:
    """Register yade_browse_doc with the MCP server."""

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    async def yade_browse_doc(
        source: Annotated[DocSource, Field(description=SOURCE_DESCRIPTION)],
        path: str | None = Field(None, description=PATH_DESCRIPTION),
    ) -> dict[str, Any]:
        """Browse YADE documentation by path, like ls + cat over one documentation tree.

        source picks the tree:
        - python_api: every C++ class under its category (engine, functor, material, shape,
          igeom, iphys, state, ...), placed by inheritance, and the Python modules yade.utils,
          yade.pack, ... under 'module'. What a class or a function is and takes, and what a
          module variable (yade.plot's plots, data, labels, ...) holds.
        - manual: YADE's own manual as written, by section: how to build and run a simulation
          and which functors go together (user), what the method computes (formulation), how
          the parts fit (introduction), and guides to couplings, MPI, high precision, ...
        - examples: the scripts YADE ships in examples/, as they are. Most are complete
          simulations, which show which engines, functors and materials go together; the rest
          post-process, plot, or are helper modules of the others. They are not run or checked
          here, and some are old.
        Each level lists what is below it, so start at the top of a tree when unsure and descend.

        A response holds the node's own content (doc for python_api, text for manual, code for
        an example script) and what is below it (entries); to descend, append the tree's
        separator and an entry's name to the path. An entry with a count has that many leaves
        below it; an entry with a signature is a function, one with a type a module variable.
        An entry's description is the first sentence of its documentation; for an example
        script, of what the script says of itself in its docstring or opening comment, and a
        script that says nothing has none.

        In a class doc, 'inherited' names the members that come from the category's root class
        (Engine, Material, Shape, ...); they are documented at that class, e.g. 'engine.Engine'.
        Every class also has dict() and updateAttrs(), documented at 'runtime.Serializable'.
        Where manual text points to another section, it gives that section's manual path.
        An examples directory may hold 'text' (its README) and 'files': the names of whatever
        else is in it and in its folders without scripts (meshes, tables, OpenFOAM cases, shell
        scripts, ...). This tool does not serve those files.

        Use yade_query_doc when you only have keywords; its results are paths for this tool.
        """
        return _BROWSERS[source]((path or "").strip())


def _browse_python_api(path: str) -> dict[str, Any]:
    """One node of the Python API tree: its own doc, and the entries below it."""
    resolved = APILoader.resolve_path(path)
    level = resolved["level"]

    if level == "error":
        details: dict[str, Any] = {}
        if "category" in resolved:
            details["path"] = ".".join([resolved["category"], *resolved["tree_path"]])
        available = [
            name
            for key in (
                "available",
                "available_children",
                "available_classes",
                "available_functions",
                "available_variables",
            )
            for name in resolved.get(key, [])
        ]
        if available:
            details["available"] = available
        return build_error("invalid_path", resolved["error"], details or None)
    if level == "root":
        return build_ok({"entries": APILoader.list_categories()})

    category: str = resolved["category"]
    above = [category, *resolved["tree_path"]]

    if level == "function":
        func = APILoader.load_function(category, above[-1], resolved["function_name"]) or {}
        return build_ok({"path": path, "doc": _without(func, "name", "search_keywords")})

    if level == "variable":
        variable = APILoader.load_variable(category, above[-1], resolved["variable_name"]) or {}
        return build_ok({"path": path, "doc": _without(variable, "name", "search_keywords")})

    if level == "class":
        doc = APILoader.load_class(category, resolved["class_name"])
        if doc is None:
            return build_error("not_documented", f"No documentation for '{path}'")
        return build_ok({"path": path, "doc": APILoader.present_class(category, doc, above[-1])})

    # A tree node: a category, a class with subclasses, or a module.
    contents = APILoader.list_node_contents(category, resolved["tree_path"]) or {"self_class": None, "entries": []}
    data: dict[str, Any] = {"path": path}
    own = APILoader.load_class(category, contents["self_class"]) if contents["self_class"] else None
    if own is not None:
        data["doc"] = APILoader.present_class(category, own, above[-2])
    data["entries"] = contents["entries"]
    return build_ok(data)


def _browse_manual(path: str) -> dict[str, Any]:
    """One file or section of the manual: its own text, and the sections below it."""
    resolved = ManualLoader.resolve_path(path)
    entries = ManualLoader.list_entries(resolved["node"])
    where = "/".join(resolved["segments"])

    if "error" in resolved:
        details: dict[str, Any] = {"path": where} if where else {}
        details["available"] = [entry["name"] for entry in entries]
        return build_error("invalid_path", resolved["error"], details)

    data: dict[str, Any] = {}
    if where:
        # The names as the manual writes them, whatever case the caller used.
        data["path"] = where
    if resolved["node"].get("text"):
        data["text"] = resolved["node"]["text"]
    if entries:
        data["entries"] = entries
    return build_ok(data)


def _browse_examples(path: str) -> dict[str, Any]:
    """One script (its code) or one directory of examples/ (its README, its entries, its other files)."""
    resolved = ExamplesLoader.resolve_path(path)
    node = resolved["node"]
    entries = ExamplesLoader.list_entries(node)
    where = "/".join(resolved["segments"])

    if "error" in resolved:
        details: dict[str, Any] = {"path": where} if where else {}
        if entries:
            details["available"] = [entry["name"] for entry in entries]
        return build_error("invalid_path", resolved["error"], details or None)

    data: dict[str, Any] = {}
    if where:
        # The names as they are in YADE, whatever case the caller used.
        data["path"] = where
    if is_script(node):
        data["code"] = node["code"]
        return build_ok(data)
    if node.get("text"):
        data["text"] = node["text"]
    data["entries"] = entries
    if node.get("files"):
        data["files"] = node["files"]
    return build_ok(data)


def _without(doc: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {key: value for key, value in doc.items() if key not in keys}


_BROWSERS = {
    DocSource.PYTHON_API: _browse_python_api,
    DocSource.MANUAL: _browse_manual,
    DocSource.EXAMPLES: _browse_examples,
}
