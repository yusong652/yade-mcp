"""yade_browse_api over the Python modules: module -> functions and classes -> one function."""

import json

from mcp.server.fastmcp import FastMCP

from yade_mcp.tools import browse_api


async def _browse(path):
    mcp = FastMCP("test")
    browse_api.register(mcp)
    result = await mcp.call_tool("yade_browse_api", {"path": path})
    content = result[0] if isinstance(result, tuple) else result
    return json.loads(content[0].text)


async def test_module_category_lists_the_modules():
    names = {e["name"] for e in (await _browse("module"))["data"]["entries"]}
    assert {"utils", "pack", "geom", "gridpfacet", "plot", "export", "ymport", "minieigenHP"} <= names


async def test_module_listing_shows_itself_its_classes_and_its_functions():
    data = (await _browse("module.pack"))["data"]
    by_type = {}
    for entry in data["entries"]:
        by_type.setdefault(entry["entry_type"], []).append(entry)

    assert by_type["self"][0]["name"] == "pack"
    assert "SpherePack" in {e["name"] for e in by_type["class"]}
    dense = next(e for e in by_type["function"] if e["name"] == "randomDensePack")
    assert dense["path"] == "module.pack.randomDensePack"
    assert dense["signature"].startswith("pack.randomDensePack(")
    assert data["summary"]["function_count"] == len(by_type["function"])


async def test_function_path_returns_its_full_documentation():
    entry = (await _browse("module.pack.randomDensePack"))["data"]["entries"][0]

    assert entry["entry_type"] == "function_doc"
    assert entry["doc"]["module"] == "yade.pack"
    assert ":param predicate:" in entry["doc"]["description"]


async def test_class_of_a_module_returns_its_constructors_and_methods():
    doc = (await _browse("module.pack.inCylinder"))["data"]["entries"][0]["doc"]

    assert doc["constructors"] == ["inCylinder((Vector3)centerBottom, (Vector3)centerTop, (float)radius)"]
    assert doc["parent"] == "Predicate"


async def test_unknown_function_reports_what_the_module_has():
    result = await _browse("module.geom.facetTorus")

    assert result["ok"] is False
    assert "facetCylinder" in result["error"]["details"]["available_functions"]


async def test_class_with_subclasses_shows_its_own_full_documentation():
    # CohFrictMat has a subclass, so it is a tree node with no leaf path:
    # its attributes were unreachable.
    entries = (await _browse("material.ElastMat.FrictMat.CohFrictMat"))["data"]["entries"]

    own = entries[0]
    assert own["entry_type"] == "self"
    assert own["doc"]["description"].startswith("Material description extending FrictMat")
    assert {"momentRotationLaw", "etaRoll", "alphaKr"} <= {a["name"] for a in own["doc"]["attributes"]}
    assert "CohFrictMatSeg" in {e["name"] for e in entries[1:]}


async def test_module_node_keeps_its_functions_as_a_listing():
    entries = (await _browse("module.utils"))["data"]["entries"]

    own = entries[0]
    assert own["doc"]["module"] == "yade.utils"
    assert "functions" not in own["doc"]
    assert sum(e["entry_type"] == "function" for e in entries) > 100
