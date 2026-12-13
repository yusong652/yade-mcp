"""``yade_query_doc``: one keyword search over the documentation trees."""

from typing import Any

from fastmcp import FastMCP
from pydantic import Field

from yade_mcp.contracts import build_ok
from yade_mcp.knowledge.loader import first_sentence
from yade_mcp.knowledge.search import DocSearch
from yade_mcp.utils import DocQuery, DocSource, SearchLimit

SOURCE_DESCRIPTION = (
    "Documentation tree to search: 'python_api' or 'manual'. Omit to search both at once; each hit is then "
    "tagged with its source."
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

        Hits come best first. Without source it searches python_api and manual together.
        - python_api: the C++ classes (engines, functors, materials, shapes, ...) with their
          attributes and methods, and the functions and classes of the Python modules (utils,
          pack, geom, gridpfacet, plot, export, ymport, ...). A hit carries one sentence of
          description; a function hit also its signature.
        - manual: the sections of the user manual, the DEM formulation and the topic guides,
          by title and text. A hit is the section's path.

        Use it when you have keywords but not the name or the place in the tree; with a path,
        yade_browse_doc gives the full documentation.
        """
        entries: list[dict[str, Any]] = []
        for result in DocSearch.search(query, top_k=limit, source=source.value if source else None):
            entry: dict[str, Any] = {"path": result["browse_path"]}
            # A manual section has no summary of its own: its path of titles says what it is.
            description = first_sentence(result["description"]) if result["source"] == "python_api" else ""
            if description:
                entry["description"] = description
            if result.get("signature"):
                entry["signature"] = result["signature"]
            if source is None:
                entry["source"] = result["source"]
            entries.append(entry)

        data: dict[str, Any] = {"entries": entries}
        if not entries:
            data["hint"] = "Nothing matched. Try fewer or other keywords, or browse a tree from its top level."
        return build_ok(data)
