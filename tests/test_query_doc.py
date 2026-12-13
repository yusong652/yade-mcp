"""yade_query_doc: what a hit holds, and when a hit names its source."""

import json

from mcp.server.fastmcp import FastMCP

from yade_mcp.tools import browse_doc, query_doc


async def _call(tool, arguments):
    mcp = FastMCP("test")
    browse_doc.register(mcp)
    query_doc.register(mcp)
    result = await mcp.call_tool(tool, arguments)
    content = result[0] if isinstance(result, tuple) else result
    return json.loads(content[0].text)


async def test_hit_holds_a_path_one_sentence_and_nothing_derivable():
    data = (await _call("yade_query_doc", {"query": "newton integrator", "source": "python_api"}))["data"]

    assert list(data) == ["entries"]
    assert all(set(e) <= {"path", "description", "signature"} for e in data["entries"])
    hit = next(e for e in data["entries"] if e["path"] == "engine.GlobalEngine.NewtonIntegrator")
    assert hit["description"].startswith("Engine integrating newtonian motion equations")


async def test_function_hit_carries_its_signature():
    data = (await _call("yade_query_doc", {"query": "randomDensePack", "source": "python_api", "limit": 3}))["data"]

    assert len(data["entries"]) == 3
    top = data["entries"][0]
    assert top["path"] == "module.pack.randomDensePack"
    assert top["signature"].startswith("pack.randomDensePack(")


async def test_hits_name_their_source_only_when_every_tree_is_searched():
    across = (await _call("yade_query_doc", {"query": "friction material"}))["data"]["entries"]
    within = (await _call("yade_query_doc", {"query": "friction material", "source": "python_api"}))["data"]["entries"]

    assert across and all(e["source"] == "python_api" for e in across)
    assert all("source" not in e for e in within)
    assert [e["path"] for e in across] == [e["path"] for e in within]


async def test_every_hit_path_browses():
    for query in ("contact force", "sphere", "triaxial stress", "plot"):
        for hit in (await _call("yade_query_doc", {"query": query, "limit": 20}))["data"]["entries"]:
            result = await _call("yade_browse_doc", {"source": hit["source"], "path": hit["path"]})
            assert result["ok"] is True, hit["path"]


async def test_hint_comes_only_when_nothing_matched():
    data = (await _call("yade_query_doc", {"query": "xyznonexistentterm123"}))["data"]

    assert data["entries"] == []
    assert "hint" in data
