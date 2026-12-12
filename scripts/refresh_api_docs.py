"""Refresh YADE API doc JSONs against runtime ground truth.

Runs inside the yade-dev container. Reads and writes /docs_output,
which is bind-mounted to src/yade_mcp/knowledge/resources/python_api_docs
on the host (see docker/run.sh).

Strategy:
- Iterate yade.wrapper.* and default-instantiate every class that can be.
- Extract each attribute from the class MRO's property descriptors, parse
  the boost.python docstring for :ydefault:/:yattrtype:/:yattrflags:, fall
  back to live values for type/default.
- Write the result over the existing JSON file (by class name). The
  runtime is authoritative: descriptions, attributes, types and defaults
  are what this build says. Two things survive a refresh: descriptions
  listed in _HAND_WRITTEN, and fields added by hand beside a description
  (search_keywords, examples, ...). Editing a description in a JSON does
  not last; put it in _HAND_WRITTEN.
- A class this build does not have keeps its JSON untouched.
- A wrapper class this build has and the docs do not gets a new JSON and
  its place in index.json's tree, from its MRO.
- Separately, document the Python modules (yade.utils, yade.pack, ...):
  module/<name>.json with the module's functions, plus one JSON per class
  the module defines itself (SpherePack, the math types, ...). yade.qt only
  imports in a desktop session; add it from one with
  ``refresh_api_docs.main(modules=["qt"], classes=False)``.

Invoke from a YADE console (interactive or via MCP bridge):

    exec(open("/usr/local/lib/python3.10/dist-packages/yade_mcp_bridge/.."
              "/scripts/refresh_api_docs.py").read())

or (simpler inside the bridged session)::

    import refresh_api_docs; refresh_api_docs.main()

Outside the container (a native or WSL YADE), point YADE_MCP_DOCS_ROOT
at the docs tree and run the script headless::

    YADE_MCP_DOCS_ROOT=<repo>/src/yade_mcp/knowledge/resources/python_api_docs \
        yade -n -x scripts/refresh_api_docs.py
"""

import importlib
import inspect
import json
import os
import re
import sys
import traceback

import yade.wrapper as w  # type: ignore

# The container mounts the docs tree at /docs_output; anywhere else (a
# native or WSL YADE) point YADE_MCP_DOCS_ROOT at the checkout's
# src/yade_mcp/knowledge/resources/python_api_docs.
DOC_ROOT = os.environ.get("YADE_MCP_DOCS_ROOT", "/docs_output")

# --- docstring parsing ---------------------------------------------------

_FLAG = re.compile(r":yattrflags:`(\d+)`")
_TYPE = re.compile(r":yattrtype:`([^`]*)`")
_DEFAULT = re.compile(r":ydefault:`([^`]*)`")
# label, <target>, stray text ("=True"). YADE also writes the role without its
# first colon (yref:`GridNode`) and with a space before the backtick.
_YREF = re.compile(r":?\byref:\s?`([^<`]*)(?:<[^>`]*>)?([^`\s]*)`")
_YUPDATE = re.compile(r"\|yupdate\|")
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

_TYPE_MAP = {
    "Real": "float",
    "double": "float",
    "float": "float",
    "int": "int",
    "unsigned int": "int",
    "unsigned": "int",
    "unsigned long": "int",
    "size_t": "int",
    "long": "int",
    "long long": "int",
    "short": "int",
    "bool": "bool",
    "Vector3r": "Vector3",
    "Vector2r": "Vector2",
    "Vector3i": "Vector3i",
    "Vector2i": "Vector2i",
    "Vector6r": "Vector6",
    "Vector6i": "Vector6i",
    "Matrix3r": "Matrix3",
    "Matrix6r": "Matrix6",
    "MatrixXr": "MatrixX",
    "VectorXr": "VectorX",
    "Quaternionr": "Quaternion",
    "std::string": "str",
    "string": "str",
    "void": "None",
    "NoneType": "None",
}

_DEFAULT_ALIASES = {
    "Vector3r::Zero()": "(0, 0, 0)",
    "Vector2r::Zero()": "(0, 0)",
    "Vector6r::Zero()": "(0, 0, 0, 0, 0, 0)",
    "Matrix3r::Zero()": "Matrix3.Zero",
    "Matrix3r::Identity()": "Matrix3.Identity",
    "Quaternionr::Identity()": "Quaternion.Identity",
}

# Type hints keyed by attribute name, used when the boost.python docstring
# lacks a :yattrtype: marker (computed read-only properties, boost.python
# meta-attrs, and attrs on uninstantiable classes in the TriaxialStressController
# and DeformableElement families). These are docstring-verified name → type
# mappings — do not add without checking the attribute is really what you think.
_ATTR_TYPE_HINTS = {
    # boost.python / YADE meta
    "bases": "list[str]",
    "dispIndex": "int",
    "timingDeltas": "TimingDeltas",
    "execTime": "int",
    "execCount": "int",
    "comm": "int",
    # TriaxialStressController family — read-only computed scalars
    "boxVolume": "float",
    "particlesVolume": "float",
    "spheresVolume": "float",
    "porosity": "float",
    "max_vel1": "float",
    "max_vel2": "float",
    "max_vel3": "float",
    "strain": "Vector3",
    "strainRate": "Vector3",
    # FEM element geometry
    "elementframe": "Matrix3",
}

