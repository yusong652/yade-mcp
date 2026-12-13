"""``yade_query_doc``: one keyword search over the documentation trees."""

from typing import Any

from fastmcp import FastMCP
from pydantic import Field

from yade_mcp.contracts import build_ok
from yade_mcp.knowledge.loader import first_sentence
from yade_mcp.knowledge.search import APISearch
from yade_mcp.utils import DocQuery, DocSource, SearchLimit

SOURCE_DESCRIPTION = (
    "Documentation tree to search: 'python_api'. Omit to search every tree; each hit is then tagged with its source."
)


def register(mcp: FastMCP) -> None:
    """Register yade_query_doc with the MCP server."""

    @mcp.tool()
    async def yade_query_doc(
        query: DocQuery,
        source: DocSource | None = Field(None, description=SOURCE_DESCRIPTION),
        limit: SearchLimit = 10,
    ) -> dict[str, Any]:
        """Search YADE documentation by keywords, like grep; every hit carries a path for yade_browse_doc.

        Hits come best first. python_api covers the C++ classes (engines, functors, materials,
        shapes, ...) with their attributes and methods, and the functions and classes of the
        Python modules (utils, pack, geom, gridpfacet, plot, export, ymport, ...); a function
        hit carries its signature.

        Use it when you have keywords but not the name or the place in the tree; with a path,
        yade_browse_doc gives the full documentation.
        """
        entries = _search_python_api(query, limit)
        if source is None:
            for entry in entries:
                entry["source"] = DocSource.PYTHON_API.value

        data: dict[str, Any] = {"entries": entries}
        if not entries:
            data["hint"] = "Nothing matched. Try fewer or other keywords, or browse the tree from its top level."
        return build_ok(data)


def _search_python_api(query: str, limit: int) -> list[dict[str, Any]]:
    """Hits in the Python API tree: the browse path, one sentence, and a function's signature."""
    entries: list[dict[str, Any]] = []
    for result in APISearch.search(query, top_k=limit):
        entry: dict[str, Any] = {"path": result["browse_path"]}
        description = first_sentence(result["description"])
        if description:
            entry["description"] = description
        if result.get("signature"):
            entry["signature"] = result["signature"]
        entries.append(entry)
    return entries
