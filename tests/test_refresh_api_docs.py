"""The API refresh (scripts/refresh_docs): cleanup, extraction, merge and index rules.

The refresh runs inside YADE; here ``yade.wrapper`` is stubbed so the logic
can be tested without it.
"""

import importlib
import json
import re
import sys
import types
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


@pytest.fixture(scope="module")
def scraper():
    """The refresh_docs package, its modules as attributes: rst, classes, modules, store."""
    stubs = {"yade": types.ModuleType("yade"), "yade.wrapper": types.ModuleType("yade.wrapper")}
    stubs["yade"].wrapper = stubs["yade.wrapper"]
    saved = {name: sys.modules.get(name) for name in stubs}
    sys.modules.update(stubs)
    sys.path.insert(0, str(SCRIPTS))
    try:
        package = importlib.import_module("refresh_docs")
        for name in ("rst", "classes", "modules", "store", "api"):
            importlib.import_module(f"refresh_docs.{name}")
        yield package
    finally:
        sys.path.remove(str(SCRIPTS))
        for name in [n for n in sys.modules if n == "refresh_docs" or n.startswith("refresh_docs.")]:
            del sys.modules[name]
        for name, old in saved.items():
            if old is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old


FULL = "The actual length added to one bound can be only a fraction of verletDist when targetInterv is > 0."


def _merged_description(scraper, prior, runtime=FULL, owner="InsertionSortCollider", name="verletDist"):
    merged = scraper.store._merge_list(
        owner, [{"name": name, "description": runtime}], [{"name": name, "description": prior}]
    )
    return merged[0]["description"]


def test_description_cut_short_by_an_earlier_scrape_is_replaced(scraper):
    prior = "The actual length added to one bound can be only a fraction of verletDist when"
    assert _merged_description(scraper, prior) == FULL


def test_stored_description_does_not_outlive_the_docstring(scraper):
    # Text left by an older YADE or an older cleaner looked "curated" to a
    # comparison of texts and stayed for good; the runtime now always wins.
    prior = "Margin added to each bound; scaled down per body when targetInterv is positive."
    assert _merged_description(scraper, prior) == FULL


def test_hand_written_description_is_the_listed_one(scraper, monkeypatch):
    listed = "Forces and torques acting on bodies, accessed as O.forces."
    monkeypatch.setitem(scraper.store._HAND_WRITTEN, "ForceContainer", listed)
    monkeypatch.setitem(scraper.store._HAND_WRITTEN, ("ForceContainer", "f"), "Force on a body.")

    assert _merged_description(scraper, "anything", "f(id)", owner="ForceContainer", name="f") == "Force on a body."
    doc = scraper.store.merge("ForceContainer", "", [], [], {})
    assert doc["description"] == listed


def test_newton_integrator_keeps_its_docstrings(scraper):
    """The hand-written NewtonIntegrator texts suggested values (a typical
    damping) and dropped facts the docstrings state (#126)."""
    runtime = "damping coefficient for Cundall's non viscous damping (see NumericalDamping and [Chareyre2005])"

    assert _merged_description(scraper, "anything", runtime, owner="NewtonIntegrator", name="damping") == runtime
    doc = scraper.store.merge("NewtonIntegrator", "Engine integrating newtonian motion equations.", [], [], {})
    assert doc["description"] == "Engine integrating newtonian motion equations."


def test_hand_written_texts_suggest_no_values(scraper):
    """Choosing a value is the user's decision: a hand-written text states
    facts, never a typical or recommended setting."""
    suggestive = re.compile(r"\b(typical(ly)?|usually|recommend(ed)?|most common|e\.g\.|example)\b", re.I)

    offending = {key: text for key, text in scraper.store._HAND_WRITTEN.items() if suggestive.search(text)}
    assert offending == {}


def test_class_description_is_the_runtime_one(scraper):
    cut = "Class representing geometry<IGeom> of a contact point between two bodies<Body>. It is more general than..."
    runtime = (
        "Class representing geometry of a contact point between two bodies. It is more general than sphere-sphere."
    )

    doc = scraper.store.merge("ScGeom", runtime, [], [], {"description": cut, "category": "igeom", "parent": "IGeom"})

    assert doc["description"] == runtime
    assert doc["category"] == "igeom" and doc["parent"] == "IGeom"


