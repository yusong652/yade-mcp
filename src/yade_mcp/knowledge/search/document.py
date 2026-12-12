"""Unified document model for YADE search system."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class SearchDocument:
    """A searchable document with multi-field content."""

    name: str
    description: str
    keywords: list[str]
    category: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # Preserve original case for CamelCase splitting in tokenizer
        self.keywords = list(self.keywords)

    @property
    def doc_id(self) -> str:
        """What the index files the document under. Names repeat (plot.plot and
        post2d.plot, export.text and ymport.text), so the loader gives each
        document an id of its own; a document built by hand falls back to its name."""
        return str(self.metadata.get("id") or self.name)

    def matches_filters(self, filters: dict[str, Any]) -> bool:
        return all(not (key == "category" and self.category != value) for key, value in filters.items())
