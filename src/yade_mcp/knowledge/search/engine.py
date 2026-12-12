"""High-level YADE API search interface using BM25."""

import json
from pathlib import Path
from typing import Any

from yade_mcp.knowledge.loader import APILoader
from yade_mcp.knowledge.search.document import SearchDocument
from yade_mcp.knowledge.search.indexing.bm25_indexer import BM25Indexer
from yade_mcp.knowledge.search.scoring.bm25_scorer import BM25Scorer

DOCS_ROOT = Path(__file__).parent.parent / "resources" / "python_api_docs"


def _load_all_documents() -> list[SearchDocument]:
    """Load all doc JSONs into SearchDocuments for indexing."""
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
        for func in doc.get("functions", []):
            func_name = func.get("name", "")
            if func_name:
                keywords.append(func_name)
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

        # Module docs (yade.utils, yade.pack, ...): index each function as its
        # own document so a mega-doc doesn't drown under BM25 length
        # normalization, and function names stay exact-match searchable.
        functions = doc.get("functions") or []
        if functions:
            parent_browse = APILoader.build_browse_path(rel_path.split("/", 1)[0], name)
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


class APISearch:
    """YADE API search using BM25 multi-field scoring.

    Builds a fresh index per search for consistency (~50ms for 350 docs).
    """

    @classmethod
    def search(
        cls,
        query: str,
        top_k: int = 10,
        category: str | None = None,
    ) -> list[dict[str, Any]]:
        """Search YADE API documentation by keywords; returns top_k results sorted by score."""
        documents = _load_all_documents()

        if category:
            documents = [d for d in documents if d.category == category]

        indexer = BM25Indexer()
        indexer.build(documents)
        scorer = BM25Scorer(indexer)

        scored = scorer.batch_score(query, documents)
        scored.sort(key=lambda x: x[1], reverse=True)

        results: list[dict[str, Any]] = []
        for doc, score, _info in scored[:top_k]:
            category_dir = str(doc.metadata.get("path", "")).split("/", 1)[0]
            result = {
                "name": doc.name,
                "category": doc.category,
                "description": doc.description[:150],
                "score": round(score, 3),
                "parent": doc.metadata.get("parent", ""),
                "path": doc.metadata.get("path", ""),
                "browse_path": doc.metadata.get("browse_path") or APILoader.build_browse_path(category_dir, doc.name),
            }
            if doc.metadata.get("signature"):
                result["signature"] = doc.metadata["signature"]
            results.append(result)

        return results