def test_hand_authored_search_keywords_survive_a_refresh(scraper, tmp_path, monkeypatch):
    existing = {
        "name": "utils",
        "description": "Curated summary of yade.utils.",
        "functions": [{"name": "sphere", "description": "Create a sphere.", "search_keywords": ["create particle"]}],
    }
    (tmp_path / "module").mkdir()
    path = tmp_path / "module" / "utils.json"
    path.write_text(json.dumps(existing), encoding="utf-8")
    module = types.ModuleType("yade.utils")
    module.__doc__ = "Docstring of the module."
    monkeypatch.setitem(sys.modules, "yade.utils", module)
    monkeypatch.setattr(
        scraper.modules,
        "extract_module_functions",
        lambda modname: [{"name": "sphere", "signature": "utils.sphere(...)", "description": "Create a sphere."}],
    )
    monkeypatch.setattr(scraper.modules, "module_classes", lambda modname: [])

    assert scraper.modules.refresh_module("utils", str(tmp_path)) == (1, [])

    refreshed = json.loads(path.read_text(encoding="utf-8"))
    assert refreshed["functions"][0]["search_keywords"] == ["create particle"]
    assert refreshed["description"] == scraper.modules._MODULE_DESCRIPTIONS["utils"]
    assert refreshed["kind"] == "module" and refreshed["module"] == "yade.utils"


def test_module_variables_are_read_from_the_source(scraper, tmp_path, monkeypatch):
    """yade.plot documents its variables with a string after the assignment,
    which Python drops: the runtime alone found none of them."""
    source = tmp_path / "fakeplot.py"
    source.write_text(
        "import threading\n"
        "plots = {}  # a comment is not the documentation\n"
        '"Dictionary x-name -> (yspec,...)."\n'
        "live = True if threading else False\n"
        '"Enable/disable live plot updating."\n'
        "undocumented = 1\n"
        "_private = 2\n"
        '"Not for users."\n'
        "def addData():\n"
        '    "A function, not a variable."\n',
        encoding="utf-8",
    )
    module = types.ModuleType("yade.fakeplot")
    module.__file__ = str(source)
    exec(compile(source.read_text(encoding="utf-8"), str(source), "exec"), module.__dict__)
    monkeypatch.setitem(sys.modules, "yade.fakeplot", module)

    assert scraper.modules.extract_module_variables("fakeplot") == [
        {"name": "plots", "type": "dict", "default": "{}", "description": "Dictionary x-name -> (yspec,...)."},
        {
            "name": "live",
            "type": "bool",
            "default": "True if threading else False",
            "description": "Enable/disable live plot updating.",
        },
    ]


def test_default_holding_a_memory_address_is_dropped(scraper):
    class Engine:
        def __repr__(self):
            return "<ForceResetter instance at 0x555556a7f2c0>"

    assert scraper.classes._repr_default([Engine()]) == ""
    assert scraper.classes._repr_default(0.5) == "0.5"


def test_method_argument_default_loses_its_memory_address(scraper):
    doc = (
        "\ncountIntsWith( (Subdomain)arg1, (int)body, (Scene)scene=<Scene instance at 0x38e167d0>) -> int :\n    Count."
    )
    parsed = scraper.classes._parse_method_doc(doc)
    assert parsed["args"][-1]["default"] == "<Scene instance at 0x...>"


def test_scene_tags_default_does_not_record_who_ran_the_scrape(scraper):
    class Scene:
        tags = property(doc="Tags. :ydefault:`` :yattrtype:`vector<string>` :yattrflags:`0` ")

    live = {"tags": ["author=someone~(someone@somehost)", "isoTime=20261211T213719"]}
    attr = scraper.classes._extract_attr_from_descriptor("tags", Scene, Scene.__dict__["tags"], Scene, live, None)
    # Not [] either: an empty list is not what a fresh Scene holds.
    assert "default" not in attr


def test_uninitialised_eigen_attribute_has_no_default(scraper):
    members = {
        "translationAxis": property(doc="Direction. :ydefault:`` :yattrtype:`Vector3r` :yattrflags:`0` "),
        "velocity": property(doc="Velocity. :ydefault:`Vector3r::Zero()` :yattrtype:`Vector3r` :yattrflags:`0` "),
    }
    engine = type("TranslationEngine", (), members)

    def extract(name):
        return scraper.classes._extract_attr_from_descriptor(name, engine, members[name], engine, None, None)

    # C++ leaves Vector3r() uninitialised: nothing to document, and no zero made up.
    axis = extract("translationAxis")
    assert axis["type"] == "Vector3"
    assert "default" not in axis
    # A default that YADE declares stays.
    assert extract("velocity")["default"] == "(0, 0, 0)"


