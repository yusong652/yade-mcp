"""Build the manual docs from YADE's Sphinx sources. See the package docstring.

Needs no YADE: it reads the rst files of one commit out of a trunk clone
with ``git show`` and writes one JSON per file, the sections nested as the
headings are, plus index.json (the commit, the file order, and where each
``.. _label:`` leads).

The text is YADE's own, not reworded. The cleanup is what a reader of plain
text needs:

- cross-reference roles read as their text: ``:yref:`Sphere``` is "Sphere",
  ``:math:`x``` is "$x$", ``:ref:`label``` is the manual path the label
  leads to (or the label, when it leads outside what is served);
- a figure leaves its caption, an image nothing;
- link targets and comments, which a rendered page does not show, are dropped.

Lists, tables, code blocks, admonitions and formulas stay as written.
"""

import argparse
import json
import os
import re
import subprocess

from .rst import _YREF

# In the order of doc/sphinx/index-toctree.rst.
FILES = (
    "introduction",
    "formulation",
    "user",
    "FoamCoupling",
    "FEMxDEM",
    "acousticemissions",
    "HydroForceEngine",
    "potentialparticles",
    "BayesianCalibration",
    "GPUacceleration",
    "mpy",
    "HighPrecisionReal",
)

# Sections of user.rst that say where to ask, not how YADE works.
SKIPPED_TITLES = {"Private and/or paid support", "Wiki", "Discord chat", "Twitter account"}

DEFAULT_OUT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "src",
    "yade_mcp",
    "knowledge",
    "resources",
    "manual_docs",
)

_ADORNMENT = re.compile(r"^([=\-~^\"'#*+`:._])\1{2,}\s*$")
_TARGET = re.compile(r"^\s*\.\. _([^:`]+):\s*$")  # ".. _label:"
_DIRECTIVE = re.compile(r"^(\s*)\.\. ([\w-]+)::\s*(.*)$")
_OPTION = re.compile(r"^\s*:[\w-]+:(\s.*)?$")  # ":width: 9cm" under a directive
# ".. text": a comment, unless it is a target, a footnote, a citation or a substitution.
_COMMENT = re.compile(r"^(\s*)\.\.(\s+(?![_\[|]).*)?$")

_REF = re.compile(r":ref:`([^`]*?)\s*(?:<([^<>`]*)>)?`")
_MATH = re.compile(r":math:`([^`]*)`")
_EQ = re.compile(r":eq:`([^`]*)`")
_CODE = re.compile(r":code:`([^`]*)`")
# :ysrc:, :ysrccommit:, :download:, ... The text may hold angle brackets of its own (static_cast<Real>).
_ROLE = re.compile(r":[a-z]+:`([^`]*?)\s*(?:<([^<>`]*)>)?`")


def key(title):
    """What a title is matched by in a path: its letters and digits, case ignored."""
    return re.sub(r"[^a-z0-9]+", " ", title.casefold()).strip()


def clean_inline(text, where=None):
    """One line with its roles read as text. ``where`` maps a label to a manual path."""

    def ref(match):
        text, target = match.group(1).strip(), match.group(2)
        label = (target if target is not None else text).strip()
        path = (where or {}).get(label.lower())
        # A path holds spaces and brackets of its own: backquotes show where it ends.
        if target is None:
            return f"`{path}`" if path else text
        return f"{text} (`{path}`)" if path else text

    def role(match):
        text, target = match.group(1).strip(), match.group(2)
        return f"{text} ({target.strip()})" if target else text

    text = _YREF.sub(lambda m: m.group(1).strip().replace("::", ".") + m.group(2), text)
    text = _REF.sub(ref, text)
    text = _MATH.sub(lambda m: f"${m.group(1)}$", text)
    text = _EQ.sub(lambda m: f"({m.group(1)})", text)
    text = _CODE.sub(lambda m: f"``{m.group(1)}``", text)
    return _ROLE.sub(role, text)


