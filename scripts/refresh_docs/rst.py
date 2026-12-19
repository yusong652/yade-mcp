"""rst as plain text: what a reader of text needs, with the wording left alone.

Shared by the API refresh (docstrings) and the manual build. Needs no YADE.
"""

import inspect
import re

# label, <target>, stray text ("=True"). YADE also writes the role without its
# first colon (yref:`GridNode`) and with a space before the backtick.
_YREF = re.compile(r":?\byref:\s?`([^<`]*)(?:<[^>`]*>)?([^`\s]*)`")
_YUPDATE = re.compile(r"\|yupdate\|")
_YCOMP = re.compile(r"\|ycomp\|")
_STRIP_MARKERS = re.compile(r"\s*:y(?:default|attrtype|attrflags):`[^`]*`")
# Broader rST cleanup (after the YADE-specific markers have been handled).
_RST_REF = re.compile(r":ref:`([^<`]*)(?:<[^`]*>)?`")
_RST_DOC = re.compile(r":doc:`([^<`]*)(?:<[^`]*>)?`")
_RST_CITATION = re.compile(r"\[([A-Za-z][a-zA-Z]+\d{4}[a-z]?)\]_")
_YDEPRECATED = re.compile(r"\|ydeprecated\|\s*")
_RST_INLINE_LITERAL = re.compile(r"``([^`]+)``")
_RST_DOUBLE_UNDER = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)__")  # rST target suffix
_RST_ROLE = re.compile(r":[a-z]+:`([^<`]*)(?:<[^`]*>)?`")  # :ysrc:`path`, :obj:`x<y>` ...
_RST_LINK = re.compile(r"`([^<`]+?)\s*<([^>`]+)>`_+")  # `text <url>`_


def _clean_desc(doc):
    if not doc:
        return ""
    s = _STRIP_MARKERS.sub("", doc)
    # YADE cross-refs read as their label, the class kept:
    # :yref:`Body::state` → Body.state, :yref:`radius<Sphere.radius>` → radius
    s = _YREF.sub(lambda m: m.group(1).strip().replace("::", ".") + m.group(2), s)
    s = _YUPDATE.sub("(auto-updated)", s)
    s = _YCOMP.sub("(auto-computed)", s)
    s = _YDEPRECATED.sub("Deprecated: ", s)
    # Generic rST: :ref:`label<target>` / :doc:`label<target>` → label
    s = _RST_REF.sub(lambda m: m.group(1) or "", s)
    s = _RST_DOC.sub(lambda m: m.group(1) or "", s)
    s = _RST_ROLE.sub(lambda m: m.group(1).strip(), s)
    s = _RST_LINK.sub(lambda m: f"{m.group(1)} ({m.group(2)})", s)
    # ``inline literal`` → plain text (keep the value, drop the markers).
    s = _RST_INLINE_LITERAL.sub(lambda m: m.group(1), s)
    # [Foo2005]_ citation → (Foo 2005) so the reference still carries meaning.
    s = _RST_CITATION.sub(lambda m: f"({m.group(1)})", s)
    # rST escaped spaces, as in "O.timingEnabled\ ==\ True". A backslash that
    # starts a LaTeX command ($\rho$, \frac{..}) is part of the formula.
    s = re.sub(r"\s*\\(?:\s+|$)", " ", s)
    s = re.sub(r"\\([*_`])", r"\1", s)  # \*\*kw → **kw
    return " ".join(s.split()).strip()


_STATIC_ATTR_BLOCK = re.compile(r"\n\s*\.\. ystaticattr::")
_STATIC_ATTR_HEAD = re.compile(r"[ \t]*(?:\w+\.)?(\w+)[^\n]*\n")  # " Gl1_Sphere.quality(=1.0)"


def _static_attr_docs(doc):
    """What a class docstring says of each static attribute, by attribute name.

    YADE documents a static attribute in a ``.. ystaticattr:: Class.name(=default)``
    block of the class docstring; the attribute has no docstring of its own.
    """
    if not isinstance(doc, str):
        return {}
    docs = {}
    for block in _STATIC_ATTR_BLOCK.split("\n" + doc)[1:]:
        head = _STATIC_ATTR_HEAD.match(block)
        if head:
            docs[head.group(1)] = block[head.end() :]
    return docs


