"""Tests for the knowledge APILoader with the YADE-native tree layout.

Verifies tree navigation, listings, the class doc as browse returns it, and
path resolution against the YADE structure: 11 class categories plus the
Python modules.
"""

from yade_mcp.knowledge.loader import APILoader, first_sentence

# =============================================================================
# Categories & basic structure
# =============================================================================


class TestListCategories:
    def test_returns_the_class_categories_and_module(self):
        cats = APILoader.list_categories()
        names = {c["name"] for c in cats}
        # Every YADE-native category must exist.
        expected = {
            "engine",
            "functor",
            "material",
            "shape",
            "iphys",
            "igeom",
            "state",
            "body",
            "bound",
            "runtime",
            "misc",
            "module",
        }
        assert names == expected, f"missing={expected - names}, extra={names - expected}"

    def test_each_category_has_description_and_count(self):
        cats = APILoader.list_categories()
        for c in cats:
            assert set(c) == {"name", "description", "count"}
            assert isinstance(c["description"], str) and c["description"]
            assert isinstance(c["count"], int) and c["count"] >= 1

    def test_single_rooted_categories_name_their_root_class(self):
        assert APILoader.category_root("engine") == "Engine"
        assert APILoader.category_root("material") == "Material"
        assert APILoader.category_root("functor") == "Functor"
        # Several unrelated classes at the top: no root.
        assert APILoader.category_root("body") is None
        assert APILoader.category_root("module") is None
        assert APILoader.category_root("runtime") is None


# =============================================================================
# Tree navigation
# =============================================================================


class TestTreeNavigation:
    def test_get_root_node(self):
        node = APILoader.get_tree_node("engine", [])
        assert node is not None
        assert "children" in node
        assert {"Dispatcher", "GlobalEngine", "PartialEngine"} <= set(node["children"])

    def test_get_nested_node(self):
        node = APILoader.get_tree_node("engine", ["GlobalEngine"])
        assert node is not None
        # GlobalEngine has BoundaryController, Collider, PeriodicEngine, etc.
        assert "BoundaryController" in node["children"]
        assert "PeriodicEngine" in node["children"]

    def test_get_deep_node(self):
        node = APILoader.get_tree_node("engine", ["GlobalEngine", "PeriodicEngine"])
        assert node is not None
        # PeriodicEngine has Recorder as a sub-tree.
        assert "Recorder" in node["children"]

    def test_nonexistent_category(self):
        assert APILoader.get_tree_node("nonsense", []) is None

    def test_nonexistent_node_in_valid_category(self):
        assert APILoader.get_tree_node("engine", ["NonsenseNode"]) is None

    def test_broken_mid_path(self):
        assert APILoader.get_tree_node("engine", ["GlobalEngine", "Nonsense"]) is None


# =============================================================================
# Node contents with self_class + entries
# =============================================================================


class TestListNodeContents:
    def test_root_node_has_no_self_class(self):
        contents = APILoader.list_node_contents("engine", [])
        assert contents is not None
        assert contents["self_class"] is None
        # engine root has Dispatcher/GlobalEngine/PartialEngine as children
        # plus Engine and ParallelEngine as direct leaves.
        names = {e["name"] for e in contents["entries"]}
        assert {"Dispatcher", "GlobalEngine", "PartialEngine"} <= names
        assert "Engine" in names  # direct leaf
        assert "ParallelEngine" in names  # direct leaf

    def test_internal_node_names_its_self_class(self):
        contents = APILoader.list_node_contents("engine", ["GlobalEngine"])
        assert contents is not None
        assert contents["self_class"] == "GlobalEngine"

    def test_sub_trees_carry_count_and_leaves_do_not(self):
        contents = APILoader.list_node_contents("engine", ["GlobalEngine"])
        by_name = {e["name"]: e for e in contents["entries"]}
        assert by_name["BoundaryController"]["count"] >= 1
        # NewtonIntegrator is a direct leaf of GlobalEngine.
        assert set(by_name["NewtonIntegrator"]) == {"name", "description"}

    def test_category_count_is_the_sum_of_its_listing(self):
        for cat in APILoader.list_categories():
            entries = APILoader.list_node_contents(cat["name"], [])["entries"]
            assert cat["count"] == sum(e.get("count", 1) for e in entries), cat["name"]

    def test_no_duplicate_between_children_and_leaves(self):
        """A class that is both a tree node AND was originally in
        direct_classes must appear exactly once (as the tree node)."""
        contents = APILoader.list_node_contents("engine", [])
        names = [e["name"] for e in contents["entries"]]
        assert len(names) == len(set(names)), f"duplicates: {names}"