def _indent(line):
    return len(line) - len(line.lstrip())


def _block_end(lines, start):
    """Index after the block that line ``start`` opens: the more indented lines below it."""
    base = _indent(lines[start])
    end = start + 1
    last = end
    while end < len(lines):
        if lines[end].strip():
            if _indent(lines[end]) <= base:
                break
            last = end + 1
        end += 1
    return last


def _without_suppressed(lines):
    """An ipython block without its ``@suppress`` statements: set-up a rendered page does not show."""
    shown = []
    suppressed = False
    for line in lines:
        text = line.strip()
        if text == "@suppress":
            suppressed = True
        elif suppressed and text:
            suppressed = False  # the statement the marker hides
        elif not suppressed:
            shown.append(line)
    return shown


def clean_body(lines, where=None):
    """A section's lines as served text."""
    out = []
    number = 0
    while number < len(lines):
        line = lines[number]
        if _TARGET.match(line):
            number += 1
            continue
        directive = _DIRECTIVE.match(line)
        if directive:
            pad, kind, inline = directive.groups()
            if kind in ("figure", "image", "youtube"):
                end = _block_end(lines, number)
                caption = [text.strip() for text in lines[number + 1 : end] if text.strip() and not _OPTION.match(text)]
                if kind == "figure" and caption:
                    out.append(pad + "Figure: " + clean_inline(" ".join(caption), where))
                number = end
                continue
            if kind == "rubric":
                out.append(pad + clean_inline(inline, where))
                number += 1
                continue
            if kind == "ipython":
                end = _block_end(lines, number)
                shown = _without_suppressed(lines[number + 1 : end])
                if any(text.strip() for text in shown):
                    out.append(line.rstrip())
                    out.extend(text.rstrip() for text in shown)
                number = end
                continue
        elif _COMMENT.match(line):
            number = _block_end(lines, number)
            continue
        out.append(clean_inline(line.rstrip(), where))
        number += 1

    text = "\n".join(out)
    return re.sub(r"\n{3,}", "\n\n", text).strip("\n")


def split_sections(text):
    """The headings of an rst file as a flat list of {level, title, labels, lines}.

    The first entry is what precedes the first heading (level -1). A heading's
    level is the order in which its adornment first appears in the file.
    """
    lines = text.expandtabs(4).split("\n")
    styles = []
    sections = [{"level": -1, "title": "", "labels": [], "lines": []}]
    number = 0
    while number < len(lines):
        line = lines[number]
        title = lines[number - 1] if number else ""
        if (
            _ADORNMENT.match(line)
            and title.strip()
            and not title[0].isspace()
            and not _ADORNMENT.match(title)
            # Sphinx takes an underline shorter than its title, down to four characters.
            and len(line.rstrip()) >= min(len(title.rstrip()), 4)
        ):
            body = sections[-1]["lines"]
            body.pop()  # the title
            overlined = bool(body) and _ADORNMENT.match(body[-1]) is not None and body[-1][0] == line[0]
            if overlined:
                body.pop()
            # A heading stands after a blank line (or its labels); anything else is a table border or a drawing.
            if not body or not body[-1].strip() or _TARGET.match(body[-1]):
                style = (line[0], overlined)
                if style not in styles:
                    styles.append(style)
                # Labels right above a heading are the heading's.
                labels = []
                while body and (not body[-1].strip() or _TARGET.match(body[-1])):
                    target = _TARGET.match(body.pop())
                    if target:
                        labels.insert(0, target.group(1).strip().lower())
                sections.append({"level": styles.index(style), "title": title.strip(), "labels": labels, "lines": []})
                number += 1
                continue
            if overlined:
                body.append(lines[number - 2])
            body.append(title)
        sections[-1]["lines"].append(line)
        number += 1
    return sections