# Sensible empty defaults by type when :ydefault: is explicitly empty.
# Eigen types are the tricky ones — Vector3r() / Matrix3r() do NOT
# zero-initialise (Eigen leaves them as uninitialised memory for
# performance), so reading them off a freshly-constructed instance
# returns garbage. The YADE convention is that empty :ydefault: on an
# Eigen type means "construct the zero element", so we substitute the
# convention here.
_EMPTY_DEFAULT_BY_TYPE = {
    "str": '""',
    "Vector3": "(0, 0, 0)",
    "Vector2": "(0, 0)",
    "Vector6": "(0, 0, 0, 0, 0, 0)",
    "Vector3i": "(0, 0, 0)",
    "Vector2i": "(0, 0)",
    "Matrix3": "Matrix3.Zero",
    "Matrix6": "Matrix6.Zero",
    "Quaternion": "Quaternion.Identity",
    # Transient / diagnostic objects that are nullable by design.
    "TimingDeltas": "None",
    "NodeMap": "None",
    "NodePairsMap": "None",
}
# Type names that are shared_ptr-like references (nullable, default None).
_POINTER_TYPE_RE = re.compile(
    r"^(MatchMaker|Body|Cell|Shape|State|Material|Interaction|Scene|Bound"
    r"|IGeom|IPhys|Functor|BoundFunctor|ShapeFunctor|Dispatcher"
    r"|FluidDomainBbox|Subdomain|LevelSet)(?:<.*>)?$"
)


def _py_type(cpp):
    if not cpp:
        return None
    cpp = cpp.strip()
    if cpp in _TYPE_MAP:
        return _TYPE_MAP[cpp]
    # Normalise container types whether or not they carry the std:: prefix.
    for prefix in ("std::vector<", "vector<"):
        if cpp.startswith(prefix) and cpp.endswith(">"):
            inner = cpp[len(prefix) : -1].strip()
            return f"list[{_py_type(inner) or inner}]"
    for prefix in ("std::list<", "list<"):
        if cpp.startswith(prefix) and cpp.endswith(">"):
            inner = cpp[len(prefix) : -1].strip()
            return f"list[{_py_type(inner) or inner}]"
    if cpp.startswith("shared_ptr<") and cpp.endswith(">"):
        return _py_type(cpp[len("shared_ptr<") : -1].strip()) or cpp[len("shared_ptr<") : -1].strip()
    return cpp


def _clean_desc(doc):
    if not doc:
        return ""
    s = _STRIP_MARKERS.sub("", doc)
    # YADE cross-refs read as their label, the class kept:
    # :yref:`Body::state` → Body.state, :yref:`radius<Sphere.radius>` → radius
    s = _YREF.sub(lambda m: m.group(1).strip().replace("::", ".") + m.group(2), s)
    s = _YUPDATE.sub("(auto-updated)", s)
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