def test_attribute_is_documented_as_python_reads_it(scraper):
    getter = property(lambda self: "", doc="Blocked DOFs. String that may contain 'xyzXYZ'.")
    State = type("State", (), {"blockedDOFs": getter})
    serialised = {"blockedDOFs": 0}  # an int bitmask in cls().dict()
    attr = scraper.classes._extract_attr_from_descriptor(
        "blockedDOFs", State, State.__dict__["blockedDOFs"], State, serialised, State()
    )
    assert (attr["type"], attr["default"]) == ("str", "''")


def test_read_only_is_whether_the_property_has_a_setter(scraper):
    marker = ":ydefault:`0` :yattrtype:`Real` :yattrflags:`0` "

    class Cell:
        # YADE updates it every step, and Python may still assign it.
        trsf = property(lambda self: 0.0, lambda self, value: None, doc="Transformation. |yupdate| " + marker)
        # No flag and no |yupdate|, and no setter either.
        volume = property(lambda self: 0.0, doc="Current volume of the cell.")

    def extract(name):
        return scraper.classes._extract_attr_from_descriptor(name, Cell, Cell.__dict__[name], Cell, None, None)

    assert "read_only" not in extract("trsf")
    assert extract("trsf")["description"] == "Transformation. (auto-updated)"
    assert extract("volume")["read_only"] is True


@pytest.mark.parametrize(
    ("owner", "name", "python"),
    [("Engine", "timingDeltas", "TimingDeltas"), ("Body", "mat", "Material")],
)
def test_none_on_a_fresh_instance_does_not_name_the_type(scraper, owner, name, python):
    cls = type(owner, (), {name: property(lambda self: None, doc="Set later.")})
    attr = scraper.classes._extract_attr_from_descriptor(name, cls, cls.__dict__[name], cls, None, cls())
    assert (attr["type"], attr["default"]) == (python, "None")


def test_type_checked_in_the_source_brings_no_default(scraper):
    GLViewer = type("GLViewer", (), {"upVector": property(doc="Vector that will be shown oriented up on the screen.")})
    attr = scraper.classes._extract_attr_from_descriptor(
        "upVector", GLViewer, GLViewer.__dict__["upVector"], GLViewer, None, None
    )
    assert attr["type"] == "Vector3"
    assert "default" not in attr


def test_attribute_whose_type_cannot_be_found_has_none_written(scraper):
    Body = type("Body", (), {"isFluidDomainBox": property(doc="Whether this body is a fluid domain box.")})
    attr = scraper.classes._extract_attr_from_descriptor(
        "isFluidDomainBox", Body, Body.__dict__["isFluidDomainBox"], Body, None, None
    )
    assert "type" not in attr


@pytest.mark.parametrize(
    ("declared", "python"),
    [
        ("OpenMPAccumulator<Real>", "float"),
        ("OpenMPAccumulator<int>", "int"),
        ("uint", "int"),
        ("short int", "int"),
        ("mask_t", "int"),
        ("Body::id_t", "int"),
        ("vector<Body::id_t>", "list[int]"),
    ],
)
def test_attribute_declared_with_a_cpp_type_is_documented_with_the_python_one(scraper, declared, python):
    doc = f"Some value. :ydefault:`0` :yattrtype:`{declared}` :yattrflags:`0` "
    Law = type("Law", (), {"value": property(doc=doc)})
    attr = scraper.classes._extract_attr_from_descriptor("value", Law, Law.__dict__["value"], Law, {"value": 0}, None)
    assert attr["type"] == python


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

    assert scraper.rst._clean_text(doc) == (
        "Export data to VTK. Supported export of:\n\n"
        "* spheres\n* facets\n\n"
        ":param int ids: which bodies to export\n:param str comment: a comment\n\n"
        "exporter.exportSpheres()"
    )


def test_class_description_drops_static_attribute_blocks(scraper):
    doc = "Renders Facet object\n\n.. ystaticattr:: Gl1_Facet.normals(=false)\n\n\tIn wire mode, render normals."

    assert scraper.rst._clean_class_desc(doc) == "Renders Facet object"