def build_tree(name, text):
    """One rst file as a tree: {name, title, lines, labels, sections}; nodes keep their raw lines."""
    flat = split_sections(text)
    root = {"name": name, "title": "", "labels": [], "lines": list(flat[0]["lines"]), "sections": [], "skipped": False}
    stack = []  # (level, node)
    for section in flat[1:]:
        node = {"title": clean_inline(section["title"]), "labels": section["labels"], "lines": section["lines"]}
        node["sections"] = []
        if not root["title"] and section["level"] == 0:
            # The file's own title: its text is the file node's text.
            root["title"] = node["title"]
            root["labels"] += node["labels"]
            root["lines"] += node["lines"]
            continue
        while stack and stack[-1][0] >= section["level"]:
            stack.pop()
        parent = stack[-1][1] if stack else root
        node["skipped"] = parent["skipped"] or node["title"] in SKIPPED_TITLES
        if not node["skipped"]:
            parent["sections"].append(node)
        stack.append((section["level"], node))
    return root


def _walk(node, path):
    yield path, node
    for child in node["sections"]:
        yield from _walk(child, path + [child["title"]])


def label_map(trees):
    """label -> manual path, for the section a label stands above or inside."""
    where = {}
    for tree in trees:
        for path, node in _walk(tree, [tree["name"]]):
            inside = [m.group(1).strip().lower() for m in map(_TARGET.match, node["lines"]) if m]
            for label in node["labels"] + inside:
                where.setdefault(label, "/".join(path))
    return where


def check(trees):
    """Titles must work as path segments: no '/', and no two sections of a node read alike."""
    problems = []
    for tree in trees:
        if not tree["title"]:
            problems.append(f"{tree['name']}: no title")
        for path, node in _walk(tree, [tree["name"]]):
            seen = {}
            for child in node["sections"]:
                if "/" in child["title"]:
                    problems.append(f"{'/'.join(path)}: '/' in title {child['title']!r}")
                if not key(child["title"]):
                    problems.append(f"{'/'.join(path)}: title {child['title']!r} has no letters")
                if key(child["title"]) in seen:
                    problems.append(f"{'/'.join(path)}: {child['title']!r} reads like {seen[key(child['title'])]!r}")
                seen[key(child["title"])] = child["title"]
    if problems:
        raise SystemExit("manual titles cannot serve as paths:\n  " + "\n  ".join(problems))


def render(node, where):
    """A tree node as stored: {title, text, sections}, the text cleaned."""
    stored = {"title": node["title"], "text": clean_body(node["lines"], where)}
    stored["sections"] = [render(child, where) for child in node["sections"]]
    return stored


def build(sources, rev):
    """{file name: rst text} -> {file name to write: JSON document}."""
    trees = [build_tree(name, sources[name]) for name in FILES]
    check(trees)
    where = label_map(trees)
    documents = {f"{tree['name']}.json": render(tree, where) for tree in trees}
    documents["index.json"] = {"commit": rev, "files": list(FILES), "labels": dict(sorted(where.items()))}
    return documents


def _git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True).stdout.decode("utf-8")


def main():
    parser = argparse.ArgumentParser(description="Build the manual docs from a clone of yade-dev/trunk.")
    parser.add_argument("trunk", help="a clone of yade-dev/trunk")
    parser.add_argument("--rev", default="HEAD", help="commit to read doc/sphinx from (default: HEAD)")
    parser.add_argument("--out", default=DEFAULT_OUT, help="directory to write (default: the package's manual_docs)")
    args = parser.parse_args()

    rev = _git(args.trunk, "rev-parse", args.rev).strip()
    sources = {name: _git(args.trunk, "show", f"{rev}:doc/sphinx/{name}.rst") for name in FILES}
    os.makedirs(args.out, exist_ok=True)
    for name, document in build(sources, rev).items():
        with open(os.path.join(args.out, name), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(document, fh, indent=1, ensure_ascii=False)
            fh.write("\n")
    print(f"manual: {len(FILES)} files at {rev[:9]} -> {args.out}")