def _clean_class_desc(doc):
    """Clean a whole class or module docstring, keeping its paragraphs.

    ``.. ystaticattr::`` blocks are dropped here: each goes to its attribute
    under ``attributes`` (see _static_attr_docs).
    """
    if not doc:
        return ""
    cut = _STATIC_ATTR_BLOCK.search("\n" + doc)
    if cut:
        doc = ("\n" + doc)[: cut.start()]
    return _clean_text(doc)


_OWN_LINE = re.compile(r"^(?:[*-] |#\. |\d+\. |>>> |\.\.\. |:\w+[^:]*: )")
_DIRECTIVE = re.compile(r"^\.\. ?([\w-]+)::\s*(.*)$")
_TARGET = re.compile(r"^\.\. _[^:]+:\s*$")  # ".. _label:"
_OPTION = re.compile(r"^:[\w-]+:(?:\s.*)?$")  # ":width: 9cm" right under a directive
_ADMONITIONS = {"note", "warning", "attention", "caution", "danger", "error", "hint", "important", "tip", "seealso"}
_LITERAL_DIRECTIVES = {"code-block", "code", "sourcecode", "ipython", "parsed-literal"}


def _clean_text(doc):
    """Clean a docstring but keep its shape.

    Paragraphs, list items, doctest lines and ``:param x:`` fields each stay
    on a line of their own (a wrapped sentence is still joined). Code and
    formula blocks keep their lines and indentation. A directive gives up
    its marker, not its text: ``.. note:: x`` reads "Note: x", ``.. math:: f``
    leaves the formula, ``.. code-block:: python`` leaves the code. Figures
    and link targets, which only a rendered page can use, are dropped.
    """
    if not doc:
        return ""
    paragraphs, lines = [], []
    literal_base = literal_indent = None  # indent of the line opening a literal block / of the block itself
    under_directive = False  # option lines may follow
    start_line = False  # the next text line does not continue the previous one
    text_indent = None  # indent of the previous text line of this paragraph

    raws = inspect.cleandoc(doc.expandtabs(4)).splitlines()
    indents = [len(raw) - len(raw.lstrip()) for raw in raws]
    for number, raw in enumerate(raws):
        text = raw.strip()
        indent = indents[number]
        if not text:
            if lines:
                paragraphs.append("\n".join(lines))
                lines = []
            under_directive = False
            text_indent = None
            continue
        if literal_base is not None:
            if indent > literal_base:
                if under_directive and _OPTION.match(text):
                    continue
                under_directive = False
                if literal_indent is None:  # the least indented line of the block, so a drawing keeps its shape
                    block = []
                    for later in range(number, len(raws)):
                        if raws[later].strip():
                            if indents[later] <= literal_base:
                                break
                            block.append(indents[later])
                    literal_indent = min(block)
                lines.append(" " * (indent - literal_indent) + text)
                continue
            literal_base = literal_indent = None
            start_line = True
        if _TARGET.match(text):
            continue
        directive = _DIRECTIVE.match(text)
        if directive:
            kind, inline = directive.group(1), directive.group(2).strip()
            under_directive = True
            if kind in _LITERAL_DIRECTIVES or (kind == "math" and not inline):
                literal_base = indent
            elif kind == "math":
                lines.append(inline)
                start_line = True
            elif kind in _ADMONITIONS:
                lines.append((kind.capitalize() + ": " + _clean_desc(inline)).strip())
                start_line = False
            elif kind == "admonition":
                lines.append(_clean_desc(inline).rstrip(":") + ":")
                start_line = False
            continue
        if under_directive and _OPTION.match(text):
            continue
        under_directive = False
        if text.endswith("::"):  # "like this::" opens a literal block
            literal_base = indent
            text = text[:-1] if len(text) > 2 else ""
        line = _clean_desc(text)
        if not line:
            continue
        # A line indented less than the one before it starts something new:
        # the next term of a definition list ("spheres\n\tSaves positions...").
        dedented = text_indent is not None and indent < text_indent
        if lines and not start_line and not dedented and not _OWN_LINE.match(line):
            lines[-1] += " " + line
        else:
            lines.append(line)
        start_line = False
        text_indent = indent
    if lines:
        paragraphs.append("\n".join(lines))
    return "\n\n".join(paragraphs)
