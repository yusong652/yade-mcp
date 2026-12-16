"""Tests for BM25 search: tokenizer, indexer, scorer."""

from yade_mcp.knowledge.loader import APILoader
from yade_mcp.knowledge.search import DocSearch
from yade_mcp.knowledge.search.document import SearchDocument
from yade_mcp.knowledge.search.indexing.bm25_indexer import BM25Indexer
from yade_mcp.knowledge.search.preprocessing.tokenizer import TextTokenizer
from yade_mcp.knowledge.search.scoring.bm25_scorer import BM25Scorer


def _make_doc(name, description="", keywords=None, category=None):
    return SearchDocument(
        name=name,
        description=description,
        keywords=keywords or [],
        category=category,
    )


# =========================================================================
# Tokenizer
# =========================================================================


class TestTextTokenizer:
    def setup_method(self):
        self.tok = TextTokenizer()

    def test_empty(self):
        assert self.tok.tokenize("") == []

    def test_camel_case(self):
        tokens = self.tok.tokenize("NewtonIntegrator")
        assert "newton" in tokens
        assert "integrator" in tokens

    def test_underscore_split(self):
        tokens = self.tok.tokenize("Ig2_Sphere_Sphere_ScGeom")
        assert "sphere" in tokens
        assert "ig2" in tokens

    def test_dot_split(self):
        tokens = self.tok.tokenize("O.bodies")
        assert "bodies" in tokens

    def test_stopwords_removed(self):
        tokens = self.tok.tokenize("the class is used for simulation")
        assert "the" not in tokens
        assert "is" not in tokens
        assert "simulation" in tokens

    def test_numeric(self):
        tokens = self.tok.tokenize("value 3.14 end")
        assert "3.14" in tokens

    def test_technical_single_chars(self):
        tokens = self.tok.tokenize("x y z coordinate")
        assert "x" in tokens
        assert "y" in tokens
        assert "z" in tokens

    def test_hyphenated(self):
        tokens = self.tok.tokenize("open-source")
        assert "open" in tokens
        assert "source" in tokens

    def test_plural_carries_its_singular(self):
        # "membranes" used to stem to "membran" and "facets" to nothing, so
        # neither met its singular.
        for plural, singular in [
            ("membranes", "membrane"),
            ("spheres", "sphere"),
            ("facets", "facet"),
            ("interactions", "interaction"),
            ("boxes", "box"),
            ("stresses", "stress"),
            ("bodies", "body"),
            ("vertices", "vertex"),
        ]:
            assert set(self.tok.tokenize(singular)) <= set(self.tok.tokenize(plural))

    def test_words_that_only_end_in_s_are_left_alone(self):
        for word in ["stress", "radius", "axis", "mass"]:
            assert self.tok.tokenize(word) == [word]


# =========================================================================
# SearchDocument
# =========================================================================


class TestSearchDocument:
    def test_keywords_preserved(self):
        doc = _make_doc("Test", keywords=["Sphere", "GRAVITY"])
        assert doc.keywords == ["Sphere", "GRAVITY"]

    def test_matches_filters_category(self):
        doc = _make_doc("Test", category="engines")
        assert doc.matches_filters({"category": "engines"})
        assert not doc.matches_filters({"category": "materials"})

    def test_matches_filters_empty(self):
        doc = _make_doc("Test", category="engines")
        assert doc.matches_filters({})


# =========================================================================
# BM25 Indexer
# =========================================================================


class TestBM25Indexer:
    def _build_index(self, docs):
        indexer = BM25Indexer()
        indexer.build(docs)
        return indexer

    def test_empty_index(self):
        indexer = self._build_index([])
        assert indexer.doc_count == 0

    def test_basic_indexing(self):
        docs = [_make_doc("FrictMat", description="friction material")]
        indexer = self._build_index(docs)
        assert indexer.doc_count == 1
        assert indexer.get_doc_length("FrictMat", "description") > 0

    def test_term_freq(self):
        docs = [_make_doc("Test", description="sphere sphere sphere")]
        indexer = self._build_index(docs)
        assert indexer.get_term_freq("Test", "sphere", "description") == 3

    def test_idf(self):
        docs = [
            _make_doc("A", description="sphere gravity"),
            _make_doc("B", description="sphere material"),
            _make_doc("C", description="box container"),
        ]
        indexer = self._build_index(docs)
        idf_sphere = indexer.get_idf("sphere", "description")
        idf_gravity = indexer.get_idf("gravity", "description")
        # gravity appears in 1 doc, sphere in 2 — gravity should have higher IDF
        assert idf_gravity > idf_sphere

    def test_missing_doc(self):
        indexer = self._build_index([])
        assert indexer.get_field_tokens("nonexistent", "name") == []
        assert indexer.get_term_freq("nonexistent", "term", "name") == 0

    def test_avg_doc_length(self):
        docs = [
            _make_doc("A", description="one two three"),
            _make_doc("B", description="four five six seven eight"),
        ]
        indexer = self._build_index(docs)
        avg = indexer.get_avg_doc_length("description")
        assert avg > 0


# =========================================================================
# BM25 Scorer
# =========================================================================


