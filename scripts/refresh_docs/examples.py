"""Build the examples docs from YADE's examples/ directory. See the package docstring.

Needs no YADE: it reads the files of one commit out of a trunk clone with
``git show`` and writes one JSON per top-level entry of examples/ (a directory
with everything below it, or a script), plus index.json (the commit and the
entries in listing order).

Nothing is written about a script that the script does not say itself:

- ``code`` is the file as it is;
- ``header`` is its own account of itself: the module docstring, or failing
  that the first paragraph of the comment it opens with. A script with
  neither has none;
- ``uses`` names the YADE classes and module functions the code mentions, so
  that a class name finds the scripts that use it.

A directory carries its README as ``text``, and as ``files`` the names of what
else is in it: the meshes, tables and case files its scripts read.
"""

import argparse
import ast
import json
import os
import re
import warnings

from .manual import _git

HERE = os.path.dirname(os.path.abspath(__file__))
RESOURCES = os.path.normpath(os.path.join(HERE, "..", "..", "src", "yade_mcp", "knowledge", "resources"))
DEFAULT_OUT = os.path.join(RESOURCES, "examples_docs")
DEFAULT_API = os.path.join(RESOURCES, "python_api_docs")

# .py files that are tables of numbers, read by the script beside them. They are
# listed among their directory's files, not served as scripts.
DATA_TABLES = {
    "FluidCouplingVANS1D/validations/DEMCoupling/Maurinetal2016_r2d6s2/DATAr2d6s2_Maurinetal2016.py",
}

