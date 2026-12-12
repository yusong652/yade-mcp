"""Text tokenization for YADE search system.

Handles CamelCase, underscores, dots, and YADE-specific naming conventions
like Ig2_Sphere_Sphere_ScGeom, Law2_ScGeom_FrictPhys_CundallStrack.
"""

import re

from yade_mcp.knowledge.search.preprocessing.stopwords import is_stopword


class TextTokenizer:
    """Tokenizer for YADE technical documentation."""

    WORD_PATTERN = re.compile(r"\b[\w.-]+\b")
    NUMERIC_PATTERN = re.compile(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$")
    TECHNICAL_SINGLE_CHARS = {"x", "y", "z", "r", "n", "t", "o"}

    # YADE abbreviation expansions: short CamelCase parts → full words
    _ABBREVIATIONS: dict[str, str] = {
        "mat": "material",
        "phys": "physics",
        "geom": "geometry",
        "sc": "scalar",
        "coh": "cohesive",
        "frict": "friction",
        "visc": "viscous",
        "elast": "elastic",
        "damp": "damping",
        "disp": "dispatcher",
    }

    # Suffixes to strip, ordered longest-first to avoid partial matches
    _SUFFIX_RULES = [
        "ment",
        "ness",
        "able",
        "ible",
        "ious",
        "ous",
        "ive",
        "ful",
        "less",
        "ing",
        "ion",
        "ity",
        "ial",
        "al",
        "ic",
        "ly",
        "er",
        "ed",
    ]

    # Plurals whose singular no suffix rule gives.
    _IRREGULAR_PLURALS: dict[str, str] = {
        "vertices": "vertex",
        "indices": "index",
        "matrices": "matrix",
        "axes": "axis",
        "radii": "radius",
        "polyhedra": "polyhedron",
        "tetrahedra": "tetrahedron",
    }

    def __init__(self, remove_stopwords: bool = True, min_length: int = 2):
        self.remove_stopwords = remove_stopwords
        self.min_length = min_length

    def tokenize(self, text: str) -> list[str]:
        if not text:
            return []

        original_words = self.WORD_PATTERN.findall(text)
        text_lower = text.lower()
        lowercase_words = self.WORD_PATTERN.findall(text_lower)

        tokens: list[str] = []
        for original_word, word in zip(original_words, lowercase_words):
            if "." in word:
                if self.NUMERIC_PATTERN.match(word):
                    if self._is_valid(word):
                        tokens.append(word)
                else:
                    for orig_part, part in zip(original_word.split("."), word.split(".")):
                        self._split_and_add(orig_part, part, tokens)
            elif "_" in word:
                for orig_part, part in zip(original_word.split("_"), word.split("_")):
                    self._split_and_add(orig_part, part, tokens)
            elif "-" in word:
                for part in word.split("-"):
                    if self._is_valid(part, technical=True):
                        tokens.append(part)
                        self._add_stem(part, tokens)
            else:
                parts = self._split_camel(original_word)
                # Emit full compound word alongside parts for exact name matching
                if len(parts) > 1:
                    full = original_word.lower()
                    if self._is_valid(full):
                        tokens.append(full)
                for part in parts:
                    if self._is_valid(part):
                        tokens.append(part)
                        self._add_stem(part, tokens)

        return tokens

    def _split_and_add(self, original: str, lowered: str, tokens: list[str]) -> None:
        """Split a word part (may contain CamelCase) and add valid tokens."""
        parts = self._split_camel(original)
        if len(parts) > 1:
            full = original.lower()
            if self._is_valid(full, technical=True):
                tokens.append(full)
        for part in parts:
            if self._is_valid(part, technical=True):
                tokens.append(part)
                self._add_stem(part, tokens)

    def _singular(self, word: str) -> str | None:
        """Singular of a plural word, or None when the word does not look plural."""
        if word in self._IRREGULAR_PLURALS:
            return self._IRREGULAR_PLURALS[word]
        if len(word) < 4 or not word.endswith("s") or word.endswith(("ss", "us", "is")):
            return None
        if word.endswith("ies"):
            return word[:-3] + "y"
        if word.endswith(("sses", "xes", "zes", "ches", "shes")):
            return word[:-2]
        return word[:-1]

    def _stem(self, word: str) -> str | None:
        """Simple suffix-stripping stemmer for search matching."""
        for suffix in self._SUFFIX_RULES:
            if word.endswith(suffix) and len(word) - len(suffix) >= 3:
                return word[: -len(suffix)]
        return None

    def _add_stem(self, word: str, tokens: list[str]) -> None:
        """Add singular, stemmed form and abbreviation expansion if applicable."""
        # A plural carries its singular and the singular's stem, so both
        # forms of a word share a token whichever one the query uses.
        singular = self._singular(word)
        if singular and self._is_valid(singular):
            tokens.append(singular)
            word = singular
        stem = self._stem(word)
        if stem and stem != word and self._is_valid(stem):
            tokens.append(stem)
        # Expand YADE abbreviations (both directions)
        if word in self._ABBREVIATIONS:
            tokens.append(self._ABBREVIATIONS[word])
        for abbr, full in self._ABBREVIATIONS.items():
            if word == full and abbr not in tokens:
                tokens.append(abbr)

    def _split_camel(self, word: str) -> list[str]:
        """Split CamelCase, keeping uppercase runs together (VTKRecorder → ['vtk', 'recorder'])."""
        # Insert space before uppercase-lowercase transitions and between lower-upper
        spaced = re.sub(r"([A-Z]+)(?=[A-Z][a-z])", r"\1 ", word)
        spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", spaced)
        parts = spaced.split()
        if len(parts) > 1:
            return [p.lower() for p in parts]
        return [word.lower()]

    def _is_valid(self, word: str, technical: bool = False) -> bool:
        if word.isdigit():
            return True
        if len(word) == 1 and word.lower() in self.TECHNICAL_SINGLE_CHARS:
            return True
        if len(word) < self.min_length:
            return False
        if not any(c.isalnum() for c in word):
            return False
        if self.remove_stopwords and is_stopword(word):
            return False
        return True
