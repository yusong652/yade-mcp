"""The docs tree on disk: reading and writing JSONs, merging a refresh into what is there, index.json.

Needs no YADE.
"""

import json
import os

# The container mounts the docs tree at /docs_output; anywhere else (a
# native or WSL YADE) point YADE_MCP_DOCS_ROOT at the checkout's
# src/yade_mcp/knowledge/resources/python_api_docs.
DOC_ROOT = os.environ.get("YADE_MCP_DOCS_ROOT", "/docs_output")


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
#
# Write one only where the docstring says nothing, or does not say how to
# reach the object (O.bodies, O.forces). State facts: no typical values, no
# recommended settings, no "most common". Choosing a value is the user's
# decision, and an agent copies whatever the docs suggest into a model. Keep
# every fact the docstring states.
_HAND_WRITTEN = {
    "Body": "A simulation body with shape, material, state, and bound.",
    "BodyContainer": "Container for all bodies, accessed as O.bodies.",
    "ForceContainer": (
        "Forces and torques acting on bodies, accessed as O.forces. Read them with f(id) and t(id); "
        "apply your own with addF and addT (for one step, then reset by ForceResetter) or with "
        "setPermF and setPermT (kept until changed)."
    ),
    "Omega": "Central simulation controller, accessed as O. Manages scene, bodies, engines, and simulation lifecycle.",
    "State": "Dynamic state of a body: position, velocity, mass, inertia.",
}

# Fields added by hand beside an attribute's or method's description; a
# refresh carries them over. (A class doc keeps all its existing fields, see
# merge.) No hand-made usage examples: they pick parameter values.
_KEPT_KEYS = ("units", "notes", "search_keywords")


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


# --- index.json -----------------------------------------------------------

_MODULE_CATEGORY_DESCRIPTION = (
    "Python modules of the yade package — functions and helper classes: "
    "utils, pack (SpherePack, predicates), geom, gridpfacet, plot, export, ymport, ...; "
    "math types (Vector3, Matrix3, Quaternion) under minieigenHP"
)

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