# =============================================================================
# Path resolution
# =============================================================================


class TestResolvePath:
    def test_empty_path_is_root(self):
        assert APILoader.resolve_path("")["level"] == "root"

    def test_category_only(self):
        r = APILoader.resolve_path("engine")
        assert r["level"] == "tree_node"
        assert r["category"] == "engine"
        assert r["tree_path"] == []

    def test_one_level_deep(self):
        r = APILoader.resolve_path("engine.GlobalEngine")
        assert r["level"] == "tree_node"
        assert r["tree_path"] == ["GlobalEngine"]

    def test_two_levels_deep(self):
        r = APILoader.resolve_path("engine.GlobalEngine.PeriodicEngine")
        assert r["level"] == "tree_node"
        assert r["tree_path"] == ["GlobalEngine", "PeriodicEngine"]

    def test_leaf_class(self):
        r = APILoader.resolve_path("engine.GlobalEngine.NewtonIntegrator")
        assert r["level"] == "class"
        assert r["category"] == "engine"
        assert r["tree_path"] == ["GlobalEngine"]
        assert r["class_name"] == "NewtonIntegrator"

    def test_functor_leaf(self):
        # Law2_ScGeom_BubblePhys_Bubble is a pure LawFunctor leaf (no own
        # subclasses) — Law2_ScGeom_FrictPhys_CundallStrack is itself a
        # tree node because it has subclasses of its own.
        r = APILoader.resolve_path("functor.LawFunctor.Law2_ScGeom_BubblePhys_Bubble")
        assert r["level"] == "class"
        assert r["class_name"] == "Law2_ScGeom_BubblePhys_Bubble"

    def test_class_that_is_also_a_tree_node_resolves_as_tree_node(self):
        """YADE classes that have their own subclasses (e.g.
        Law2_ScGeom_FrictPhys_CundallStrack → Law2_..._ViscoFrictPhys_...)
        are internal tree nodes. Resolving their path returns tree_node,
        not class; yade_browse_doc puts the class's own docs on the node's
        ``self`` entry."""
        r = APILoader.resolve_path("functor.LawFunctor.Law2_ScGeom_FrictPhys_CundallStrack")
        assert r["level"] == "tree_node"
        assert r["tree_path"][-1] == "Law2_ScGeom_FrictPhys_CundallStrack"

    def test_no_class_name_fallback(self):
        """Reaching a leaf class requires its full parent chain. The bare
        class name at the category root must NOT resolve."""
        r = APILoader.resolve_path("engine.NewtonIntegrator")
        assert r["level"] == "error", "class-name fallback should not exist"

    def test_nonexistent_category(self):
        r = APILoader.resolve_path("nonexistent")
        assert r["level"] == "error"
        assert "available" in r

    def test_segment_after_leaf_is_error(self):
        r = APILoader.resolve_path("engine.GlobalEngine.NewtonIntegrator.extra")
        assert r["level"] == "error"


# =============================================================================
# Query -> browse handoff paths
# =============================================================================


class TestBuildBrowsePath:
    def test_leaf_class_returns_full_browse_path(self):
        path = APILoader.build_browse_path("engine", "NewtonIntegrator")
        assert path == "engine.GlobalEngine.NewtonIntegrator"

    def test_tree_node_class_returns_valid_tree_path(self):
        path = APILoader.build_browse_path("engine", "GravityEngine")
        assert path == "engine.GlobalEngine.FieldApplier.GravityEngine"

    def test_unknown_class_returns_none(self):
        assert APILoader.build_browse_path("engine", "DefinitelyNotAClass") is None


# =============================================================================
# Patched parent data — regression guard (unchanged from pre-restructure)
# =============================================================================


class TestPatchedParentData:
    """The runtime-driven parent patch must survive the restructure: specific
    classes whose parent was wrong or empty in the scraper output must still
    point to the correct YADE ancestor after reorganisation."""

    def _load_doc(self, category, name):
        return APILoader.load_class(category, name)

    def test_top_of_hierarchy_classes(self):
        # Engine and Functor now live under engine/ and functor/ respectively.
        engine_doc = self._load_doc("engine", "Engine")
        assert engine_doc["parent"] == "Serializable"
        functor_doc = self._load_doc("functor", "Functor")
        assert functor_doc["parent"] == "Serializable"

    def test_shape_and_material_roots(self):
        assert self._load_doc("shape", "Shape")["parent"] == "Serializable"
        assert self._load_doc("material", "Material")["parent"] == "Serializable"

    def test_previously_empty_classes(self):
        # Body, State, Scene, etc. — patched to Serializable from empty.
        assert self._load_doc("body", "Body")["parent"] == "Serializable"
        assert self._load_doc("state", "State")["parent"] == "Serializable"
        assert self._load_doc("runtime", "Scene")["parent"] == "Serializable"

    def test_engine_subtree_parents_match_yade(self):
        # Sanity check a sample of well-known engines.
        assert self._load_doc("engine", "NewtonIntegrator")["parent"] == "GlobalEngine"
        assert self._load_doc("engine", "GravityEngine")["parent"] == "FieldApplier"
        assert self._load_doc("engine", "TriaxialStressController")["parent"] == "BoundaryController"

    def test_functor_subtree_parents_match_yade(self):
        # Law2_* should be LawFunctor children.
        assert self._load_doc("functor", "Law2_ScGeom_FrictPhys_CundallStrack")["parent"] == "LawFunctor"
        assert self._load_doc("functor", "Bo1_Sphere_Aabb")["parent"] == "BoundFunctor"


