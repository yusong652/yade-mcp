"""Measure the search of yade_query_doc: ``uv run python scripts/search_eval/run.py [-v] [--out FILE]``.

Runs every query of queries.py through DocSearch.search, with the tool's
default of 10 results, and reports where the first wanted path came. No MCP
server and no YADE are needed.

Per kind of query the report gives hit@1, hit@3 and hit@10 (the share of
queries whose wanted path is in the first 1, 3, 10 results) and MRR (the mean
of 1/rank, 0 for a miss). It is a measure, not a test: a query that misses is a
finding. Run it before and after a change to the search or to the corpus, and
compare.
"""

import argparse
import collections
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import queries  # noqa: E402

from yade_mcp.knowledge.loader import APILoader  # noqa: E402
from yade_mcp.knowledge.search import DocSearch, engine  # noqa: E402

TOP = 10  # DEFAULT_SEARCH_LIMIT of the tool


def all_paths():
    """Every path the search can return, as (source, browse path)."""
    paths = []
    for source, load in engine._SOURCES.items():
        for doc in load():
            category_dir = str(doc.metadata.get("path", "")).split("/", 1)[0]
            browse_path = doc.metadata.get("browse_path") or APILoader.build_browse_path(category_dir, doc.name)
            paths.append((source, browse_path))
    return paths


def matches(path, want):
    """Whether a browse path is the wanted one: its end at a "." or "/", or a "re:" pattern found in it."""
    if want.startswith("re:"):
        return re.search(want[3:], path) is not None
    return path == want or path.endswith("." + want) or path.endswith("/" + want)


def unknown_wants(paths=None):
    """The (query, want) pairs whose want names no path of the corpus."""
    known = [path for _, path in (paths if paths is not None else all_paths())]
    return [
        (entry["query"], want)
        for entry in queries.QUERIES
        for want in entry["want"]
        if want != queries.NONE and not any(matches(path, want) for path in known)
    ]


def rank_of(entry):
    """The 1-based rank of the first wanted path among the first TOP hits, or None; and the hits."""
    hits = [hit["browse_path"] for hit in DocSearch.search(entry["query"], top_k=TOP, source=entry["source"])]
    if entry["want"] == [queries.NONE]:
        return (None if hits else 1), hits
    for i, path in enumerate(hits):
        if any(matches(path, want) for want in entry["want"]):
            return i + 1, hits
    return None, hits


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[1])
    parser.add_argument("-v", action="store_true", help="show the first hits of every query, not only of the weak ones")
    parser.add_argument("--out", help="also write the report to this file")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    unknown = unknown_wants()
    if unknown:
        print("want that names no path of the corpus:")
        for query, want in unknown:
            print(f"  {query!r}: {want}")
        return 1

    stats = collections.defaultdict(collections.Counter)
    lines = []
    for entry in queries.QUERIES:
        rank, hits = rank_of(entry)
        for key in (entry["kind"], entry["kind"].split("/")[0], "all"):
            stats[key]["n"] += 1
            stats[key]["hit1"] += rank == 1
            stats[key]["hit3"] += rank is not None and rank <= 3
            stats[key]["hit10"] += rank is not None
            stats[key]["rr"] += 1 / rank if rank else 0
        source = f" [{entry['source']}]" if entry["source"] else ""
        lines.append(f"{rank or 'MISS':>4}  {entry['kind']:<20} {entry['query']!r}{source}")
        if args.v or rank is None or rank > 3:
            lines.extend(f"        {i + 1}. {path}" for i, path in enumerate(hits[:5]))
            if entry["note"]:
                lines.append(f"        note: {entry['note']}")

    try:
        head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    except OSError:
        head = ""
    report = [f"yade-mcp {head or '?'}: {len(queries.QUERIES)} queries, first {TOP} results", ""]
    report.append(f"{'kind':<22}{'n':>4}{'hit@1':>8}{'hit@3':>8}{'hit@10':>8}{'MRR':>8}")
    for key in sorted(stats, key=lambda k: (k != "all", "/" in k, k)):
        s = stats[key]
        n = s["n"]
        report.append(
            f"{key:<22}{n:>4}{s['hit1'] / n:>8.0%}{s['hit3'] / n:>8.0%}{s['hit10'] / n:>8.0%}{s['rr'] / n:>8.2f}"
        )
    report += ["", "rank  kind                 query   (the first hits are shown when the rank is worse than 3)", ""]
    report += lines
    text = "\n".join(report)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
