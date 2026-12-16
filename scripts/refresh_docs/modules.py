"""The Python modules of the yade package: their functions and the classes they define.

Runs inside YADE.
"""

import ast
import importlib
import inspect
import os
import re

import yade.wrapper as w  # type: ignore

from .classes import _MEMORY_ADDRESS, extract_in_fork
from .rst import _clean_class_desc, _clean_text
from .store import DOC_ROOT, _merge_list, _read_json, _write_json, merge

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

_LIVE_REPR = re.compile(r"<[A-Za-z_]+ instance at 0x[0-9a-f]+>")
# boost.python ends a signature line with " :"; what it returns ("-> tuple") stays.
_SIG_COLON = re.compile(r"\s*:\s*$")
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
                sig = modname + "." + _SIG_COLON.sub("", first).strip()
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


def extract_module_variables(modname):
    """Return the ``variables`` list of yade.<modname>: the names its source
    documents with a string right after the assignment, as yade.plot does
    for plots, data, labels, ... Python drops such a string, so it is read
    from the module's source file. The default is the expression the source
    assigns (plot.live's depends on the display); the type is the live
    value's. A name the running module does not have is left out."""
    mod = importlib.import_module("yade." + modname)
    path = getattr(mod, "__file__", None) or ""
    if not path.endswith(".py"):
        return []
    with open(path, encoding="utf-8") as fh:
        source = fh.read()
    body = ast.parse(source).body
    entries = []
    for node, after in zip(body, body[1:]):
        if not (
            isinstance(after, ast.Expr) and isinstance(after.value, ast.Constant) and isinstance(after.value.value, str)
        ):
            continue
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            target = node.target
        else:
            continue
        if not isinstance(target, ast.Name) or target.id.startswith("_") or not hasattr(mod, target.id):
            continue
        entries.append(
            {
                "name": target.id,
                "type": type(getattr(mod, target.id)).__name__,
                "default": ast.get_source_segment(source, node.value),
                "description": _clean_text(after.value.value),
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


def refresh_module(modname, doc_root=None):
    """Write module/<modname>.json, with the module's functions and the
    variables its source documents, and one JSON per class the module defines.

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
    variables = [] if modname == MATH_MODULE else extract_module_variables(modname)
    if variables:
        doc["variables"] = _merge_list(modname, variables, doc.get("variables", []))
    else:
        doc.pop("variables", None)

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