def _clean_class_desc(doc):
    """Clean a whole class or module docstring, keeping its paragraphs.

    ``.. ystaticattr::`` blocks are dropped: static attributes are listed
    under ``attributes`` already.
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


def _clean_default(raw):
    if not raw:
        return ""
    v = raw.strip()
    for k, rep in _DEFAULT_ALIASES.items():
        v = v.replace(k, rep)
    return v


_GARBAGE_EXP = re.compile(r"e[+-]\d{3,}")
_MEMORY_ADDRESS = re.compile(r"\bat 0x[0-9a-f]+")

# Attributes whose value on a fresh instance describes the scrape itself
# (who ran it, on which host, for how long, with which engines loaded)
# or is uninitialised memory — not a default worth documenting. Keyed by
# (defining class, attribute).
_SCRAPE_DEPENDENT_ATTRS = {
    ("Scene", "tags"),  # author=user~(user@host), isoTime, id
    ("Omega", "realtime"),
    ("Omega", "engines"),
    ("MPIBodyContainer", "subdomainRank"),
    # Not initialised by C++: zero on most runs, garbage on some.
    ("CpmPhys", "sigmaN"),
    ("MortarPhys", "sigmaN"),
    ("MortarPhys", "sigmaT"),
}


def _looks_like_uninitialised(r):
    """Guess whether a repr'd value is Eigen/C++ uninitialised memory.

    YADE C++ uses `Real field;` and `Vector3r field;` patterns that do
    NOT zero-init on some fields — reading them off a fresh instance
    returns values like 1.39e-309 (denormal) or 4.27e+180 (random high
    bits). We suppress those and let the caller fall back to a type-
    appropriate empty default via _normalise_default().
    """
    if not r:
        return False
    return bool(_GARBAGE_EXP.search(r))


def _repr_default(v):
    try:
        r = repr(v)
    except Exception:
        return ""
    # Suppress unhelpful object reprs; caller decides what to do.
    if r.startswith("<") and r.endswith(">"):
        return ""
    if _looks_like_uninitialised(r):
        return ""
    # A live object's repr carries its address, different on every run.
    if _MEMORY_ADDRESS.search(r):
        return ""
    if len(r) > 80:
        r = r[:77] + "..."
    return r


# --- runtime extraction --------------------------------------------------


_METHOD_ARG = re.compile(
    r"\(\s*(?P<type>[^)]+?)\s*\)\s*(?P<name>\w+)(?:\s*=\s*(?P<default>[^,\[\]]+))?"
)


def _parse_method_doc(raw):
    """Parse a boost.python method docstring.

    Format looks like::

        \\nfuncname( (Class)arg1, (int)id, (str)s='hi' [, (bool)q=False]) -> ReturnType :
            Free-form description that may span lines. A single method may
            have multiple overload blocks — we only parse the first.

    Returns a dict with name/args/returns/description, or None when the
    docstring doesn't match the boost.python convention (e.g. pure Python
    helpers added at module level).
    """
    if not raw:
        return None
    text = raw.lstrip()
    # funcname(
    open_paren = text.find("(")
    if open_paren < 1:
        return None
    name = text[:open_paren].strip()
    if not name.isidentifier():
        return None

    # Paren-matched scan to the closing ) of the signature.
    depth = 0
    i = open_paren
    end = -1
    while i < len(text):
        c = text[i]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                end = i
                break
        i += 1
    if end < 0:
        return None
    args_raw = text[open_paren + 1 : end]
    tail = text[end + 1 :].lstrip()

    ret = "None"
    if tail.startswith("->"):
        tail = tail[2:].lstrip()
        colon = tail.find(":")
        if colon >= 0:
            ret = tail[:colon].strip()
            tail = tail[colon + 1 :]
    elif tail.startswith(":"):
        tail = tail[1:]

    desc = _clean_text(tail)

    args = []
    for am in _METHOD_ARG.finditer(args_raw):
        entry = {
            "name": am.group("name"),
            "type": _py_type(am.group("type")) or am.group("type"),
        }
        if am.group("default"):
            entry["default"] = _MEMORY_ADDRESS.sub("at 0x...", am.group("default").strip())
        args.append(entry)
    # Drop the boost.python self-arg (first param is the class instance).
    if args and args[0]["name"] in ("arg1", "self"):
        args = args[1:]

    return {
        "name": name,
        "args": args,
        "returns": _py_type(ret) or ret,
        "description": desc,
    }


def _parse_python_method(name, fn, bound=True):
    """Describe a method written in Python (boost.python ones carry their
    signature in the docstring and are handled by _parse_method_doc)."""
    if not inspect.isfunction(fn):
        return None
    args = []
    for param in list(inspect.signature(fn).parameters.values())[1 if bound else 0 :]:
        entry = {"name": param.name, "type": "auto"}
        if param.default is not inspect.Parameter.empty:
            entry["default"] = _MEMORY_ADDRESS.sub("at 0x...", repr(param.default))
        args.append(entry)
    return {"name": name, "args": args, "returns": "auto", "description": _clean_text(inspect.getdoc(fn) or "")}


def _normalise_default(default, py_type):
    """If :ydefault: was explicitly empty, substitute a type-appropriate
    empty literal so downstream readers see e.g. `[]` / `None` instead
    of a naked empty string.
    """
    if default:
        return default
    if not py_type:
        return default
    if py_type in _EMPTY_DEFAULT_BY_TYPE:
        return _EMPTY_DEFAULT_BY_TYPE[py_type]
    if py_type.startswith("list["):
        return "[]"
    if _POINTER_TYPE_RE.match(py_type):
        return "None"
    return default


def _extract_attr_from_descriptor(name, klass, descr, cls, dict_defaults, inst):
    """Build one attribute entry from a property descriptor.

    dict_defaults / inst may be None when cls() failed — we still get
    type/default/flags from the :ydefault:/:yattrtype:/:yattrflags:
    markers embedded in the boost.python docstring, which is what
    YADE_CLASS_BASE_ATTRS_DEF emits for every serialized attr anyway.
    """
    raw = descr.__doc__ or ""
    flag_m = _FLAG.search(raw)
    type_m = _TYPE.search(raw)
    default_m = _DEFAULT.search(raw)

    flags = int(flag_m.group(1)) if flag_m else 0
    is_readonly = bool(flags & 2) or bool(_YUPDATE.search(raw))
    in_dict = dict_defaults is not None and name in dict_defaults
    is_nosave = bool(flags & 1) or (dict_defaults is not None and not in_dict)

    py_type = _py_type(type_m.group(1)) if type_m else None

    # YADE_CLASS_BASE_ATTRS_DEF emits `:ydefault:`` (empty) when the field
    # is just default-constructed by the C++ compiler. For scalar / string
    # types we can fall through to live instance inspection — they zero-init.
    # For Eigen types (Vector3r / Matrix3r / Quaternionr) the default
    # constructor leaves memory uninitialised, so reading from a fresh
    # instance returns random-looking garbage. We handle those in
    # _normalise_default() via _EMPTY_DEFAULT_BY_TYPE instead.
    explicit_default = default_m.group(1).strip() if default_m else ""
    _eigen_types = {"Vector3", "Vector2", "Vector6", "Vector3i", "Vector2i",
                    "Matrix3", "Matrix6", "Quaternion"}
    trust_instance = py_type not in _eigen_types

    if explicit_default:
        default = _clean_default(explicit_default)
    elif trust_instance and in_dict:
        default = _repr_default(dict_defaults[name])
    elif trust_instance and inst is not None:
        try:
            default = _repr_default(getattr(inst, name))
        except Exception:
            default = ""
    else:
        default = ""

    if not py_type:
        if in_dict:
            try:
                py_type = type(dict_defaults[name]).__name__
            except Exception:
                pass
        elif inst is not None:
            try:
                py_type = type(getattr(inst, name)).__name__
            except Exception:
                pass
    # Final fallback: attr-name hint dict for meta/computed props that
    # don't carry :yattrtype: markers.
    if not py_type or py_type == "auto":
        py_type = _ATTR_TYPE_HINTS.get(name, "auto")

    if (klass.__name__, name) in _SCRAPE_DEPENDENT_ATTRS:
        default = ""
    default = _normalise_default(default, py_type)

    attr = {
        "name": name,
        "type": py_type,
        "default": default,
        "description": _clean_text(raw),
    }
    if is_readonly:
        attr["read_only"] = True
    if is_nosave:
        attr["no_save"] = True
    if klass is not cls:
        attr["inherited_from"] = klass.__name__
    return attr


def extract_class(cls, allow_instantiation=True):
    """Return (class_desc, attrs, methods).

    When ``allow_instantiation`` is False, the extractor does not call
    ``cls()`` at all — useful as a retry path after a segfault, where
    the property-descriptor docstrings are the only safe metadata
    source. Python-side ``:ydefault:/:yattrtype:/:yattrflags:`` markers
    cover every serialized attribute, so this path still produces
    complete output for normal YADE_CLASS_BASE_ATTRS_DEF classes.
    """
    class_desc = _clean_class_desc(cls.__doc__)

    inst = None
    dict_defaults = None
    if allow_instantiation:
        try:
            inst = cls()
            dict_defaults = inst.dict()
        except Exception:
            pass

    # MRO walk: first-defining-class wins.
    prop_descriptors = {}
    method_descriptors = {}
    prop_order = []
    method_order = []
    try:
        mro = cls.__mro__
    except Exception:
        return class_desc, [], []

    for klass in mro:
        try:
            items = list(klass.__dict__.items())
        except Exception:
            continue
        for name, descr in items:
            if name.startswith("_"):
                continue
            if isinstance(descr, property):
                if name in prop_descriptors:
                    continue
                prop_descriptors[name] = (klass, descr)
                prop_order.append(name)
            elif callable(descr) and not isinstance(descr, type):
                if name in method_descriptors:
                    continue
                method_descriptors[name] = (klass, descr)
                method_order.append(name)

    attrs = []
    for name in prop_order:
        klass, descr = prop_descriptors[name]
        attrs.append(
            _extract_attr_from_descriptor(name, klass, descr, cls, dict_defaults, inst)
        )

    methods = []
    for name in method_order:
        klass, fn = method_descriptors[name]
        static = isinstance(fn, staticmethod)
        fn = getattr(fn, "__func__", fn)
        parsed = _parse_method_doc(fn.__doc__) or _parse_python_method(name, fn, bound=not static)
        if parsed is None:
            # callable with no parseable doc — emit a stub so we at
            # least record existence
            parsed = {"name": name, "args": [], "returns": "auto", "description": ""}
        parsed["name"] = name
        if static:
            parsed["static"] = True
        if klass is not cls:
            parsed["inherited_from"] = klass.__name__
        methods.append(parsed)

    return class_desc, attrs, methods


# --- merge with existing JSON -------------------------------------------


def build_path_index(root):
    """Map ClassName → absolute path of the existing JSON file."""
    index = {}
    for dirpath, _, files in os.walk(root):
        for f in files:
            if not f.endswith(".json") or f == "index.json":
                continue
            index[f[:-5]] = os.path.join(dirpath, f)
    return index


# Descriptions written by hand, for the few classes whose docstring says
# too little to an agent. Everything else in the tree is what YADE's own
# docstrings say, as this script cleans them: a refresh rewrites it, so a
# hand-written text has to be listed here to survive. Keys are a class name,
# or (class name, attribute or method name).
_HAND_WRITTEN = {
    "Body": "A simulation body with shape, material, state, and bound.",
    "BodyContainer": "Container for all bodies, accessed as O.bodies.",
    "NewtonIntegrator": (
        "Integrate acceleration to velocity and velocity to position using Newton's second law. "
        "Handles both translational and rotational motion. Most common integrator in YADE simulations."
    ),
    ("NewtonIntegrator", "damping"): (
        "Non-viscous damping coefficient (0-1). Applies numerical damping to accelerations to help reach "
        "quasi-static equilibrium faster. 0 = no damping, typically 0.2-0.4."
    ),
    ("NewtonIntegrator", "gravity"): (
        "Gravitational acceleration applied to all dynamic bodies. Example: (0, 0, -9.81) for Earth gravity."
    ),
    ("NewtonIntegrator", "exactAsphericalRot"): (
        "Use exact aspherical body rotation integration. More accurate for non-spherical bodies (clumps)."
    ),
    "ForceContainer": (
        "Forces and torques acting on bodies, accessed as O.forces. Read them with f(id) and t(id); "
        "apply your own with addF and addT (for one step, then reset by ForceResetter) or with "
        "setPermF and setPermT (kept until changed)."
    ),
    "Omega": "Central simulation controller, accessed as O. Manages scene, bodies, engines, and simulation lifecycle.",
    "State": "Dynamic state of a body: position, velocity, mass, inertia.",
}

# Fields added by hand beside a description; a refresh carries them over.
_KEPT_KEYS = ("examples", "see_also", "units", "notes", "search_keywords")


def _merge_list(owner, runtime_items, existing_items):
    """The runtime list of attributes, methods or functions of ``owner``,
    with the hand-written descriptions and the hand-added fields."""
    existing_by_name = {item.get("name"): item for item in existing_items or []}
    merged = []
    for rt in runtime_items:
        entry = dict(rt)
        if (owner, rt.get("name")) in _HAND_WRITTEN:
            entry["description"] = _HAND_WRITTEN[(owner, rt.get("name"))]
        for k, v in (existing_by_name.get(rt.get("name")) or {}).items():
            if k in _KEPT_KEYS and k not in entry:
                entry[k] = v
        merged.append(entry)
    return merged


def merge(cls_name, runtime_desc, runtime_attrs, runtime_methods, existing):
    """Return a refreshed JSON doc dict: what the runtime says, on top of
    the fields of the existing doc that the runtime does not provide."""
    out = dict(existing)
    out["name"] = cls_name
    out["description"] = _HAND_WRITTEN.get(cls_name, runtime_desc)
    out["attributes"] = _merge_list(cls_name, runtime_attrs, existing.get("attributes", []))
    # Only rewrite methods if we actually extracted some.
    if runtime_methods:
        out["methods"] = _merge_list(cls_name, runtime_methods, existing.get("methods", []))
    return out


# --- python modules (yade.utils, yade.pack, ...) -------------------------
#
# Most of what a script calls to build a scene lives outside yade.wrapper:
# plain Python helpers, boost.python functions and a few classes of their
# own (SpherePack, the pack predicates, the math types). The wrapper-class
# walk never sees them; they are documented per module under module/.

MODULES = (
    "utils",
    "pack",
    "geom",
    "gridpfacet",
    "plot",
    "export",
    "ymport",
    "timing",
    "polyhedra_utils",
    "potential_utils",
    "bodiesHandling",
    "linterpolation",
    "post2d",
    "bf",
    "log",
    "qt",  # importable in a desktop session only
)

# Math types are defined once (yade.minieigenHP) and re-exported everywhere;
# the complex-valued and high-precision test types are left out.
MATH_MODULE = "minieigenHP"
MATH_TYPES = (
    "Vector2",
    "Vector2i",
    "Vector3",
    "Vector3i",
    "Vector4",
    "Vector6",
    "Vector6i",
    "VectorX",
    "Matrix3",
    "Matrix6",
    "MatrixX",
    "Quaternion",
    "AlignedBox2",
    "AlignedBox3",
)

# Used instead of the module's own docstring (which, for the math module,
# is about import compatibility rather than the types).
_MODULE_DESCRIPTIONS = {
    "utils": (
        "YADE utility functions (yade.utils): body creation (sphere, box, facet, wall, polyhedron, tetra, "
        "levelSetBody), packing measurement (porosity, psd, fabricTensor, getStress, unbalancedForce, "
        "kineticEnergy), timestep estimation (PWaveTimeStep, RayleighWaveTimeStep), body manipulation, "
        "coordinate transforms, and simulation helpers."
    ),
    MATH_MODULE: (
        "Vector, matrix and quaternion types (Vector3, Matrix3, Quaternion, ...). "
        "They are available without import in a YADE session."
    ),
    "qt": (
        "The Qt interface: 3d views (View, views, center), the OpenGL renderer and the controller, "
        "generator and inspector windows. Importable in a desktop session only, not with yade -n."
    ),
}

# yade.qt is assembled from several files that all report "yade" as their
# home, next to a lot of GUI plumbing: name what a script actually calls.
_MODULE_MEMBERS = {
    "qt": {"View", "views", "center", "centerValues", "Renderer", "Controller", "Generator", "Inspector", "GLViewer"},
}

_MODULE_CATEGORY_DESCRIPTION = (
    "Python modules of the yade package — functions and helper classes: "
    "utils, pack (SpherePack, predicates), geom, gridpfacet, plot, export, ymport, ...; "
    "math types (Vector3, Matrix3, Quaternion) under minieigenHP"
)

_LIVE_REPR = re.compile(r"<[A-Za-z_]+ instance at 0x[0-9a-f]+>")
_SIG_RETURN = re.compile(r"\s*->.*$")
_INIT_OVERLOAD = re.compile(r"^__init__\((.*)\)\s*->\s*\w+\s*:?\s*$", re.M)


def _defined_in(obj, modname, name=None):
    """Whether ``obj`` belongs to yade.<modname> (or its compiled half,
    yade._<modname>...) rather than being imported into it."""
    if modname in _MODULE_MEMBERS:
        return name in _MODULE_MEMBERS[modname]
    home = getattr(obj, "__module__", None) or ""
    if home == "yade." + modname or home.startswith("yade." + modname + "."):
        return True
    if home.startswith("yade._" + modname):
        return True
    return modname == "pack" and home.startswith("yade._pack")


def extract_module_functions(modname):
    """Return the ``functions`` list of yade.<modname> from runtime."""
    mod = importlib.import_module("yade." + modname)
    entries = []
    for name in sorted(n for n in dir(mod) if not n.startswith("_")):
        obj = getattr(mod, name)
        if not callable(obj) or inspect.isclass(obj):
            continue
        if type(obj).__name__ == "warnWrap":
            continue  # deprecated alias shims from yade.system
        # yade.utils re-exports its compiled half and a few helpers on
        # purpose; every other module documents only what it defines.
        if modname != "utils" and not _defined_in(obj, modname, name):
            continue
        doc = inspect.getdoc(obj) or ""
        if "|ydeprecated|" in doc:
            continue
        try:
            sig = modname + "." + name + str(inspect.signature(obj))
        except (ValueError, TypeError):
            # boost.python: first docstring line carries the signature
            first = doc.split("\n", 1)[0].strip()
            if first.startswith(name):
                sig = modname + "." + _SIG_RETURN.sub("", first).strip()
                rest = doc.split("\n", 1)
                doc = rest[1].strip() if len(rest) > 1 else ""
            else:
                sig = modname + "." + name + "(...)"
        # Default values repr'd off live objects leak memory addresses.
        sig = _MEMORY_ADDRESS.sub("at 0x...", _LIVE_REPR.sub("...", sig))
        entries.append(
            {
                "name": name,
                "signature": sig,
                "description": _clean_text(doc),
            }
        )
    return entries


def module_classes(modname):
    """Classes yade.<modname> defines itself (not the wrapper classes and
    math types every module imports)."""
    if modname == MATH_MODULE:
        mod = importlib.import_module("yade." + MATH_MODULE)
        return [(name, getattr(mod, name)) for name in MATH_TYPES if hasattr(mod, name)]
    mod = importlib.import_module("yade." + modname)
    found = []
    for name in sorted(n for n in dir(mod) if not n.startswith("_")):
        obj = getattr(mod, name)
        if inspect.isclass(obj) and _defined_in(obj, modname, name) and not hasattr(w, name):
            found.append((name, obj))
    return found


def _constructors(name, cls):
    """How the class is constructed, as readable signatures."""
    init_doc = getattr(cls.__init__, "__doc__", None) or ""
    found = []
    for overload in _INIT_OVERLOAD.findall(init_doc):
        args = re.sub(r"^\s*\(object\)\w+\s*,?\s*", "", overload)  # boost.python's self
        args = re.sub(r"^\[\s*,\s*", "[", args)
        sig = f"{name}({_MEMORY_ADDRESS.sub('at 0x...', args.strip())})"
        if sig not in found:
            found.append(sig)
    if not found and inspect.isfunction(cls.__init__):
        params = list(inspect.signature(cls.__init__).parameters.values())[1:]
        found.append(f"{name}({', '.join(str(p) for p in params)})")
    return found


def _write_json(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def _read_json(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return default


def refresh_module(modname, doc_root=None):
    """Write module/<modname>.json and one JSON per class the module defines.

    Search keywords added by hand survive through the same merge as the
    class refresh. Returns (function count, class names).
    """
    root = os.path.join(doc_root or DOC_ROOT, "module")
    path = os.path.join(root, modname + ".json")
    doc = _read_json(path, {})
    doc.update({"name": modname, "category": "module", "kind": "module", "module": "yade." + modname})

    functions = [] if modname == MATH_MODULE else extract_module_functions(modname)
    runtime_desc = _MODULE_DESCRIPTIONS.get(modname) or _clean_class_desc(
        importlib.import_module("yade." + modname).__doc__
    )
    doc["description"] = runtime_desc
    doc["functions"] = _merge_list(modname, functions, doc.get("functions", []))

    class_names = []
    for name, cls in module_classes(modname):
        desc, attrs, methods = extract_in_fork(cls)
        if attrs is None:
            continue
        class_path = os.path.join(root, name + ".json")
        existing = _read_json(class_path, {})
        existing.update({"category": "module", "module": "yade." + modname, "parent": cls.__mro__[1].__name__})
        class_doc = merge(name, desc, attrs, methods, existing)
        constructors = _constructors(name, cls)
        if constructors:
            class_doc["constructors"] = constructors
        _write_json(class_path, class_doc)
        class_names.append(name)

    doc["classes"] = class_names
    _write_json(path, doc)
    return len(functions), class_names


# --- index.json -----------------------------------------------------------

_TOP_LEVEL_ROOTS = {
    "Engine": "engine",
    "Functor": "functor",
    "Material": "material",
    "Shape": "shape",
    "IPhys": "iphys",
    "IGeom": "igeom",
    "State": "state",
    "Bound": "bound",
}
_BODY_LIKE = {"Body", "Cell", "Interaction", "EnergyTracker", "MatchMaker"}
_RUNTIME_ROOTS = {"Serializable", "Omega"}
def classify(cls):
    """Return (tree category, ancestor chain) of a wrapper class from its MRO.

    The chain lists the classes between the category root and the class,
    e.g. NewtonIntegrator -> ("engine", ["GlobalEngine"]).
    """
    chain = []
    for base in cls.__mro__[1:]:
        name = base.__name__
        if name in _TOP_LEVEL_ROOTS:
            return _TOP_LEVEL_ROOTS[name], chain[::-1]
        if name in _BODY_LIKE:
            return "body", [name] + chain[::-1]
        if name in _RUNTIME_ROOTS:
            return "runtime", [name] + chain[::-1]
        chain.append(name)
    return "misc", []


def _sort_tree(node):
    node["direct_classes"] = sorted(set(node["direct_classes"]))
    node["children"] = {key: node["children"][key] for key in sorted(node["children"])}
    for child in node["children"].values():
        _sort_tree(child)


def update_index(doc_root, new_classes):
    """Place ``new_classes`` ({name: (category, chain)}) in the browse tree
    and rebuild the ``module`` category from the module docs on disk."""
    path = os.path.join(doc_root, "index.json")
    index = _read_json(path, {"categories": {}})
    categories = index.setdefault("categories", {})

    for name, (category, chain) in new_classes.items():
        info = categories.setdefault(category, {"description": "", "classes": [], "tree": None})
        node = info.get("tree") or {"direct_classes": [], "children": {}}
        info["tree"] = node
        for link in chain:
            # A class that gains a subclass turns from a leaf into a node.
            if link in node["direct_classes"]:
                node["direct_classes"].remove(link)
            node = node["children"].setdefault(link, {"direct_classes": [], "children": {}})
        if name not in node["children"]:
            node["direct_classes"].append(name)
        info["classes"] = sorted(set(info.get("classes", [])) | {name})
        _sort_tree(info["tree"])

    # utils used to sit under misc; it is a module like the others now.
    misc = categories.get("misc")
    if misc:
        misc["classes"] = [c for c in misc.get("classes", []) if c != "utils"]
        tree = misc.get("tree") or {}
        tree["direct_classes"] = [c for c in tree.get("direct_classes", []) if c != "utils"]

    module_root = os.path.join(doc_root, "module")
    children, names = {}, []
    for fname in sorted(os.listdir(module_root)) if os.path.isdir(module_root) else []:
        doc = _read_json(os.path.join(module_root, fname), {})
        if doc.get("kind") != "module":
            continue
        children[doc["name"]] = {"direct_classes": sorted(doc.get("classes", [])), "children": {}}
        names += [doc["name"], *doc.get("classes", [])]
    if children:
        categories["module"] = {
            "description": _MODULE_CATEGORY_DESCRIPTION,
            "classes": sorted(names),
            "tree": {"direct_classes": [], "children": {key: children[key] for key in sorted(children)}},
        }

    _write_json(path, index)


# --- fork-isolated extraction -------------------------------------------
#
# Some YADE classes crash with segfaults on default construction (boundary
# controllers, clump bodies, etc.). Running every extraction in a forked
# child keeps a bad class from taking down the whole refresh pass — the
# parent just reaps the dead child and moves on. Fork is fine inside YADE
# because the child only reads the already-initialised process state and
# exits.

import pickle  # noqa: E402


def _extract_in_fork_once(cls, allow_instantiation, timeout_sec):
    """One forked attempt. Returns (desc, attrs, methods) or (_, None, _)
    if the child died.
    """
    r_fd, w_fd = os.pipe()
    pid = os.fork()
    if pid == 0:
        # --- child ---
        os.close(r_fd)
        try:
            result = extract_class(cls, allow_instantiation=allow_instantiation)
            payload = pickle.dumps(result)
        except Exception as e:  # noqa: BLE001
            payload = pickle.dumps(("", None, f"extract raised: {e!r}"))
        try:
            os.write(w_fd, payload)
        except OSError:
            pass
        finally:
            os.close(w_fd)
            os._exit(0)

    # --- parent ---
    # Timeout via a threading.Timer — signal.alarm() doesn't work from the
    # bridge's worker thread (signals are main-thread only).
    import signal
    import threading

    os.close(w_fd)

    def _kill():
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    killer = threading.Timer(timeout_sec, _kill)
    killer.daemon = True
    killer.start()
    try:
        chunks = []
        while True:
            try:
                chunk = os.read(r_fd, 65536)
            except OSError:
                chunk = b""
            if not chunk:
                break
            chunks.append(chunk)
        os.waitpid(pid, 0)
    finally:
        killer.cancel()
        os.close(r_fd)

    if not chunks:
        return "", None, []
    try:
        result = pickle.loads(b"".join(chunks))
    except Exception:
        return "", None, []
    if len(result) == 3:
        return result
    if len(result) == 2:
        return result[0], result[1], []
    return "", None, []


def extract_in_fork(cls, timeout_sec=10):
    """Extract with segfault-resilient retry.

    First attempt runs with ``allow_instantiation=True`` so we can pick
    up live type/default values from ``cls().dict()``. If the child
    dies (usually a segfault during ``cls()``), we retry with
    ``allow_instantiation=False`` — pure property-descriptor walk, no
    instance. Returns (desc, attrs, methods); attrs is None only when
    both attempts fail.
    """
    desc, attrs, methods = _extract_in_fork_once(cls, True, timeout_sec)
    if attrs is not None:
        return desc, attrs, methods
    return _extract_in_fork_once(cls, False, timeout_sec)


# --- driver -------------------------------------------------------------


def main(modules=None, classes=True):
    """Refresh the docs tree. ``modules`` limits the module pass (default:
    every module that imports); ``classes=False`` skips the wrapper classes,
    e.g. to add yade.qt from a desktop session."""
    new_classes = {}
    if not classes:
        _refresh_modules(modules)
        update_index(DOC_ROOT, new_classes)
        return
    # Module docs are refreshed by their own pass below.
    module_dir = os.path.join(DOC_ROOT, "module") + os.sep
    index = {k: v for k, v in build_path_index(DOC_ROOT).items() if not v.startswith(module_dir)}
    sys.stdout.write(f"loaded {len(index)} existing JSONs from {DOC_ROOT}\n")
    sys.stdout.flush()

    seen_in_runtime = set()
    refreshed = 0
    skipped_no_json = 0
    skipped_crashed = 0
    errored = 0
    progress_every = 25
    processed = 0

    for name in sorted(dir(w)):
        if name.startswith("_"):
            continue
        cls = getattr(w, name)
        if not isinstance(cls, type):
            continue
        path = index.get(name)
        if not path:
            # A class this build has and the docs do not: start its JSON.
            category, chain = classify(cls)
            path = os.path.join(DOC_ROOT, category, name + ".json")
            _write_json(
                path,
                {"name": name, "category": category, "parent": cls.__mro__[1].__name__},
            )
            new_classes[name] = (category, chain)
            skipped_no_json += 1
        seen_in_runtime.add(name)

        rt_desc, rt_attrs, rt_methods = extract_in_fork(cls)
        processed += 1
        if processed % progress_every == 0:
            sys.stdout.write(
                f"  [{processed}] refreshed={refreshed} "
                f"crashed={skipped_crashed}\n"
            )
            sys.stdout.flush()

        if rt_attrs is None:
            skipped_crashed += 1
            continue
        try:
            with open(path) as fh:
                existing = json.load(fh)
            # The category is the tree the doc sits in: what a browse path
            # starts with. (Docs used to carry a coarser label of their own,
            # "engines" for every functor, "bodies" for ForceContainer.)
            existing["category"] = os.path.basename(os.path.dirname(path))
            new_doc = merge(name, rt_desc, rt_attrs, rt_methods, existing)
            tmp = path + ".tmp"
            with open(tmp, "w") as fh:
                json.dump(new_doc, fh, indent=2)
            os.replace(tmp, path)
            refreshed += 1
            # Heuristic: if no attr has a runtime-repr default (all defaults
            # came from docstring markers), the extractor likely took the
            # no-instantiation path. Only useful as a reporting statistic.
            if rt_attrs and not any("object at 0x" in str(a.get("default", "")) for a in rt_attrs):
                pass  # most classes fall here; can't cheaply distinguish
        except Exception:
            errored += 1
            sys.stdout.write(f"  ERROR merge {name}:\n{traceback.format_exc()}")

    # Docs of classes this build does not have (a feature compiled out) stay
    # as the build that has them wrote them.
    orphans = sorted(set(index) - seen_in_runtime)

    # Functions and classes of the Python modules live outside the walk above.
    _refresh_modules(modules)
    update_index(DOC_ROOT, new_classes)

    sys.stdout.write(
        f"\nrefreshed:                 {refreshed}\n"
        f"not in this build, kept:   {len(orphans)} {' '.join(orphans[:20])}\n"
        f"new classes added:         {skipped_no_json}\n"
        f"skipped (both forks died): {skipped_crashed}\n"
        f"errored:                   {errored}\n"
    )


def _refresh_modules(modules=None):
    for modname in modules or (*MODULES, MATH_MODULE):
        try:
            functions, class_names = refresh_module(modname)
            sys.stdout.write(f"module {modname}: {functions} functions, {len(class_names)} classes\n")
        except ImportError as exc:
            sys.stdout.write(f"module {modname}: skipped, not importable here ({exc})\n")
        except Exception:
            sys.stdout.write(f"  ERROR module {modname}:\n{traceback.format_exc()}")


if __name__ == "__main__":
    main()
