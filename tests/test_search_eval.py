"""The query set of scripts/search_eval: every entry is well formed and asks for a path that exists.

The ranks themselves are not tested: run.py measures them, and a miss is a finding.
"""

import importlib
import sys
from pathlib import Path

import pytest

SEARCH_EVAL = Path(__file__).resolve().parent.parent / "scripts" / "search_eval"


@pytest.fixture(scope="module")
def run():
    sys.path.insert(0, str(SEARCH_EVAL))
    try:
        yield importlib.import_module("run")
    finally:
        sys.path.remove(str(SEARCH_EVAL))
        for name in ("run", "queries"):
            sys.modules.pop(name, None)


def test_every_wanted_path_is_in_the_corpus(run):
    # A refresh that renames or drops a document must not leave a query asking for it.
    assert run.unknown_wants() == []


def test_entries_are_well_formed(run):
    entries = run.queries.QUERIES
    assert entries
    for entry in entries:
        assert entry["query"].strip() == entry["query"] != ""
        assert entry["want"], entry["query"]
        assert entry["source"] in (None, "python_api", "manual", "examples"), entry["query"]
        assert entry["kind"].split("/")[0] in ("typical", "edge"), entry["query"]
    asked = [(entry["query"], entry["source"]) for entry in entries]
    assert len(asked) == len(set(asked)), "the same query twice for one source"


def test_a_want_is_the_end_of_a_path_at_a_separator(run):
    assert run.matches("material.ElastMat.FrictMat", "FrictMat")
    assert not run.matches("material.ElastMat.FrictMat.CohFrictMat", "FrictMat")
    assert not run.matches("material.ElastMat.FrictMat", "Mat")  # not the end of a name
    assert run.matches("formulation/Motion integration/Numerical damping", "Motion integration/Numerical damping")
    assert run.matches("capillaryLaplaceYoung/triaxCapillarityDelaunay.py", "re:triax")
