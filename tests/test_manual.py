"""The manual source: the shipped tree, and yade_browse_doc / yade_query_doc over it."""

import json
import re

import pytest
from mcp.server.fastmcp import FastMCP

from yade_mcp.knowledge.manual import ManualLoader
from yade_mcp.tools import browse_doc, query_doc

# YADE's potentialparticles.rst has one :yref:` that is never closed.
UNCLOSED_UPSTREAM = {"potentialparticles/Shape definition of a PP and a PB"}

ROLE = re.compile(r":[a-zA-Z]+:`")
TARGET = re.compile(r"^\s*\.\. _[^:`]+:\s*$", re.M)
FIGURE = re.compile(r"\.\. (?:figure|image)::")


async def _call(tool, arguments):
    mcp = FastMCP("test")
    browse_doc.register(mcp)
    query_doc.register(mcp)
    result = await mcp.call_tool(tool, arguments)
    content = result[0] if isinstance(result, tuple) else result
    return json.loads(content[0].text)


async def _browse(path=None):
    return await _call("yade_browse_doc", {"source": "manual", "path": path})


# -- the shipped tree ----------------------------------------------------------


def test_index_records_the_commit_the_manual_was_read_at():
    assert re.fullmatch(r"[0-9a-f]{40}", ManualLoader.load_index()["commit"])


def test_manual_holds_the_files_and_their_sections():
    nodes = ManualLoader.walk()

    assert [names[0] for names, _ in nodes if len(names) == 1] == ManualLoader.load_index()["files"]
    assert {"introduction", "formulation", "user"} <= {names[0] for names, _ in nodes}
    assert len(nodes) > 200


def test_no_title_holds_the_path_separator():
    assert [names for names, _ in ManualLoader.walk() if "/" in names[-1]] == []


def test_no_text_carries_markup_only_a_rendered_page_can_use():
    left = [
        "/".join(names)
        for names, node in ManualLoader.walk()
        if ROLE.search(node["text"]) or TARGET.search(node["text"]) or FIGURE.search(node["text"])
    ]
    assert set(left) == UNCLOSED_UPSTREAM


def test_every_label_leads_to_a_section_that_browses():
    labels = ManualLoader.load_index()["labels"]

    assert labels["sect-motion-integration"] == "formulation/Motion integration"
    for label, path in labels.items():
        resolved = ManualLoader.resolve_path(path)
        assert "error" not in resolved and "/".join(resolved["segments"]) == path, label


# -- browse --------------------------------------------------------------------


async def test_top_level_lists_the_files_by_name_with_their_titles():
    data = (await _browse())["data"]

    assert list(data) == ["entries"]
    by_name = {e["name"]: e for e in data["entries"]}
    assert by_name["mpy"]["description"] == "MPI parallelization"
    assert by_name["formulation"]["description"] == "DEM formulation"
    assert all(set(e) == {"name", "description", "count"} for e in data["entries"])


async def test_section_holds_its_own_text_and_lists_its_subsections():
    data = (await _browse("user/Scene construction/Base engines/Functors choice"))["data"]

    assert set(data) == {"path", "text", "entries"}
    assert data["text"].startswith("In the above example, we omited functors")
    assert [e["name"] for e in data["entries"]][:4] == ["Bo1 functors", "Ig2 functors", "Ip2 functors", "Law2 functor(s)"]
    # The subsections' text is theirs, not the parent's.
    assert "InsertionSortCollider" not in data["text"]


async def test_entry_carries_only_a_name_and_the_leaves_below():
    entries = (await _browse("user"))["data"]["entries"]

    assert all(set(e) <= {"name", "count"} for e in entries)
    by_name = {e["name"]: e for e in entries}
    below = (await _browse("user/Postprocessing"))["data"]["entries"]
    assert by_name["Postprocessing"]["count"] == sum(e.get("count", 1) for e in below)
    assert "count" not in by_name["Extending Yade"]


async def test_leaf_section_is_text_alone():
    data = (await _browse("formulation/Motion integration/Numerical damping"))["data"]

    assert set(data) == {"path", "text"}
    assert ".. math::" in data["text"]  # formulas stay as written


async def test_path_matches_whatever_the_case_and_punctuation():
    exact = "formulation/Motion integration/Stability considerations/Estimation of $\\Dtcr$ by wave propagation speed"
    for path in (
        "FORMULATION/motion integration/stability considerations/estimation of dtcr by wave propagation speed",
        " formulation / Motion integration / Stability considerations / Estimation of $\\Dtcr$ by wave propagation speed/",
    ):
        assert (await _browse(path))["data"]["path"] == exact


async def test_reference_in_the_text_is_a_path_that_browses():
    text = (await _browse("user/Scene construction/Base engines/Functors choice"))["data"]["text"]

    path = re.search(r"As explained in `([^`]+)`", text).group(1)
    assert path.startswith("introduction/")
    assert (await _browse(path))["ok"] is True


async def test_unknown_section_reports_where_the_path_broke_and_what_is_there():
    result = await _browse("user/Scene construction/No such section/x")

    assert result["ok"] is False
    assert result["error"]["code"] == "invalid_path"
    assert result["error"]["details"]["path"] == "user/Scene construction"
    assert "Base engines" in result["error"]["details"]["available"]


async def test_unknown_file_lists_the_files():
    result = await _browse("nonsense")

    assert result["ok"] is False
    assert "path" not in result["error"]["details"]
    assert "formulation" in result["error"]["details"]["available"]


# -- query ---------------------------------------------------------------------


async def test_manual_hit_is_a_path_alone():
    data = (await _call("yade_query_doc", {"query": "functors choice", "source": "manual"}))["data"]

    assert data["entries"]
    assert all(set(e) == {"path"} for e in data["entries"])
    assert "user/Scene construction/Base engines/Functors choice" in [e["path"] for e in data["entries"]]


async def test_search_over_every_tree_ranks_both_together_and_names_the_source():
    hits = (await _call("yade_query_doc", {"query": "numerical damping"}))["data"]["entries"]

    assert {"manual", "python_api"} <= {e["source"] for e in hits}
    assert hits[0] == {"path": "formulation/Motion integration/Numerical damping", "source": "manual"}


async def test_class_name_still_finds_the_class_first():
    hits = (await _call("yade_query_doc", {"query": "NewtonIntegrator"}))["data"]["entries"]
    assert hits[0]["path"] == "engine.GlobalEngine.NewtonIntegrator" and hits[0]["source"] == "python_api"


@pytest.mark.parametrize("query", ["time step", "periodic boundary", "sphere packing", "clump"])
async def test_every_hit_path_browses(query):
    for hit in (await _call("yade_query_doc", {"query": query, "limit": 20}))["data"]["entries"]:
        result = await _call("yade_browse_doc", {"source": hit["source"], "path": hit["path"]})
        assert result["ok"] is True, hit["path"]