def test_static_attribute_is_described_by_its_class_docstring(scraper):
    class Renderer:
        """Renders :yref:`Sphere` object

        .. ystaticattr:: Renderer.quality(=1.0)

            Change discretization level of spheres, see :yref:`Renderer::stripes`.

        .. ystaticattr:: Renderer.wire(=false)

            Only show wireframe.
        """

        quality = property(lambda self: 1.0, lambda self, value: None)  # no docstring, as boost's StaticProperty
        wire = property(lambda self: False, lambda self, value: None)
        undocumented = property(lambda self: 0)

    class_desc, attrs, _ = scraper.classes.extract_class(Renderer)

    assert class_desc == "Renders Sphere object"
    assert {a["name"]: a["description"] for a in attrs} == {
        "quality": "Change discretization level of spheres, see Renderer.stripes.",
        "wire": "Only show wireframe.",
        "undocumented": "",
    }


def test_admonition_keeps_its_text(scraper):
    doc = (
        "Abstract engine.\n\n"
        ".. note:: Derived classes should override ``apply``\n\tso that they work together.\n\n"
        ".. warning::\n\tResults depend on the CGAL version.\n\n"
        ".. admonition:: Special constructor\n\n\tDerived colliders can be given a list."
    )

    assert scraper.rst._clean_text(doc) == (
        "Abstract engine.\n\n"
        "Note: Derived classes should override apply so that they work together.\n\n"
        "Warning: Results depend on the CGAL version.\n\n"
        "Special constructor:\n\n"
        "Derived colliders can be given a list."
    )


def test_math_keeps_its_formula(scraper):
    doc = (
        "The applied force reads\n\n"
        ".. math:: F_{d}=-\\frac{1}{2}\\rho v^2\n\n"
        "where $\\rho$ is the medium density.\n\n"
        ".. math::\n\t:nowrap:\n\n\t\\begin{align*}\n\t  a&=b\n\t\\end{align*}"
    )

    assert scraper.rst._clean_text(doc) == (
        "The applied force reads\n\n"
        "F_{d}=-\\frac{1}{2}\\rho v^2\n\n"
        "where $\\rho$ is the medium density.\n\n"
        "\\begin{align*}\n  a&=b\n\\end{align*}"
    )


def test_code_and_drawings_keep_their_lines(scraper):
    doc = (
        "Iterate over the container::\n\n"
        "\tfor i in O.interactions:\n\t\tprint(i.id1)\n\n"
        ".. code-block:: none\n\n\t   dBunker\n\t____________\n\t|          |\n\n"
        "After it."
    )

    assert scraper.rst._clean_text(doc) == (
        "Iterate over the container:\n\n"
        "for i in O.interactions:\n    print(i.id1)\n\n"
        "   dBunker\n____________\n|          |\n\n"
        "After it."
    )


def test_figures_and_link_targets_are_dropped(scraper):
    doc = "The scheme.\n\n.. _fig-scheme:\n.. figure:: fig/scheme.*\n\t:width: 3cm\n\n\tCaption of the figure.\n\nMore."

    assert scraper.rst._clean_text(doc) == "The scheme.\n\nCaption of the figure.\n\nMore."


def test_definition_list_keeps_one_term_per_line(scraper):
    doc = "Recorders:\n\nspheres\n\tSaves positions\n\tand radii.\nfacets\n\tSaves vertices."

    assert scraper.rst._clean_text(doc) == "Recorders:\n\nspheres Saves positions and radii.\nfacets Saves vertices."


def test_cross_reference_keeps_the_class(scraper):
    doc = (
        "Based on :yref:`FlowEngine::withBoundaries`, see :yref:`radius<Sphere.radius>` "
        "and [delValle2023]_. |ydeprecated| alias for :yref:`normalForceEl`. :param \\*\\*kw: passed on"
    )

    assert scraper.rst._clean_desc(doc) == (
        "Based on FlowEngine.withBoundaries, see radius and (delValle2023). "
        "Deprecated: alias for normalForceEl. :param **kw: passed on"
    )


def test_substitutions_read_as_the_html_docs_render_them(scraper):
    # doc/sphinx/conf.py: |yupdate| is "(auto-updated)", |ycomp| "(auto-computed)"
    assert scraper.rst._clean_desc("size of the box |yupdate|") == "size of the box (auto-updated)"
    assert scraper.rst._clean_desc("maximum body dimension |ycomp|") == "maximum body dimension (auto-computed)"


def test_cross_reference_with_text_after_its_target_is_still_cleaned(scraper):
    # as YADE writes it in CapillarityEngine
    doc = "removal by the law (:yref:`Law2<Law2_ScGeom_FrictPhys_CundallStrack::neverErase>=True`)."

    assert scraper.rst._clean_desc(doc) == "removal by the law (Law2=True)."


