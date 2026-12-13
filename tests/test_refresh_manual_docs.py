"""The manual build (scripts/refresh_docs/manual.py): sections, labels and the text cleanup."""

import importlib
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"

RST = """\
.. _chapter-demo:

************
Demo chapter
************
Text of the chapter, see :ref:`sect-second`.

First part
==========

.. _fig-one:

.. figure:: fig/one.png
   :width: 8cm

   Caption of the figure, with :yref:`Sphere`.

Body of the first part.

.. comment that a rendered page does not show
   on two lines

Deeper
------
A :yref:`radius<Sphere.radius>` of :math:`r` in :eq:`eq-one`, from :ysrc:`pkg/common/Sphere.hpp`.

.. math:: a=b
   :label: eq-one

.. _sect-second:

Second part
===========
See :ref:`the figure<fig-one>`, :ref:`sect-elsewhere` and :ref:`there<sect-elsewhere>`.

Short underline
====
Text.
"""


@pytest.fixture(scope="module")
def manual():
    sys.path.insert(0, str(SCRIPTS))
    try:
        yield importlib.import_module("refresh_docs.manual")
    finally:
        sys.path.remove(str(SCRIPTS))
        for name in [n for n in sys.modules if n == "refresh_docs" or n.startswith("refresh_docs.")]:
            del sys.modules[name]


@pytest.fixture(scope="module")
def built(manual):
    tree = manual.build_tree("demo", RST)
    where = manual.label_map([tree])
    return manual, where, manual.render(tree, where)


def _titles(node):
    return [child["title"] for child in node["sections"]]


def test_sections_nest_as_the_headings_do(built):
    _, _, doc = built

    assert doc["title"] == "Demo chapter"
    assert _titles(doc) == ["First part", "Second part", "Short underline"]
    assert _titles(doc["sections"][0]) == ["Deeper"]


def test_text_of_a_section_stops_at_its_first_subsection(built):
    _, _, doc = built

    first = doc["sections"][0]
    assert "Body of the first part." in first["text"]
    assert "radius" not in first["text"]
    assert first["sections"][0]["text"].startswith("A radius of $r$")


def test_label_leads_to_the_section_it_stands_above_or_inside(built):
    _, where, _ = built

    assert where == {
        "chapter-demo": "demo",
        "fig-one": "demo/First part",
        "sect-second": "demo/Second part",
    }


def test_reference_reads_as_the_manual_path(built):
    _, _, doc = built

    assert doc["text"] == "Text of the chapter, see `demo/Second part`."
    second = doc["sections"][1]["text"]
    assert "the figure (`demo/First part`)" in second


def test_reference_out_of_the_manual_keeps_its_words(built):
    _, _, doc = built

    assert doc["sections"][1]["text"] == "See the figure (`demo/First part`), sect-elsewhere and there."


def test_roles_read_as_text(built):
    _, _, doc = built

    assert doc["sections"][0]["sections"][0]["text"].startswith(
        "A radius of $r$ in (eq-one), from pkg/common/Sphere.hpp."
    )


def test_figure_leaves_its_caption(built):
    _, _, doc = built

    text = doc["sections"][0]["text"]
    assert "Figure: Caption of the figure, with Sphere." in text
    assert "fig/one.png" not in text and ":width:" not in text


def test_targets_and_comments_are_dropped(built):
    _, _, doc = built

    whole = doc["text"] + "".join(s["text"] for s in doc["sections"]) + doc["sections"][0]["sections"][0]["text"]
    assert ".. _" not in whole
    assert "comment that" not in whole and "on two lines" not in whole


def test_formula_keeps_its_label(built):
    _, _, doc = built

    assert ".. math:: a=b\n   :label: eq-one" in doc["sections"][0]["sections"][0]["text"]


def test_code_lists_and_tables_stay_as_written(manual):
    body = [
        "Run it::",
        "",
        "    O.run(100)",
        "    ----",
        "",
        "* one",
        "* two",
        "",
        "=====  =====",
        "a      b",
        "=====  =====",
    ]
    assert manual.clean_body(body) == "\n".join(body)


def test_table_border_is_not_a_heading(manual):
    # A heading stands after a blank line; a row of a drawing or a table does not.
    text = "Title\n=====\n\n=====  =====\na      b\n=====  =====\n\nfirst row\nsecond row\n=====\n"
    sections = manual.split_sections(text)
    assert [s["title"] for s in sections[1:]] == ["Title"]
    assert sections[1]["lines"][-4:] == ["first row", "second row", "=====", ""]


def test_suppressed_ipython_statements_are_dropped(manual):
    body = [".. ipython::", "", "    @suppress", "    Yade [0]: from math import *", "", "    Yade [1]: pi"]
    assert manual.clean_body(body) == ".. ipython::\n\n    Yade [1]: pi"
    assert manual.clean_body(body[:4]) == ""


def test_sections_that_only_say_where_to_ask_are_left_out(manual):
    tree = manual.build_tree("user", "Manual\n======\n\nWiki\n----\nlink\n\nCrashes\n-------\ntext\n")
    assert [child["title"] for child in tree["sections"]] == ["Crashes"]


def test_title_that_cannot_be_a_path_segment_stops_the_build(manual):
    tree = manual.build_tree("demo", "Demo\n====\n\nInput/output\n------------\ntext\n")
    with pytest.raises(SystemExit, match="'/' in title"):
        manual.check([tree])

    tree = manual.build_tree("demo", "Demo\n====\n\nTime step\n---------\na\n\nTime-step\n---------\nb\n")
    with pytest.raises(SystemExit, match="reads like"):
        manual.check([tree])


def test_build_writes_one_document_per_file_and_the_index(manual, monkeypatch):
    monkeypatch.setattr(manual, "FILES", ("demo",))
    documents = manual.build({"demo": RST}, "abc123")

    assert set(documents) == {"demo.json", "index.json"}
    assert documents["index.json"]["commit"] == "abc123"
    assert documents["index.json"]["files"] == ["demo"]
    assert documents["index.json"]["labels"]["sect-second"] == "demo/Second part"
    assert set(documents["demo.json"]) == {"title", "text", "sections"}