# =============================================================================
# Listing description: one sentence
# =============================================================================


class TestFirstSentence:
    def test_stops_at_the_first_sentence(self):
        assert first_sentence("Elastic material with contact friction. See also ElastMat.") == (
            "Elastic material with contact friction."
        )

    def test_abbreviation_does_not_end_the_sentence(self):
        text = "Relative fuzz of the radius, e.g. radius=10 gives 10 ± 2. Zero by default."
        assert first_sentence(text) == "Relative fuzz of the radius, e.g. radius=10 gives 10 ± 2."

    def test_takes_the_first_paragraph_on_one_line(self):
        assert first_sentence("Cylinder\npredicate\n\nSecond paragraph.") == "Cylinder predicate"

    def test_number_does_not_end_the_sentence(self):
        assert first_sentence("Damping of 0.2 is applied. More.") == "Damping of 0.2 is applied."

    def test_long_sentence_is_cut_at_a_word_and_marked(self):
        cut = first_sentence("word " * 100)
        assert cut.endswith("word ...") and len(cut) <= 164

    def test_one_word_opening_is_not_taken_alone(self):
        assert first_sentence("EXPERIMENTAL. Ig2 functor for potential particles. More.") == (
            "EXPERIMENTAL. Ig2 functor for potential particles."
        )

    def test_empty_stays_empty(self):
        assert first_sentence("") == ""

    def test_listing_descriptions_are_single_sentences(self):
        contents = APILoader.list_node_contents("engine", ["GlobalEngine"])
        for e in contents["entries"]:
            assert len(e["description"]) <= 164
            assert "\n" not in e["description"]


# =============================================================================
# Python modules: functions and their own classes
# =============================================================================


class TestModules:
    def test_module_is_a_node_listing_its_functions_and_classes(self):
        contents = APILoader.list_node_contents("module", ["pack"])

        assert contents["self_class"] == "pack"
        by_name = {e["name"]: e for e in contents["entries"]}
        assert "SpherePack" in by_name
        assert by_name["randomDensePack"]["signature"].startswith("pack.randomDensePack(")

    def test_function_resolves_as_a_leaf_of_its_module(self):
        assert APILoader.resolve_path("module.pack.randomDensePack") == {
            "level": "function",
            "category": "module",
            "tree_path": ["pack"],
            "function_name": "randomDensePack",
        }

    def test_class_of_a_module_resolves_as_a_class(self):
        result = APILoader.resolve_path("module.pack.SpherePack")
        assert result["level"] == "class"
        assert result["class_name"] == "SpherePack"

    def test_unknown_name_in_a_module_lists_its_functions(self):
        result = APILoader.resolve_path("module.geom.noSuchThing")
        assert result["level"] == "error"
        assert "facetCylinder" in result["available_functions"]

    def test_nothing_hangs_below_a_function(self):
        assert APILoader.resolve_path("module.geom.facetCylinder.x")["level"] == "error"

    def test_load_function_names_its_module(self):
        doc = APILoader.load_function("module", "gridpfacet", "pfacetCreator1")
        assert doc["module"] == "yade.gridpfacet"
        assert doc["signature"].startswith("gridpfacet.pfacetCreator1(")
        assert APILoader.load_function("module", "gridpfacet", "nope") is None

    def test_math_types_are_documented(self):
        doc = APILoader.load_class("module", "Vector3")
        assert {"norm", "cross", "dot"} <= {m["name"] for m in doc["methods"]}
        assert APILoader.build_browse_path("module", "Vector3") == "module.minieigenHP.Vector3"

    def test_utils_moved_from_misc_to_module(self):
        assert APILoader.resolve_path("module.utils.sphere")["level"] == "function"
        assert APILoader.resolve_path("misc.utils")["level"] == "error"
