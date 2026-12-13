"""The examples source: the shipped tree, and yade_browse_doc / yade_query_doc over it."""

import json
import re

import pytest
from mcp.server.fastmcp import FastMCP

from yade_mcp.contracts import MAX_RESPONSE_CHARS
from yade_mcp.knowledge.examples import ExamplesLoader
from yade_mcp.knowledge.loader import DOCS_ROOT
from yade_mcp.knowledge.manual import ManualLoader
from yade_mcp.tools import browse_doc, query_doc


async def _call(tool, arguments):
    mcp = FastMCP("test")
    browse_doc.register(mcp)
    query_doc.register(mcp)
    result = await mcp.call_tool(tool, arguments)
    content = result[0] if isinstance(result, tuple) else result
    return json.loads(content[0].text)


async def _browse(path=None):
    return await _call("yade_browse_doc", {"source": "examples", "path": path})


async def _query(query, **arguments):
    return (await _call("yade_query_doc", {"query": query, **arguments}))["data"]["entries"]


# -- the shipped tree ----------------------------------------------------------


def test_examples_are_read_at_the_commit_the_manual_is():
    commit = ExamplesLoader.load_index()["commit"]

    assert re.fullmatch(r"[0-9a-f]{40}", commit)
    assert commit == ManualLoader.load_index()["commit"]


def test_tree_holds_the_scripts_of_yade():
    scripts = ExamplesLoader.walk_scripts()

    assert len(scripts) > 300
    assert all(names[-1].endswith(".py") for names, _ in scripts)
    assert all(set(script) <= {"name", "header", "uses", "code"} for _, script in scripts)
    assert {"pfacet/gts-pfacet.py", "triax-tutorial/script-session1.py", "billiard.py"} <= {
        "/".join(names) for names, _ in scripts
    }


def test_script_is_kept_as_yade_has_it():
    script = dict(("/".join(names), script) for names, script in ExamplesLoader.walk_scripts())["spheresFactory.py"]

    assert script["code"].startswith('# -*- encoding=utf-8 -*-\n"""Simple script which shows how to create an inlet.')
    assert script["header"] == "Simple script which shows how to create an inlet."
    assert "\t" in "".join(s["code"] for _, s in ExamplesLoader.walk_scripts())  # indentation untouched


def test_every_name_a_script_uses_is_in_the_python_api():
    known = set()
    for path in DOCS_ROOT.rglob("*.json"):
        doc = json.loads(path.read_text(encoding="utf-8"))
        known.add(doc.get("name", path.stem))
        known.update(function["name"] for function in doc.get("functions", []))

    used = {name for _, script in ExamplesLoader.walk_scripts() for name in script["uses"]}
    assert used and used <= known


def test_every_script_fits_in_a_response():
    longest = max(len(json.dumps(script["code"])) for _, script in ExamplesLoader.walk_scripts())
    assert longest < MAX_RESPONSE_CHARS // 2


# -- browse --------------------------------------------------------------------


async def test_top_level_lists_directories_with_their_scripts_counted_and_scripts_with_their_own_words():
    data = (await _browse())["data"]

    assert set(data) == {"entries", "files"}
    by_name = {e["name"]: e for e in data["entries"]}
    assert by_name["pfacet"] == {"name": "pfacet", "count": 4}
    assert by_name["spheresFactory.py"] == {
        "name": "spheresFactory.py",
        "description": "Simple script which shows how to create an inlet.",
    }
    assert sum(e.get("count", 1) for e in data["entries"]) == len(ExamplesLoader.walk_scripts())


async def test_directory_lists_its_scripts_and_names_the_files_beside_them():
    data = (await _browse("pfacet"))["data"]

    assert set(data) == {"path", "entries", "files"}
    assert [e["name"] for e in data["entries"]] == [
        "gts-pfacet.py",
        "mesh-pfacet.py",
        "pfacetcreators.py",
        "pFacets_grids_spheres_interacting.py",
    ]
    assert data["files"] == ["box.gts", "octahedron.gts", "sphere.gts", "sphere.mesh"]
    # A script that says nothing of itself gets no description: none is written for it.
    assert data["entries"][0] == {"name": "gts-pfacet.py"}


