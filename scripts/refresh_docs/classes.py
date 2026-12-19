"""The wrapper classes as this build has them: attributes, types, defaults, methods.

Runs inside YADE. A class is instantiated in a forked child, so one that
crashes on construction does not take the refresh down with it.
"""

import inspect
import os
import pickle
import re

from .rst import _clean_class_desc, _clean_text, _static_attr_docs

_FLAG = re.compile(r":yattrflags:`(\d+)`")
_TYPE = re.compile(r":yattrtype:`([^`]*)`")
_DEFAULT = re.compile(r":ydefault:`([^`]*)`")


_TYPE_MAP = {
    "Real": "float",
    "double": "float",
    "float": "float",
    "int": "int",
    "unsigned int": "int",
    "unsigned": "int",
    "unsigned long": "int",
    "uint": "int",
    "size_t": "int",
    "long": "int",
    "long long": "int",
    "short": "int",
    "short int": "int",
    # YADE typedefs of int.
    "Body::id_t": "int",
    "mask_t": "int",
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

# Types of attributes that carry no :yattrtype: and whose value on a fresh
# instance is None or cannot be read (the class cannot be built, or needs a GUI
# view). Each was checked in the YADE source (0b05704) and, except FoamCoupling
# and Subdomain, read from a live object in a state where the value is set.
_ATTR_TYPE_BY_CLASS = {
    ("Body", "mat"): "Material",
    ("Omega", "cell"): "Cell",
    ("Omega", "filename"): "str",
    ("BodyContainer", "useRedirection"): "bool",
    ("BodyContainer", "enableRedirection"): "bool",
    ("ForceContainer", "syncCount"): "int",
    ("InteractionContainer", "serializeSorted"): "bool",
    ("FoamCoupling", "foamDeltaT"): "float",
    ("FoamCoupling", "dataExchangeInterval"): "int",
    ("FoamCoupling", "isGaussianInterp"): "bool",
    ("GLViewer", "upVector"): "Vector3",
    ("GLViewer", "lookAt"): "Vector3",
    ("GLViewer", "viewDir"): "Vector3",
    ("GLViewer", "eyePosition"): "Vector3",
    ("GLViewer", "grid"): "tuple",
    ("GLViewer", "fps"): "bool",
    ("GLViewer", "axes"): "bool",
    ("GLViewer", "scale"): "bool",
    ("GLViewer", "sceneRadius"): "float",
    ("GLViewer", "ortho"): "bool",
    ("GLViewer", "screenSize"): "Vector2i",
    ("GLViewer", "timeDisp"): "str",
    ("GLViewer", "selection"): "int",
    ("PredicateBoolean", "A"): "Predicate",
    ("PredicateBoolean", "B"): "Predicate",
    ("inGtsSurface", "surf"): "gts.Surface",
    ("Subdomain", "intersections"): "list",
    ("Subdomain", "mirrorIntersections"): "list",
    ("Subdomain", "subdomains"): "list[int]",
}

# What C++ default-constructs when :ydefault: is empty, for the types where
# that is a defined value. The Eigen types are not among them: Vector3r() and
# Matrix3r() leave their memory uninitialised, so such an attribute has no
# default to document (TranslationEngine.translationAxis reads 3.1e+161 on
# one fresh instance and something else on the next).
_EMPTY_DEFAULT_BY_TYPE = {
    "str": '""',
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
    # Python reads an OpenMPAccumulator<T> as its sum, a plain T.
    if cpp.startswith("OpenMPAccumulator<") and cpp.endswith(">"):
        return _py_type(cpp[len("OpenMPAccumulator<") : -1].strip())
    return cpp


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
    # Not initialised by C++ (plain members declared without a value, checked
    # in the source): zero on most runs, any number on some, and not always
    # one that _looks_like_uninitialised catches (4.3e-96).
    ("CpmPhys", "sigmaN"),  # ConcretePM.hpp
    ("CpmPhys", "relResidualStrength"),
    ("MortarPhys", "sigmaN"),
    ("MortarPhys", "sigmaT"),
    ("TriaxialStressController", "boxVolume"),  # TriaxialStressController.hpp
    ("TriaxialStressController", "particlesVolume"),
    ("TriaxialStressController", "spheresVolume"),
    ("TriaxialStressController", "max_vel1"),
    ("TriaxialStressController", "max_vel2"),
    ("TriaxialStressController", "max_vel3"),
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
    signature in the docstring and are handled by _parse_method_doc).

    Python declares no types, so the arguments carry none and there is no
    ``returns``: the source would only let one guess them.
    """
    if not inspect.isfunction(fn):
        return None
    args = []
    for param in list(inspect.signature(fn).parameters.values())[1 if bound else 0 :]:
        entry = {"name": param.name}
        if param.default is not inspect.Parameter.empty:
            entry["default"] = _MEMORY_ADDRESS.sub("at 0x...", repr(param.default))
        args.append(entry)
    return {"name": name, "args": args, "description": _clean_text(inspect.getdoc(fn) or "")}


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


_MISSING = object()


def _fresh_value(name, inst, dict_defaults):
    """The value of attribute `name` on a fresh instance, as Python code reads it.

    cls().dict() holds the serialised value instead, which differs when the
    attribute has its own getter: State.blockedDOFs is an int bitmask there
    and a string such as 'xyZ' to Python. The dict is used only when the
    attribute cannot be read.
    """
    if inst is not None:
        try:
            return getattr(inst, name)
        except Exception:
            pass
    if dict_defaults is not None and name in dict_defaults:
        return dict_defaults[name]
    return _MISSING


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
    # Whether Python can assign it is what the property says, not its docstring:
    # an attribute marked |yupdate| (YADE updates it) may still take a value.
    is_readonly = descr.fset is None
    in_dict = dict_defaults is not None and name in dict_defaults
    is_nosave = bool(flags & 1) or (dict_defaults is not None and not in_dict)

    py_type = _py_type(type_m.group(1)) if type_m else None

    # YADE_CLASS_BASE_ATTRS_DEF emits `:ydefault:`` (empty) when the field
    # is just default-constructed by the C++ compiler. For scalar / string
    # types we can fall through to live instance inspection — they zero-init.
    # For Eigen types (Vector3r / Matrix3r / Quaternionr) the default
    # constructor leaves memory uninitialised, so reading from a fresh
    # instance returns random-looking garbage: they get no default.
    explicit_default = default_m.group(1).strip() if default_m else ""
    _eigen_types = {"Vector3", "Vector2", "Vector6", "Vector3i", "Vector2i",
                    "Matrix3", "Matrix6", "Quaternion"}
    trust_instance = py_type not in _eigen_types

    fresh = _MISSING
    if (trust_instance and not explicit_default) or not py_type:
        fresh = _fresh_value(name, inst, dict_defaults)

    if explicit_default:
        default = _clean_default(explicit_default)
    elif trust_instance and fresh is not _MISSING:
        default = _repr_default(fresh)
    else:
        default = ""

    # A None value names no type (NoneType); the hints below may.
    if not py_type and fresh is not _MISSING and fresh is not None:
        py_type = type(fresh).__name__
    # Final fallback: attr-name hint dict for meta/computed props that
    # don't carry :yattrtype: markers.
    if not py_type:
        py_type = _ATTR_TYPE_HINTS.get(name)

    if (klass.__name__, name) in _SCRAPE_DEPENDENT_ATTRS:
        default = ""
    else:
        default = _normalise_default(default, py_type)
    # Set after the default: when there was no value, the type must not
    # bring in one.
    if not py_type:
        py_type = _ATTR_TYPE_BY_CLASS.get((klass.__name__, name))

    # A type or a default that could not be found is left out, not guessed.
    attr = {"name": name}
    if py_type:
        attr["type"] = py_type
    if default:
        attr["default"] = default
    attr["description"] = _clean_text(raw)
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

    static_docs = {}
    attrs = []
    for name in prop_order:
        klass, descr = prop_descriptors[name]
        attr = _extract_attr_from_descriptor(name, klass, descr, cls, dict_defaults, inst)
        # A static attribute has no docstring: the docstring of its class describes it.
        if not attr["description"]:
            if klass not in static_docs:
                static_docs[klass] = _static_attr_docs(klass.__dict__.get("__doc__"))
            attr["description"] = _clean_text(static_docs[klass].get(name, ""))
        attrs.append(attr)

    methods = []
    for name in method_order:
        klass, fn = method_descriptors[name]
        static = isinstance(fn, staticmethod)
        fn = getattr(fn, "__func__", fn)
        parsed = _parse_method_doc(fn.__doc__) or _parse_python_method(name, fn, bound=not static)
        if parsed is None:
            # callable with no parseable doc — emit a stub so we at
            # least record existence
            parsed = {"name": name, "args": [], "description": ""}
        parsed["name"] = name
        if static:
            parsed["static"] = True
        if klass is not cls:
            parsed["inherited_from"] = klass.__name__
        methods.append(parsed)

    return class_desc, attrs, methods


# --- fork-isolated extraction -------------------------------------------
#
# Some YADE classes crash with segfaults on default construction (boundary
# controllers, clump bodies, etc.). Running every extraction in a forked
# child keeps a bad class from taking down the whole refresh pass — the
# parent just reaps the dead child and moves on. Fork is fine inside YADE
# because the child only reads the already-initialised process state and
# exits.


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
    up live type/default values from a fresh ``cls()``. If the child
    dies (usually a segfault during ``cls()``), we retry with
    ``allow_instantiation=False`` — pure property-descriptor walk, no
    instance. Returns (desc, attrs, methods); attrs is None only when
    both attempts fail.
    """
    desc, attrs, methods = _extract_in_fork_once(cls, True, timeout_sec)
    if attrs is not None:
        return desc, attrs, methods
    return _extract_in_fork_once(cls, False, timeout_sec)
