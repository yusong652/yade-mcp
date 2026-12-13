"""The examples build (scripts/refresh_docs/examples.py): the tree, what a script says of itself, what it uses."""

import importlib
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"

NAMES = ({"Sphere", "FrictMat", "NewtonIntegrator"}, {"sphere", "randomDensePack"})

DROP = """# -*- encoding=utf-8 -*-
# 2020 (c) Somebody <somebody@example.org>

# Two spheres, the free one dropped onto the fixed one.
# Run it with yade drop.py

from yade import pack
O.materials.append(FrictMat(young=1e7))
O.bodies.append(sphere((0, 0, 0), 1))
O.engines = [NewtonIntegrator()]
"""

TREE = {
    "billiard.py": "print('loose script')\n",
    "list_of_examples.txt": None,
    "drop/drop.py": DROP,
    "drop/README": "How to run the drop.\n",
    "drop/mesh.gts": None,
    "drop/case/system/controlDict": None,
    "drop/deeper/post.py": '"""Plots what drop.py saved."""\n',
    "drop/deeper/table.dat": None,
    "Alpha/run.py": "x = 1\n",
}


@pytest.fixture(scope="module")
def examples():
    sys.path.insert(0, str(SCRIPTS))
    try:
        yield importlib.import_module("refresh_docs.examples")
    finally:
        sys.path.remove(str(SCRIPTS))
        for name in [n for n in sys.modules if n == "refresh_docs" or n.startswith("refresh_docs.")]:
            del sys.modules[name]


@pytest.fixture(scope="module")
def built(examples):
    texts = {path: text for path, text in TREE.items() if text is not None}
    assert sorted(examples.wanted(list(TREE))) == sorted(texts)
    return examples.build(list(TREE), texts, "abc123", NAMES)


# -- what a script says of itself ------------------------------------------------


def test_header_is_the_docstring(examples):
    assert examples.header('# -*- coding: utf-8 -*-\n"""Simple script.\n\nMore of it."""\nx = 1\n') == (
        "Simple script.\n\nMore of it."
    )


def test_header_is_else_the_first_paragraph_of_the_opening_comment(examples):
    assert examples.header(DROP) == "Two spheres, the free one dropped onto the fixed one.\nRun it with yade drop.py"


@pytest.mark.parametrize(
    "opening",
    [
        "#!/usr/bin/python",
        "# -*- encoding=utf-8 -*-",
        "#Author : Somebody, somebody@example.org",
        "# 2020 (c) Somebody",
        "# somebody_at_example.org *",
        "# Created by Somebody",
        "# This program is licensed under the terms of the GPL",
        "##########################",
        "# 30/10/2018",
    ],
)
def test_lines_that_say_nothing_of_the_script_are_passed_over(examples, opening):
    assert examples.header(opening + "\n# Drops one sphere onto another.\nx = 1\n") == "Drops one sphere onto another."


def test_credit_line_opening_a_docstring_is_passed_over(examples):
    text = '"""\nAuthor: Somebody <somebody@example.org>\nrun it to make the packing\n"""\n'
    assert examples.header(text) == "run it to make the packing"


def test_script_that_opens_with_code_has_no_header(examples):
    assert examples.header("from yade import pack\n# fill the box\npack.SpherePack()\n") == ""


def test_label_of_the_first_statement_is_no_header(examples):
    assert examples.header("# Import\nimport os\n") == ""


def test_python_2_script_still_gives_its_comment(examples):
    assert (
        examples.header("# Weak scalability of the mpy module.\nprint 'x'\n") == "Weak scalability of the mpy module."
    )


# -- what a script uses ----------------------------------------------------------


def test_uses_names_the_classes_and_the_called_functions(examples):
    assert examples.uses(DROP, *NAMES) == ["FrictMat", "NewtonIntegrator", "sphere"]


def test_name_in_a_comment_is_not_a_use(examples):
    assert examples.uses("# NewtonIntegrator comes later\nx = 1\n", *NAMES) == []


def test_function_name_is_a_use_only_where_it_is_called(examples):
    assert examples.uses("sphere = 3\n", *NAMES) == []
    assert examples.uses("pack.randomDensePack (pred)\n", *NAMES) == ["randomDensePack"]


def test_function_the_script_defines_itself_is_not_a_use(examples):
    assert examples.uses("def sphere(r):\n    return r\nsphere(1)\n", *NAMES) == []


def test_api_names_come_from_the_python_api_docs(examples, tmp_path):
    (tmp_path / "shape").mkdir()
    (tmp_path / "module").mkdir()
    (tmp_path / "index.json").write_text("{}", encoding="utf-8")
    (tmp_path / "shape" / "Sphere.json").write_text('{"name": "Sphere"}', encoding="utf-8")
    (tmp_path / "module" / "utils.json").write_text(
        '{"name": "utils", "functions": [{"name": "sphere"}]}', encoding="utf-8"
    )

    assert examples.api_names(str(tmp_path)) == ({"Sphere"}, {"sphere"})


# -- the tree --------------------------------------------------------------------


def test_one_document_per_top_level_entry_and_the_index(built):
    assert set(built) == {"Alpha.json", "billiard.py.json", "drop.json", "index.json"}
    assert built["index.json"] == {
        "commit": "abc123",
        "entries": ["Alpha", "billiard.py", "drop"],  # listed whatever the case
        "files": ["list_of_examples.txt"],
    }


def test_script_is_stored_as_it_is(built):
    drop = {entry["name"]: entry for entry in built["drop.json"]["entries"]}["drop.py"]

    assert drop["code"] == DROP
    assert drop["header"].startswith("Two spheres")
    assert drop["uses"] == ["FrictMat", "NewtonIntegrator", "sphere"]
    assert set(built["billiard.py.json"]) == {"name", "uses", "code"}  # no header: none is made up


def test_directory_carries_its_readme_and_names_its_other_files(built):
    drop = built["drop.json"]

    assert drop["text"] == "How to run the drop."
    # A folder with no script below is no entry: its files are the directory's.
    assert drop["files"] == ["case/system/controlDict", "mesh.gts"]
    assert [entry["name"] for entry in drop["entries"]] == ["deeper", "drop.py"]
    assert drop["entries"][0]["files"] == ["table.dat"]


def test_data_table_in_a_py_file_is_a_file_not_a_script(examples, monkeypatch):
    monkeypatch.setattr(examples, "DATA_TABLES", {"drop/table.py"})
    documents = examples.build(["drop/drop.py", "drop/table.py"], {"drop/drop.py": "x = 1\n"}, "abc", NAMES)

    assert documents["drop.json"]["files"] == ["table.py"]
    assert [entry["name"] for entry in documents["drop.json"]["entries"]] == ["drop.py"]


def test_two_names_that_differ_by_case_only_stop_the_build(examples):
    with pytest.raises(SystemExit, match="reads like"):
        examples.build(["a/Run.py", "a/run.py"], {"a/Run.py": "", "a/run.py": ""}, "abc", NAMES)
