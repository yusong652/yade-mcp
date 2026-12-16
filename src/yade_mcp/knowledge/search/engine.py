"""Keyword search over the documentation sources, using BM25."""

import json
import re
from pathlib import Path
from typing import Any

from yade_mcp.knowledge.examples import ExamplesLoader
from yade_mcp.knowledge.loader import APILoader
from yade_mcp.knowledge.manual import ManualLoader
from yade_mcp.knowledge.search.document import SearchDocument
from yade_mcp.knowledge.search.indexing.bm25_indexer import BM25Indexer
from yade_mcp.knowledge.search.scoring.bm25_scorer import BM25Scorer

DOCS_ROOT = Path(__file__).parent.parent / "resources" / "python_api_docs"

_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _python_api_documents() -> list[SearchDocument]:
    """The python_api tree as search documents: one per class or module, and one per module function or variable."""
    documents: list[SearchDocument] = []

    for json_path in DOCS_ROOT.rglob("*.json"):
        if json_path.name == "index.json":
            continue
        try:
            with open(json_path, encoding="utf-8") as f:
                doc = json.load(f)
        except (json.JSONDecodeError, OSError):
            continue

        name = doc.get("name", json_path.stem)
        description = doc.get("description", "")
        category = doc.get("category", "")
        parent = doc.get("parent", "")

        # Build keywords from: name, parent, category, attribute names/descriptions, method names,
        # plus any hand-authored search_keywords (the words a user says for something the
        # documentation never spells out that way).
        keywords: list[str] = [name, category, parent]
        members: set[str] = set()  # the class's own attributes and methods, for exact-name matching
        keywords.extend(doc.get("search_keywords", []))
        for attr in doc.get("attributes", []):
            attr_name = attr.get("name", "")
            if attr_name:
                keywords.append(attr_name)
                if not attr.get("inherited_from"):
                    members.add(attr_name.lower())
            attr_desc = attr.get("description", "")
            if attr_desc:
                keywords.append(attr_desc)
        for member in doc.get("functions", []) + doc.get("variables", []):  # of a module
            member_name = member.get("name", "")
            if member_name:
                keywords.append(member_name)
        for method in doc.get("methods", []):
            method_name = method.get("name", "")
            if method_name:
                keywords.append(method_name)
                members.add(method_name.lower())

        rel_path = json_path.relative_to(DOCS_ROOT).as_posix()  # "/" on Windows too: split below, shown to the agent
        documents.append(
            SearchDocument(
                name=name,
                description=description,
                keywords=keywords,
                category=category,
                metadata={"id": rel_path, "path": rel_path, "parent": parent, "members": members},
            )
        )

        # Module docs (yade.utils, yade.pack, ...): index each function and
        # each variable as its own document so a mega-doc doesn't drown under
        # BM25 length normalization, and their names stay exact-match searchable.
        functions = doc.get("functions") or []
        variables = doc.get("variables") or []
        if functions or variables:
            parent_browse = APILoader.build_browse_path(rel_path.split("/", 1)[0], name)
            for variable in variables:
                var_name = variable.get("name", "")
                if not var_name:
                    continue
                documents.append(
                    SearchDocument(
                        name=var_name,
                        description=variable.get("description", ""),
                        keywords=[var_name, name, *variable.get("search_keywords", [])],
                        category=name,
                        metadata={
                            "id": f"{rel_path}#{var_name}",
                            "path": rel_path,
                            "parent": name,
                            "browse_path": f"{parent_browse}.{var_name}" if parent_browse else None,
                        },
                    )
                )
            for func in functions:
                func_name = func.get("name", "")
                if not func_name:
                    continue
                documents.append(
                    SearchDocument(
                        name=func_name,
                        description=func.get("description", ""),
                        keywords=[func_name, name, *func.get("search_keywords", [])],
                        category=name,
                        metadata={
                            "id": f"{rel_path}#{func_name}",
                            "path": rel_path,
                            "parent": name,
                            "browse_path": f"{parent_browse}.{func_name}" if parent_browse else None,
                            "signature": func.get("signature", ""),
                        },
                    )
                )

    return documents