async def test_directory_with_a_readme_holds_it_as_text():
    data = (await _browse("levelSet"))["data"]

    assert data["text"].startswith("These scripts aim to illustrate")
    assert "discharge.py" in [e["name"] for e in data["entries"]]


async def test_script_is_its_code_alone():
    data = (await _browse("pfacet/gts-pfacet.py"))["data"]

    assert set(data) == {"path", "code"}
    assert "Bo1_PFacet_Aabb()" in data["code"]
    assert data["code"].startswith("# -*- encoding=utf-8 -*-\n")


async def test_path_is_taken_as_yade_cites_it_whatever_the_case():
    for path in ("examples/pfacet/gts-pfacet.py", "PFACET/GTS-PFacet.py", " pfacet / gts-pfacet.py "):
        assert (await _browse(path))["data"]["path"] == "pfacet/gts-pfacet.py"


async def test_data_table_is_named_among_the_files_and_not_served():
    where = "FluidCouplingVANS1D/validations/DEMCoupling/Maurinetal2016_r2d6s2"
    data = (await _browse(where))["data"]

    assert data["files"] == ["DATAr2d6s2_Maurinetal2016.py"]
    assert (await _browse(where + "/DATAr2d6s2_Maurinetal2016.py"))["ok"] is False


async def test_unknown_entry_reports_where_the_path_broke_and_what_is_there():
    result = await _browse("pfacet/no-such.py")

    assert result["ok"] is False
    assert result["error"]["code"] == "invalid_path"
    assert result["error"]["details"]["path"] == "pfacet"
    assert "gts-pfacet.py" in result["error"]["details"]["available"]


async def test_nothing_is_below_a_script():
    result = await _browse("pfacet/gts-pfacet.py/more")

    assert result["ok"] is False
    assert result["error"]["details"] == {"path": "pfacet/gts-pfacet.py"}


# -- query ---------------------------------------------------------------------


async def test_hit_is_the_path_and_the_scripts_own_first_sentence():
    hits = await _query("inlet factory", source="examples")

    assert {"path": "spheresFactory.py", "description": "Simple script which shows how to create an inlet."} in hits
    assert all(set(hit) <= {"path", "description"} for hit in hits)


@pytest.mark.parametrize(
    "name",
    [
        "TriaxialStressController",
        "Law2_ScGeom_MindlinPhys_Mindlin",
        "Bo1_PFacet_Aabb",
        "HelixEngine",
        "randomDensePack",
    ],
)
async def test_yade_name_asked_of_the_examples_finds_the_scripts_that_use_it(name):
    users = {"/".join(names) for names, script in ExamplesLoader.walk_scripts() if name in script["uses"]}
    hits = [hit["path"] for hit in await _query(name, source="examples", limit=10)]

    assert users
    assert set(hits[: min(len(users), 10)]) <= users


async def test_class_name_asked_of_every_tree_finds_the_class_before_the_scripts():
    hits = await _query("NewtonIntegrator")

    assert hits[0]["path"] == "engine.GlobalEngine.NewtonIntegrator" and hits[0]["source"] == "python_api"
    assert sum(hit["source"] == "examples" for hit in hits) < len(hits) / 2


async def test_topic_asked_of_every_tree_brings_scripts_beside_the_other_sources():
    hits = await _query("periodic boundary")

    assert {"examples", "manual"} <= {hit["source"] for hit in hits}


@pytest.mark.parametrize("query", ["triaxial test", "clump", "capillary bridge", "FrictMat"])
async def test_every_hit_path_browses(query):
    for hit in await _query(query, limit=20):
        result = await _call("yade_browse_doc", {"source": hit["source"], "path": hit["path"]})
        assert result["ok"] is True, hit["path"]


async def test_words_of_a_topic_are_not_taken_for_yade_names():
    # sphere() and box() are module functions that many scripts call; "facet box" asks for neither.
    hits = await _query("facet box", source="examples", limit=3)

    assert hits[0]["path"] == "test/facet-box.py"


async def test_name_may_come_with_its_module():
    users = {"/".join(names) for names, script in ExamplesLoader.walk_scripts() if "randomDensePack" in script["uses"]}
    hits = [hit["path"] for hit in await _query("pack.randomDensePack", source="examples", limit=5)]

    assert set(hits) <= users
