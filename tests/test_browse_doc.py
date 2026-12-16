"""yade_browse_doc over the python_api tree: what a response holds, and what it leaves out."""

import json

import pytest
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from yade_mcp.knowledge.loader import APILoader
from yade_mcp.tools import browse_doc


async def _call(arguments):
    mcp = FastMCP("test")
    browse_doc.register(mcp)
    result = await mcp.call_tool("yade_browse_doc", arguments)
    content = result[0] if isinstance(result, tuple) else result
    return json.loads(content[0].text)


async def _browse(path=None):
    return await _call({"source": "python_api", "path": path})


# -- the source parameter ------------------------------------------------------


async def test_source_is_required():
    with pytest.raises(ToolError):
        await _call({"path": "engine"})


async def test_source_that_is_not_served_is_refused():
    with pytest.raises(ToolError):
        await _call({"source": "tutorials"})


# -- listings ------------------------------------------------------------------


async def test_top_level_lists_the_categories_with_the_leaves_below_each():
    data = (await _browse())["data"]

    assert list(data) == ["entries"]
    by_name = {e["name"]: e for e in data["entries"]}
    assert {"engine", "functor", "material", "shape", "module"} <= set(by_name)
    assert all(set(e) == {"name", "description", "count"} for e in data["entries"])
    assert by_name["engine"]["count"] > 50


async def test_response_carries_no_echo_and_no_counts_of_its_own_entries():
    data = (await _browse("engine.GlobalEngine"))["data"]

    assert set(data) == {"path", "doc", "entries"}
    assert data["path"] == "engine.GlobalEngine"
    allowed = {"name", "description", "count", "signature"}
    assert all(set(e) <= allowed for e in data["entries"])


async def test_count_marks_a_sub_tree_and_says_how_many_leaves_it_has():
    data = (await _browse("engine.GlobalEngine"))["data"]
    by_name = {e["name"]: e for e in data["entries"]}

    assert "count" not in by_name["NewtonIntegrator"]
    below = (await _browse("engine.GlobalEngine.Collider"))["data"]["entries"]
    assert by_name["Collider"]["count"] == sum(e.get("count", 1) for e in below)


async def test_listing_description_is_one_sentence():
    entries = (await _browse("engine.GlobalEngine"))["data"]["entries"]
    by_name = {e["name"]: e for e in entries}

    assert by_name["Collider"]["description"] == "Abstract class for finding spatial collisions between bodies."
    assert all(len(e.get("description", "")) <= 164 for e in entries)
    # Cut at a word, and marked as cut.
    long = by_name["PeriodicEngine"]["description"]
    assert long.endswith(" ...") and not long[:-4].endswith(" ")


async def test_module_category_lists_the_modules():
    names = {e["name"] for e in (await _browse("module"))["data"]["entries"]}
    assert {"utils", "pack", "geom", "gridpfacet", "plot", "export", "ymport", "minieigenHP"} <= names


async def test_module_node_holds_its_doc_its_classes_and_its_functions():
    data = (await _browse("module.pack"))["data"]

    assert data["doc"]["module"] == "yade.pack"
    assert set(data["doc"]) == {"module", "description"}  # functions and classes are the entries
    by_name = {e["name"]: e for e in data["entries"]}
    assert "signature" not in by_name["SpherePack"]
    assert by_name["randomDensePack"]["signature"].startswith("pack.randomDensePack(")
    assert sum("signature" in e for e in (await _browse("module.utils"))["data"]["entries"]) > 100


async def test_module_count_includes_its_functions():
    by_name = {e["name"]: e for e in (await _browse("module"))["data"]["entries"]}
    assert by_name["pack"]["count"] == len((await _browse("module.pack"))["data"]["entries"])


async def test_module_node_lists_its_variables_after_its_functions():
    data = (await _browse("module.plot"))["data"]

    assert set(data["doc"]) == {"module", "description"}  # the variables are entries, not part of the doc
    by_name = {e["name"]: e for e in data["entries"]}
    assert by_name["plots"]["type"] == "dict"
    assert "signature" not in by_name["plots"]
    assert "type" not in by_name["addData"]
    kinds = ["type" in e for e in data["entries"] if "signature" in e or "type" in e]
    assert kinds == sorted(kinds)  # functions first, then variables
    modules = {e["name"]: e for e in (await _browse("module"))["data"]["entries"]}
    assert modules["plot"]["count"] == len(data["entries"])  # the variables count as leaves