def test_cross_reference_written_carelessly_is_still_cleaned(scraper):
    # as YADE writes them in gridpfacet.cylinder, Law2_MultiScGeom_... and recordMoments
    doc = (
        "its nodes (yref:`GridNodes<GridNode>`) of a (yref:`MultiScGeom`;yref:`MultiFrictPhys`) contact, "
        "combines with :yref: `Key<Law2_X.Key>`"
    )

    assert scraper.rst._clean_desc(doc) == (
        "its nodes (GridNodes) of a (MultiScGeom;MultiFrictPhys) contact, combines with Key"
    )


def test_attribute_and_method_descriptions_keep_their_notes(scraper):
    class Cell:
        size = property(
            doc="Reference size of the cell.\n\n.. note::\n\t Modifying this value is deprecated.\n\n"
            ":ydefault:`Vector3r(1,1,1)` :yattrtype:`Vector3r` :yattrflags:`0` "
        )

    attr = scraper.classes._extract_attr_from_descriptor("refSize", Cell, Cell.__dict__["size"], Cell, None, None)
    method = scraper.classes._parse_method_doc(
        "\naddToClump( (BodyContainer)arg1, (object)arg2) -> None :\n    Add body b to clump c.\n\n"
        "    .. note:: If b is a clump itself, all its members are added."
    )

    assert attr["description"] == "Reference size of the cell.\n\nNote: Modifying this value is deprecated."
    assert method["description"] == "Add body b to clump c.\n\nNote: If b is a clump itself, all its members are added."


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

    assert scraper.modules.extract_module_functions("pack") == [
        {"name": "cloud", "signature": "pack.cloud(n, seed=0)", "description": "Make a cloud."}
    ]


def test_boost_function_keeps_what_it_returns(scraper, monkeypatch):
    """The signature of a boost.python function is the first line of its
    docstring; "-> tuple" used to be cut from it, and nothing else said it."""

    class BoostFunction:
        __signature__ = "none"  # inspect.signature fails, as it does for a boost.python function

        def __call__(self):
            pass

    fabric = BoostFunction()
    fabric.__doc__ = "fabricTensor([  (float)cutoff=0.0]) -> tuple :\n    Compute the fabric tensor."
    module = types.ModuleType("yade.utils")
    module.fabricTensor = fabric
    monkeypatch.setitem(sys.modules, "yade.utils", module)

    assert scraper.modules.extract_module_functions("utils") == [
        {
            "name": "fabricTensor",
            "signature": "utils.fabricTensor([  (float)cutoff=0.0]) -> tuple",
            "description": "Compute the fabric tensor.",
        }
    ]


def test_constructors_are_read_from_boost_overloads(scraper):
    class Predicate:
        def __init__(self):
            pass

    Predicate.__init__.__doc__ = (
        "\n__init__( (object)arg1) -> None\n\n"
        "__init__( (object)arg1, (Vector3)centerBottom, (Vector3)centerTop, (float)radius) -> None :\n    Ctor."
    )

    assert scraper.modules._constructors("inCylinder", Predicate) == [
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

    _, _, methods = scraper.classes.extract_class(Box, allow_instantiation=False)

    assert methods == [
        {
            "name": "scale",
            "args": [{"name": "factor"}, {"name": "about", "default": "None"}],
            "description": "Scale the box.",
        },
        {
            "name": "unit",
            "args": [{"name": "size", "default": "1.0"}],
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
    assert scraper.store.classify(_family("Engine", "GlobalEngine", "PeriodicEngine", "Recorder")) == (
        "engine",
        ["GlobalEngine", "PeriodicEngine"],
    )
    assert scraper.store.classify(_family("Shape", "PotentialBlock")) == ("shape", [])
    assert scraper.store.classify(_family("FileGenerator", "BlockGen")) == ("runtime", ["Serializable", "FileGenerator"])
    assert scraper.store.classify(type("Loose", (), {})) == ("misc", [])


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
    (tmp_path / "index.json").write_text(json.dumps(index), encoding="utf-8")
    (tmp_path / "module").mkdir()
    for doc in (
        {"name": "pack", "kind": "module", "classes": ["SpherePack"]},
        {"name": "geom", "kind": "module", "classes": []},
        {"name": "SpherePack", "category": "module"},
    ):
        (tmp_path / "module" / (doc["name"] + ".json")).write_text(json.dumps(doc), encoding="utf-8")

    scraper.store.update_index(str(tmp_path), {"VtkRecorder": ("engine", ["GlobalEngine", "Recorder"])})

    categories = json.loads((tmp_path / "index.json").read_text(encoding="utf-8"))["categories"]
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