def _manual_documents() -> list[SearchDocument]:
    """The manual as search documents: one per file and per section, found by its title and its own text."""
    return [
        SearchDocument(
            name=node["title"],
            description=node["text"],
            keywords=names[:-1],  # where it sits: the file and the sections above
            category="manual",
            metadata={"id": "manual:" + "/".join(names), "browse_path": "/".join(names)},
        )
        for names, node in ManualLoader.walk()
    ]


def _examples_documents() -> list[SearchDocument]:
    """The example scripts as search documents: one per script.

    A script is found by its file name, by what it says of itself, and by its
    directories and the YADE names it uses. Those names are keywords and no part
    of its name: a class name must find the class before the scripts that use it.
    """
    return [
        SearchDocument(
            name=names[-1].removesuffix(".py"),
            description=script.get("header", ""),
            keywords=[*names[:-1], *script["uses"]],
            category="examples",
            metadata={
                "id": "examples:" + "/".join(names),
                "browse_path": "/".join(names),
                "uses": {used.lower() for used in script["uses"]},
            },
        )
        for names, script in ExamplesLoader.walk_scripts()
    ]


_SOURCES = {"python_api": _python_api_documents, "manual": _manual_documents, "examples": _examples_documents}


class DocSearch:
    """Documentation search using BM25 multi-field scoring.

    Builds a fresh index per search, so there is no stale state. Without a
    source every tree is in the one index, and one ranking covers them all.
    """

    @classmethod
    def search(cls, query: str, top_k: int = 10, source: str | None = None) -> list[dict[str, Any]]:
        """Search by keywords in one source, or in all of them; returns top_k results, best first."""
        documents: list[SearchDocument] = []
        origin: dict[str, str] = {}
        for name, load in _SOURCES.items():
            if source in (None, name):
                loaded = load()
                origin.update((doc.doc_id, name) for doc in loaded)
                documents.extend(loaded)

        indexer = BM25Indexer()
        indexer.build(documents)
        scorer = BM25Scorer(indexer)

        scored = scorer.batch_score(query, documents)
        scored.sort(key=lambda x: x[1], reverse=True)
        if source == "examples":
            # One YADE name asked of the examples alone means "the scripts that use it": those come
            # first, in the order of their scores. Not across sources, or the 236 scripts with a
            # NewtonIntegrator would stand before every other class; and not in a query of several
            # words, where "sphere" or "box" is as likely a word as the function of that name.
            words = _WORD.findall(query) if len(query.split()) == 1 else []
            asked = words[-1].lower() if words else None  # "pack.randomDensePack" asks for randomDensePack
            scored.sort(key=lambda x: asked in x[0].metadata["uses"], reverse=True)

        elif _WORD.fullmatch(identifier := query.strip()):
            # A bare Python identifier is a lookup, not a keyword query.
            # Keep BM25 scores for display and for ordering the remaining hits.
            folded = identifier.lower()
            exact = {
                doc.doc_id: doc
                for doc in documents
                if origin[doc.doc_id] == "python_api" and doc.name.lower() == folded
            }
            if exact:
                scored_ids = {doc.doc_id for doc, _, _ in scored}
                scored.extend((doc, 0.0, {}) for doc_id, doc in exact.items() if doc_id not in scored_ids)
                scored.sort(
                    key=lambda hit: (2 if hit[0].name == identifier else 1) if hit[0].doc_id in exact else 0,
                    reverse=True,
                )

        results: list[dict[str, Any]] = []
        for doc, score, _info in scored[:top_k]:
            category_dir = str(doc.metadata.get("path", "")).split("/", 1)[0]
            result = {
                "name": doc.name,
                "source": origin[doc.doc_id],
                "category": doc.category,
                "description": doc.description,
                "score": round(score, 3),
                "parent": doc.metadata.get("parent", ""),
                "path": doc.metadata.get("path", ""),
                "browse_path": doc.metadata.get("browse_path") or APILoader.build_browse_path(category_dir, doc.name),
            }
            if doc.metadata.get("signature"):
                result["signature"] = doc.metadata["signature"]
            results.append(result)

        return results