_README = re.compile(r"read ?me(\.md|\.txt|\.rst)?", re.I)
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_CALLED = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)\s*\(")
_DEFINED = re.compile(r"^\s*def\s+([A-Za-z_][A-Za-z0-9_]*)", re.M)
_COMMENT = re.compile(r"#.*")

# Comment lines that open a script without saying what it does.
_SHEBANG_OR_CODING = re.compile(r"#!|#.*coding[:=]")
_HAS_A_LETTER = re.compile(r"[^\W\d_]")  # without one it is a ruler or a date
_CREDIT = re.compile(r"©|\(c\)|\bcopyright\b|\bauthors?\b|\S+@\S+\.\S+|\w_at_\w|\bcreated by\b|\blicen[cs]e", re.I)


def _says_nothing(line):
    """A line that opens a script without saying what it does: a ruler, a date, the coding, who wrote it."""
    said = line.strip().lstrip("#").strip()
    return not _HAS_A_LETTER.search(said) or bool(_SHEBANG_OR_CODING.match(line.strip()) or _CREDIT.search(said))


def header(text):
    """What a script says of itself: its docstring, else the first paragraph of its opening comment."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # invalid escapes in old scripts
            docstring = ast.get_docstring(ast.parse(text))
    except (SyntaxError, ValueError):
        docstring = None  # Python 2 scripts: fall back to the comment
    if docstring:
        lines = docstring.splitlines()
        while lines and _says_nothing(lines[0]):
            del lines[0]
        if lines:
            return "\n".join(lines).strip()

    paragraph = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            break  # code: the opening comment is over
        if _says_nothing(stripped):
            if paragraph:
                break
        else:
            paragraph.append(stripped.lstrip("#").strip())
    # One or two words above the first statement label that statement ("Import", "Setting latex").
    return "\n".join(paragraph) if len(" ".join(paragraph).split()) > 2 else ""


def api_names(api_root):
    """(class names, module function names) of the python_api docs."""
    classes, functions = set(), set()
    for folder, _, files in os.walk(api_root):
        for name in files:
            if not name.endswith(".json") or name == "index.json":
                continue
            with open(os.path.join(folder, name), encoding="utf-8") as fh:
                doc = json.load(fh)
            if doc.get("functions"):
                functions.update(f["name"] for f in doc["functions"] if f.get("name"))
            else:
                classes.add(doc.get("name") or name[: -len(".json")])
    return classes, functions


def uses(text, classes, functions):
    """The YADE classes the code names and the module functions it calls, sorted."""
    code = _COMMENT.sub("", text)
    called = set(_CALLED.findall(code)) - set(_DEFINED.findall(code))
    return sorted((set(_IDENTIFIER.findall(code)) & classes) | (called & functions))


def _is_script(path):
    return path.endswith(".py") and path not in DATA_TABLES


def _is_readme(path):
    return bool(_README.fullmatch(path.rsplit("/", 1)[-1]))


def wanted(paths):
    """The paths whose text the build reads: scripts and READMEs."""
    return [path for path in paths if _is_script(path) or _is_readme(path)]


def _directory(name, prefix, paths, texts, names):
    """The stored node of one directory. ``paths`` are those below it, relative to examples/."""
    inside = [path[len(prefix) :] for path in paths]
    here = [rest for rest in inside if "/" not in rest]
    below = sorted({rest.split("/", 1)[0] for rest in inside if "/" in rest})

    node = {"name": name}
    for rest in here:
        if _is_readme(prefix + rest):
            node["text"] = texts[prefix + rest].strip()

    entries = []
    files = [rest for rest in here if not _is_script(prefix + rest) and not _is_readme(prefix + rest)]
    for sub in below:
        under = [path for path in paths if path.startswith(prefix + sub + "/")]
        if any(_is_script(path) for path in under):
            entries.append(_directory(sub, prefix + sub + "/", under, texts, names))
        else:
            # No script anywhere below (an OpenFOAM case, a folder of meshes): its files belong here.
            files.extend(path[len(prefix) :] for path in under)
    entries.extend(_script(rest, texts[prefix + rest], names) for rest in here if _is_script(prefix + rest))

    if files:
        node["files"] = sorted(files, key=str.casefold)
    node["entries"] = sorted(entries, key=lambda entry: entry["name"].casefold())
    return node


def _script(name, text, names):
    node = {"name": name}
    said = header(text)
    if said:
        node["header"] = said
    node["uses"] = uses(text, *names)
    node["code"] = text
    return node


def check(node, where="examples"):
    """Names must work as path segments whatever the case: no two entries of a directory read alike."""
    seen = {}
    for entry in node.get("entries", []):
        if entry["name"].casefold() in seen:
            raise SystemExit(f"{where}: {entry['name']!r} reads like {seen[entry['name'].casefold()]!r}")
        seen[entry["name"].casefold()] = entry["name"]
        check(entry, f"{where}/{entry['name']}")


def build(paths, texts, rev, names):
    """Paths below examples/ and the text of the wanted ones -> {file name to write: JSON document}."""
    root = _directory("", "", sorted(paths), texts, names)
    check(root)
    if any(entry["name"].casefold() == "index" for entry in root["entries"]):
        raise SystemExit("examples: a top-level entry named 'index' would overwrite index.json")
    documents = {entry["name"] + ".json": entry for entry in root["entries"]}
    index = {"commit": rev, "entries": [entry["name"] for entry in root["entries"]]}
    if "files" in root:
        index["files"] = root["files"]
    documents["index.json"] = index
    return documents


def count_scripts(node):
    if "entries" not in node:
        return 1
    return sum(count_scripts(entry) for entry in node["entries"])


def main():
    parser = argparse.ArgumentParser(description="Build the examples docs from a clone of yade-dev/trunk.")
    parser.add_argument("trunk", help="a clone of yade-dev/trunk")
    parser.add_argument("--rev", default="HEAD", help="commit to read examples/ from (default: HEAD)")
    parser.add_argument("--out", default=DEFAULT_OUT, help="directory to write (default: the package's examples_docs)")
    parser.add_argument("--api", default=DEFAULT_API, help="the python_api docs, for the names a script uses")
    args = parser.parse_args()

    rev = _git(args.trunk, "rev-parse", args.rev).strip()
    listed = _git(args.trunk, "ls-tree", "-r", "--name-only", rev, "examples/").splitlines()
    paths = [path[len("examples/") :] for path in listed]
    texts = {path: _git(args.trunk, "show", f"{rev}:examples/{path}") for path in wanted(paths)}
    documents = build(paths, texts, rev, api_names(args.api))

    os.makedirs(args.out, exist_ok=True)
    for stale in set(os.listdir(args.out)) - set(documents):
        if stale.endswith(".json"):
            os.remove(os.path.join(args.out, stale))  # an entry YADE no longer has
    for name, document in documents.items():
        with open(os.path.join(args.out, name), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(document, fh, indent=1, ensure_ascii=False)
            fh.write("\n")
    scripts = sum(count_scripts(doc) for name, doc in documents.items() if name != "index.json")
    print(f"examples: {scripts} scripts at {rev[:9]} -> {args.out}")