async def test_variable_path_returns_its_full_documentation():
    data = (await _browse("module.plot.plots"))["data"]

    assert set(data) == {"path", "doc"}
    assert set(data["doc"]) == {"type", "default", "description", "module"}
    assert data["doc"]["module"] == "yade.plot"
    assert data["doc"]["description"].startswith("dictionary x-name -> (yspec,...)")
    # The default is what the source assigns, whatever the session: live depends on the display.
    assert (await _browse("module.plot.live"))["data"]["doc"]["default"] == "True if yade.runtime.hasDisplay else False"


async def test_nothing_is_below_a_variable():
    result = await _browse("module.plot.plots.keys")

    assert result["ok"] is False
    assert "is a variable" in result["error"]["message"]


# -- docs ----------------------------------------------------------------------


async def test_function_path_returns_its_full_documentation():
    data = (await _browse("module.pack.randomDensePack"))["data"]

    assert set(data) == {"path", "doc"}
    assert set(data["doc"]) == {"signature", "description", "module"}
    assert data["doc"]["module"] == "yade.pack"
    assert ":param predicate:" in data["doc"]["description"]


async def test_class_doc_leaves_out_what_the_path_says():
    doc = (await _browse("engine.GlobalEngine.NewtonIntegrator"))["data"]["doc"]

    assert not {"name", "category", "parent"} & set(doc)
    assert {"damping", "gravity"} <= {a["name"] for a in doc["attributes"]}


async def test_parent_is_kept_where_the_path_does_not_say_it():
    doc = (await _browse("module.pack.inCylinder"))["data"]["doc"]

    assert doc["parent"] == "Predicate"
    assert doc["constructors"] == ["inCylinder((Vector3)centerBottom, (Vector3)centerTop, (float)radius)"]


async def test_members_of_the_category_root_are_given_by_name():
    doc = (await _browse("engine.GlobalEngine.NewtonIntegrator"))["data"]["doc"]

    assert doc["inherited"] == {"Engine": ["dead", "ompThreads", "label", "execTime", "execCount", "timingDeltas"]}
    assert not {"dead", "ompThreads"} & {a["name"] for a in doc["attributes"]}


async def test_members_of_the_classes_in_between_stay_in_full():
    doc = (await _browse("material.ElastMat.FrictMat"))["data"]["doc"]

    by_name = {a["name"]: a for a in doc["attributes"]}
    assert by_name["young"]["inherited_from"] == "ElastMat"
    assert by_name["young"]["description"].startswith("elastic modulus")
    assert "density" in doc["inherited"]["Material"]
    assert "density" not in by_name


async def test_serializable_members_are_documented_once():
    doc = (await _browse("engine.GlobalEngine.NewtonIntegrator"))["data"]["doc"]
    assert "methods" not in doc  # only dict() and updateAttrs(), which every class has

    own = (await _browse("runtime.Serializable"))["data"]["doc"]
    assert {m["name"] for m in own["methods"]} == {"dict", "updateAttrs"}


async def test_every_inherited_name_is_documented_at_the_root_class_path():
    for category in ("engine", "functor", "material", "shape", "state", "igeom", "iphys", "bound"):
        root = APILoader.category_root(category)
        doc = (await _browse(f"{category}.{root}"))["data"]["doc"]
        own = {m["name"] for key in ("attributes", "methods") for m in doc.get(key, [])}
        assert own, f"{category}.{root} documents nothing"
        assert "inherited" not in doc

        for name in APILoader.load_index()["categories"][category]["classes"]:
            if name == root:
                continue
            shown = APILoader.present_class(category, APILoader.load_class(category, name), above="")
            assert set(shown.get("inherited", {}).get(root, [])) <= own, name


async def test_class_with_subclasses_shows_its_own_full_documentation():
    # CohFrictMat has a subclass, so it is a tree node with no leaf path.
    data = (await _browse("material.ElastMat.FrictMat.CohFrictMat"))["data"]

    assert data["doc"]["description"].startswith("Material description extending FrictMat")
    assert {"momentRotationLaw", "etaRoll", "alphaKr"} <= {a["name"] for a in data["doc"]["attributes"]}
    assert "CohFrictMatSeg" in {e["name"] for e in data["entries"]}


# -- errors --------------------------------------------------------------------


async def test_unknown_name_reports_where_the_path_broke_and_what_is_there():
    result = await _browse("module.geom.facetTorus")

    assert result["ok"] is False
    assert result["error"]["code"] == "invalid_path"
    assert result["error"]["details"]["path"] == "module.geom"
    assert "facetCylinder" in result["error"]["details"]["available"]


async def test_unknown_category_lists_the_categories():
    result = await _browse("nonsense")

    assert result["ok"] is False
    assert "engine" in result["error"]["details"]["available"]
