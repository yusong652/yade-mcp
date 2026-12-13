"""Refresh the python_api docs against the running YADE. See the package docstring.

Runs inside YADE.
"""

import json
import os
import sys
import traceback

import yade.wrapper as w  # type: ignore

from .classes import extract_in_fork
from .modules import MATH_MODULE, MODULES, refresh_module
from .store import DOC_ROOT, _write_json, build_path_index, classify, merge, update_index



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
