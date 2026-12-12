"""The shipped knowledge base itself: what no description in it may contain.

Each check is a way an earlier scrape went wrong and stayed unnoticed in the
tree for months, because nothing read all of it.
"""

import json
import re
from pathlib import Path

import pytest

DOCS_ROOT = Path(__file__).resolve().parent.parent / "src" / "yade_mcp" / "knowledge" / "resources" / "python_api_docs"

# YADE's own docstring ends with an ellipsis ("...probably should be moved to
# Ip2_CohFrictMat_CohFrictMat_CohFrictPhys...").
ENDS_WITH_ELLIPSIS_UPSTREAM = {"creep_viscosity"}

DIRECTIVE = re.compile(r"\.\. [\w-]+::")
ROLE = re.compile(r"\b(?:yref|ysrc|ref|doc|math|obj|class):\s?`")
MEMORY_ADDRESS = re.compile(r"\bat 0x[0-9a-f]{4,}")


def _descriptions():
    """(where, text) of every description in the tree."""
    for path in sorted(DOCS_ROOT.glob("*/*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        where = f"{path.parent.name}/{path.stem}"
        yield where, "", doc.get("description") or ""
        for key in ("attributes", "methods", "functions"):
            for item in doc.get(key) or []:
                yield f"{where}.{item['name']}", item["name"], item.get("description") or ""


@pytest.fixture(scope="module")
def descriptions():
    found = list(_descriptions())
    assert len(found) > 9000  # the tree is there: classes, attributes, methods, functions
    return found


def test_no_description_is_cut_short(descriptions):
    # An early scrape kept ~300 characters and "..."; another cut at the first :yref:.
    cut = [
        where
        for where, name, text in descriptions
        if text.rstrip().endswith("...") and name not in ENDS_WITH_ELLIPSIS_UPSTREAM
    ]
    assert cut == []


def test_no_description_carries_a_directive_marker(descriptions):
    # ".. note:: x" reads "Note: x"; the marker itself is of no use to a reader of text.
    assert [where for where, _, text in descriptions if DIRECTIVE.search(text)] == []


def test_no_description_carries_a_cross_reference_role(descriptions):
    # YADE has one unclosed :yref:` in VTKRecorder.recorders; nothing else may remain.
    left = [where for where, _, text in descriptions if ROLE.search(text)]
    assert left == ["engine/VTKRecorder.recorders"]


def test_formulas_keep_their_backslashes(descriptions):
    # The cleaner used to strip every backslash: "$\rho$" read "$ rho$".
    drag = next(text for where, _, text in descriptions if where == "engine/DragEngine")
    assert "$\\rho$" in drag
    assert "\\frac{1}{2}\\rho|\\vec{v}|^2 C_d A" in drag


def test_no_description_records_the_machine_that_scraped_it(descriptions):
    assert [where for where, _, text in descriptions if MEMORY_ADDRESS.search(text) or "/home/" in text] == []


def test_category_of_a_doc_is_the_tree_it_sits_in():
    # Docs carried a coarser label of their own ("engines" for every functor,
    # "bodies" for ForceContainer), which search results showed as the category.
    wrong = []
    for path in sorted(DOCS_ROOT.glob("*/*.json")):
        category = json.loads(path.read_text(encoding="utf-8")).get("category")
        if category != path.parent.name:
            wrong.append(f"{path.parent.name}/{path.stem}: {category}")
    assert wrong == []


def test_force_container_says_what_it_is():
    doc = json.loads((DOCS_ROOT / "runtime" / "ForceContainer.json").read_text(encoding="utf-8"))
    assert "O.forces" in doc["description"]


def test_notes_and_warnings_are_kept():
    kinematic = json.loads((DOCS_ROOT / "engine" / "KinematicEngine.json").read_text(encoding="utf-8"))
    splitter = json.loads((DOCS_ROOT / "engine" / "PolyhedraSplitter.json").read_text(encoding="utf-8"))

    assert "Note: Derived classes should override the apply" in kinematic["description"]
    assert "Warning: PolyhedraSplitter returns different results depending on CGAL version" in splitter["description"]
