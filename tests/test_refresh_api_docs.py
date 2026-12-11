"""Merge rules of scripts/refresh_api_docs.py (the knowledge-base scraper).

The script runs inside YADE; here ``yade.wrapper`` is stubbed so the pure
merge logic can be tested without it.
"""

import importlib.util
import sys
import types
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "refresh_api_docs.py"


@pytest.fixture(scope="module")
def scraper():
    stubs = {"yade": types.ModuleType("yade"), "yade.wrapper": types.ModuleType("yade.wrapper")}
    stubs["yade"].wrapper = stubs["yade.wrapper"]
    saved = {name: sys.modules.get(name) for name in stubs}
    sys.modules.update(stubs)
    try:
        spec = importlib.util.spec_from_file_location("refresh_api_docs_under_test", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        yield module
    finally:
        for name, old in saved.items():
            if old is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old


FULL = "The actual length added to one bound can be only a fraction of verletDist when targetInterv is > 0."


def _merged_description(scraper, prior, runtime=FULL):
    merged = scraper._merge_list(
        [{"name": "verletDist", "description": runtime}],
        [{"name": "verletDist", "description": prior}],
        preserve_keys=(),
    )
    return merged[0]["description"]


def test_description_cut_short_by_an_earlier_scrape_is_replaced(scraper):
    prior = "The actual length added to one bound can be only a fraction of verletDist when"
    assert _merged_description(scraper, prior) == FULL


def test_curated_description_is_kept(scraper):
    prior = "Margin added to each bound; scaled down per body when targetInterv is positive."
    assert _merged_description(scraper, prior) == prior


def test_identical_description_is_kept(scraper):
    assert _merged_description(scraper, FULL) == FULL


def test_hand_authored_search_keywords_survive_a_refresh(scraper, tmp_path, monkeypatch):
    existing = {
        "name": "utils",
        "description": "Curated summary of yade.utils.",
        "functions": [{"name": "sphere", "description": "Create a sphere.", "search_keywords": ["create particle"]}],
    }
    (tmp_path / "module").mkdir()
    path = tmp_path / "module" / "utils.json"
    path.write_text(scraper.json.dumps(existing), encoding="utf-8")
    module = types.ModuleType("yade.utils")
    module.__doc__ = "Docstring of the module."
    monkeypatch.setitem(sys.modules, "yade.utils", module)
    monkeypatch.setattr(
        scraper,
        "extract_module_functions",
        lambda modname: [{"name": "sphere", "signature": "utils.sphere(...)", "description": "Create a sphere."}],
    )
    monkeypatch.setattr(scraper, "module_classes", lambda modname: [])

    assert scraper.refresh_module("utils", str(tmp_path)) == (1, [])

    refreshed = scraper.json.loads(path.read_text(encoding="utf-8"))
    assert refreshed["functions"][0]["search_keywords"] == ["create particle"]
    assert refreshed["description"] == "Curated summary of yade.utils."
    assert refreshed["kind"] == "module" and refreshed["module"] == "yade.utils"


def test_default_holding_a_memory_address_is_dropped(scraper):
    class Engine:
        def __repr__(self):
            return "<ForceResetter instance at 0x555556a7f2c0>"

    assert scraper._repr_default([Engine()]) == ""
    assert scraper._repr_default(0.5) == "0.5"


def test_method_argument_default_loses_its_memory_address(scraper):
    doc = (
        "\ncountIntsWith( (Subdomain)arg1, (int)body, (Scene)scene=<Scene instance at 0x38e167d0>) -> int :\n    Count."
    )
    parsed = scraper._parse_method_doc(doc)
    assert parsed["args"][-1]["default"] == "<Scene instance at 0x...>"


def test_scene_tags_default_does_not_record_who_ran_the_scrape(scraper):
    class Scene:
        tags = property(doc="Tags. :ydefault:`` :yattrtype:`vector<string>` :yattrflags:`0` ")

    live = {"tags": ["author=someone~(someone@somehost)", "isoTime=20261211T213719"]}
    attr = scraper._extract_attr_from_descriptor("tags", Scene, Scene.__dict__["tags"], Scene, live, None)
    assert "someone" not in attr["default"]
    assert "isoTime" not in attr["default"]


# --- whole docstrings: class and module descriptions, functions ------------


def test_text_keeps_paragraphs_lists_and_param_fields_apart(scraper):
    doc = """Export data to :ysrc:`VTK<examples/x.py>`. Supported
    export of:

    * spheres
    * facets

    :param int ids: which bodies
        to export
    :param str comment: a comment

    .. code-block:: python

        exporter.exportSpheres()
    """

    assert scraper._clean_text(doc) == (
        "Export data to VTK. Supported export of:\n\n"
        "* spheres\n* facets\n\n"
        ":param int ids: which bodies to export\n:param str comment: a comment\n\n"
        "exporter.exportSpheres()"
    )


def test_class_description_drops_static_attribute_blocks(scraper):
    doc = "Renders Facet object\n\n.. ystaticattr:: Gl1_Facet.normals(=false)\n\n\tIn wire mode, render normals."

    assert scraper._clean_class_desc(doc) == "Renders Facet object"


def test_class_description_that_came_from_the_docstring_is_replaced(scraper):
    runtime = "Collider with O(n log(n)) complexity, using Aabb for bounds. At the initial step, bounds are sorted."

    assert scraper._supersedes("", runtime)
    # what an early scrape left: the opening of the docstring, cut, with an ellipsis
    assert scraper._supersedes(
        "Collider with O(n log(n)) complexity, using Aabb for bounds.\t\tAt the init...", runtime
    )
    assert not scraper._supersedes("Finds contacts between bodies by sorting their bounding boxes.", runtime)


def test_function_description_reshaped_by_the_cleaner_replaces_its_flat_copy(scraper):
    flat = "Create a sphere. :param float radius: its radius :param bool fixed: no motion"
    shaped = "Create a sphere.\n:param float radius: its radius\n:param bool fixed: no motion"

    merged = scraper._merge_list(
        [{"name": "sphere", "description": shaped}], [{"name": "sphere", "description": flat}], preserve_keys=()
    )

    assert merged[0]["description"] == shaped


# --- modules -----------------------------------------------------------------


def test_module_documents_only_what_it_defines(scraper, monkeypatch):
    def cloud(n, seed=0):
        """Make a cloud."""

    def imported_helper():
        """Belongs to yade.utils."""

    cloud.__module__ = "yade.pack"
    imported_helper.__module__ = "yade.utils"
    module = types.ModuleType("yade.pack")
    module.cloud, module.imported_helper, module._private = cloud, imported_helper, cloud
    monkeypatch.setitem(sys.modules, "yade.pack", module)

    assert scraper.extract_module_functions("pack") == [
        {"name": "cloud", "signature": "pack.cloud(n, seed=0)", "description": "Make a cloud."}
    ]


def test_constructors_are_read_from_boost_overloads(scraper):
    class Predicate:
        def __init__(self):
            pass

    Predicate.__init__.__doc__ = (
        "\n__init__( (object)arg1) -> None\n\n"
        "__init__( (object)arg1, (Vector3)centerBottom, (Vector3)centerTop, (float)radius) -> None :\n    Ctor."
    )

    assert scraper._constructors("inCylinder", Predicate) == [
        "inCylinder()",
        "inCylinder((Vector3)centerBottom, (Vector3)centerTop, (float)radius)",
    ]


def test_static_and_python_methods_are_described(scraper):
    class Box:
        def scale(self, factor, about=None):
            """Scale the box."""

        @staticmethod
        def unit(size=1.0):
            """A unit box."""

    _, _, methods = scraper.extract_class(Box, allow_instantiation=False)

    assert methods == [
        {
            "name": "scale",
            "args": [{"name": "factor", "type": "auto"}, {"name": "about", "type": "auto", "default": "None"}],
            "returns": "auto",
            "description": "Scale the box.",
        },
        {
            "name": "unit",
            "args": [{"name": "size", "type": "auto", "default": "1.0"}],
            "returns": "auto",
            "description": "A unit box.",
            "static": True,
        },
    ]


# --- index.json ----------------------------------------------------------------


def _family(*names):
    """Classes inheriting in a chain: _family("Engine", "GlobalEngine", "X") -> X."""
    cls = type("Serializable", (), {})
    for name in names:
        cls = type(name, (cls,), {})
    return cls


def test_new_class_is_placed_by_its_ancestry(scraper):
    assert scraper.classify(_family("Engine", "GlobalEngine", "PeriodicEngine", "Recorder")) == (
        "engine",
        ["GlobalEngine", "PeriodicEngine"],
    )
    assert scraper.classify(_family("Shape", "PotentialBlock")) == ("shape", [])
    assert scraper.classify(_family("FileGenerator", "BlockGen")) == ("runtime", ["Serializable", "FileGenerator"])
    assert scraper.classify(type("Loose", (), {})) == ("misc", [])


def test_index_gains_new_classes_and_the_module_tree(scraper, tmp_path):
    index = {
        "categories": {
            "engine": {
                "description": "Engines",
                "classes": ["Engine", "GlobalEngine", "Recorder"],
                "tree": {
                    "direct_classes": ["Engine"],
                    "children": {"GlobalEngine": {"direct_classes": ["Recorder"], "children": {}}},
                },
            },
            "misc": {
                "description": "Misc",
                "classes": ["utils"],
                "tree": {"direct_classes": ["utils"], "children": {}},
            },
        }
    }
    (tmp_path / "index.json").write_text(scraper.json.dumps(index), encoding="utf-8")
    (tmp_path / "module").mkdir()
    for doc in (
        {"name": "pack", "kind": "module", "classes": ["SpherePack"]},
        {"name": "geom", "kind": "module", "classes": []},
        {"name": "SpherePack", "category": "module"},
    ):
        (tmp_path / "module" / (doc["name"] + ".json")).write_text(scraper.json.dumps(doc), encoding="utf-8")

    scraper.update_index(str(tmp_path), {"VtkRecorder": ("engine", ["GlobalEngine", "Recorder"])})

    categories = scraper.json.loads((tmp_path / "index.json").read_text(encoding="utf-8"))["categories"]
    global_engine = categories["engine"]["tree"]["children"]["GlobalEngine"]
    # Recorder gained a subclass: it turns from a leaf into a node holding it.
    assert global_engine["direct_classes"] == []
    assert global_engine["children"]["Recorder"]["direct_classes"] == ["VtkRecorder"]
    assert "VtkRecorder" in categories["engine"]["classes"]
    assert categories["misc"]["classes"] == [] and categories["misc"]["tree"]["direct_classes"] == []
    assert categories["module"]["classes"] == ["SpherePack", "geom", "pack"]
    assert categories["module"]["tree"]["children"] == {
        "geom": {"direct_classes": [], "children": {}},
        "pack": {"direct_classes": ["SpherePack"], "children": {}},
    }