class TestBM25Scorer:
    def _score_query(self, docs, query):
        indexer = BM25Indexer()
        indexer.build(docs)
        scorer = BM25Scorer(indexer)
        return scorer.batch_score(query, docs)

    def test_empty_query(self):
        docs = [_make_doc("A", description="sphere")]
        results = self._score_query(docs, "")
        assert len(results) == 0

    def test_no_match(self):
        docs = [_make_doc("A", description="sphere gravity")]
        results = self._score_query(docs, "completely unrelated xyz")
        assert len(results) == 0

    def test_exact_name_match_scores_high(self):
        docs = [
            _make_doc("FrictMat", description="friction material model"),
            _make_doc("CohFrictMat", description="cohesive friction material"),
            _make_doc("NewtonIntegrator", description="time integration"),
        ]
        results = self._score_query(docs, "FrictMat")
        assert len(results) > 0
        top_name = results[0][0].name
        # FrictMat should score highest due to exact name match
        assert "Frict" in top_name

    def test_description_match(self):
        docs = [
            _make_doc("A", description="gravity engine for particle simulation"),
            _make_doc("B", description="material properties"),
        ]
        results = self._score_query(docs, "gravity simulation")
        assert len(results) > 0
        assert results[0][0].name == "A"

    def test_keyword_match(self):
        docs = [
            _make_doc("A", keywords=["sphere", "geometry"]),
            _make_doc("B", keywords=["box", "wall"]),
        ]
        results = self._score_query(docs, "sphere")
        assert len(results) > 0
        assert results[0][0].name == "A"

    def test_score_returns_field_breakdown(self):
        docs = [_make_doc("Sphere", description="a sphere body")]
        indexer = BM25Indexer()
        indexer.build(docs)
        scorer = BM25Scorer(indexer)
        score, info = scorer.score("sphere", docs[0])
        assert "field_scores" in info
        assert "name" in info["field_scores"]
        assert "description" in info["field_scores"]
        assert "keywords" in info["field_scores"]


# =========================================================================
# DocSearch result shaping, python_api source
# =========================================================================


def _search(query, top_k):
    return DocSearch.search(query, top_k=top_k, source="python_api")


class TestPythonApiSearch:
    def test_exact_functor_names_win_over_components_and_siblings(self):
        for source in ("python_api", None):
            for name in ("Law2_ScGeom_FrictPhys_CundallStrack", "Ig2_Sphere_Sphere_ScGeom"):
                [top] = DocSearch.search(name, top_k=1, source=source)
                assert top["name"] == name
                assert top["source"] == "python_api"

    def test_exact_lookup_prefers_case_match_between_class_and_function(self):
        assert _search("Sphere", top_k=1)[0]["name"] == "Sphere"
        assert _search("sphere", top_k=1)[0]["name"] == "sphere"

    def test_results_include_valid_browse_path_for_leaf_class(self):
        results = _search("newton integrator", top_k=5)
        match = next(r for r in results if r["name"] == "NewtonIntegrator")
        assert match["browse_path"] == "engine.GlobalEngine.NewtonIntegrator"

    def test_results_include_valid_browse_path_for_tree_node_class(self):
        results = _search("gravity engine", top_k=5)
        match = next(r for r in results if r["name"] == "GravityEngine")
        assert match["browse_path"] == "engine.GlobalEngine.FieldApplier.GravityEngine"

    def test_result_paths_use_forward_slashes_on_every_platform(self):
        # On Windows the doc path came back "engine\X.json"; the category
        # split on "/" then failed and browse_path was None for every result.
        results = _search("newton integrator", top_k=5)
        assert results
        assert all("\\" not in r["path"] for r in results)
        assert all(r["browse_path"] for r in results)

    def test_function_of_any_module_is_found_with_a_path_to_itself(self):
        # Only yade.utils used to be indexed: pack, geom, gridpfacet ... were invisible.
        for query, module in [("randomDensePack", "pack"), ("facetCylinder", "geom"), ("pfacetCreator1", "gridpfacet")]:
            top = _search(query, top_k=3)[0]
            assert top["name"] == query
            assert top["browse_path"] == f"module.{module}.{query}"
            assert top["signature"].startswith(f"{module}.{query}(")
            assert APILoader.resolve_path(top["browse_path"])["level"] == "function"

    def test_module_variable_is_found_with_a_path_to_itself(self):
        # yade.plot's variables (plots, labels, ...) were not in the docs at all.
        for query, name in [("plot.plots", "plots"), ("plot scientific notation axes ticks", "scientific")]:
            top = _search(query, top_k=3)[0]
            assert top["name"] == name
            assert top["browse_path"] == f"module.plot.{name}"
            assert "signature" not in top
            assert APILoader.resolve_path(top["browse_path"])["level"] == "variable"

    def test_member_name_finds_the_class_that_has_it(self):
        # The functions of every module are short documents that share word
        # fragments with member names ("add" in plot.addData): a class that has
        # the member itself must still come first.
        assert _search("addF", top_k=3)[0]["name"] == "ForceContainer"
        assert _search("appendClumped", top_k=3)[0]["name"] == "BodyContainer"
        assert _search("blockedDOFs", top_k=3)[0]["name"] == "State"

    def test_documents_of_the_same_name_are_scored_apart(self):
        # The index was keyed by name: plot.plot, post2d.plot and the plot
        # module overwrote one another and came back with the same score.
        results = [r for r in _search("plot", top_k=20) if r["name"] == "plot"]
        assert {r["browse_path"] for r in results} == {"module.plot", "module.plot.plot", "module.post2d.plot"}
        assert len({r["score"] for r in results}) == 3

    def test_singular_and_plural_queries_find_the_same_thing(self):
        # "membrane" found nothing while "membranes" found yade.gridpfacet;
        # "facets" and "interactions" lost the class of that name.
        assert "gridpfacet" in [r["name"] for r in _search("membrane", top_k=5)]
        assert "Facet" in [r["name"] for r in _search("facets", top_k=5)]
        assert "Interaction" in [r["name"] for r in _search("interactions", top_k=5)]
        assert "sphere" in [r["name"] for r in _search("spheres", top_k=5)]
        assert _search("bodies", top_k=1)[0]["name"] == "Body"

    def test_class_of_a_module_is_found(self):
        names = [r["name"] for r in _search("SpherePack makeCloud", top_k=5)]
        assert "SpherePack" in names
