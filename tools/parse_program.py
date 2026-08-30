#!/usr/bin/env python3
"""Parse CardDemo programs into ProgramAST JSON.

python tools/parse_program.py CBACT01C
python tools/parse_program.py --all
python tools/parse_program.py CBACT01C --dump-types
python tools/parse_program.py CBACT01C --errors
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from cobol_modernizer.parser.extract import parse_program  # noqa: E402
from cobol_modernizer.parser.grammar import error_nodes, get_parser, walk  # noqa: E402
from cobol_modernizer.parser.reader import read_fixed_format  # noqa: E402

CFG = yaml.safe_load((ROOT / "corpus" / "programs.yaml").read_text())
CARDDEMO = ROOT / CFG["carddemo_root"]
PARSED = ROOT / "build" / "parsed"


def source_for(name: str) -> Path:
    entry = next((p for p in CFG["programs"] if p["name"] == name), None)
    if entry is None:
        sys.exit(f"{name} not in corpus/programs.yaml")
    return CARDDEMO / entry["source"]


def dump_types(path: Path) -> None:
    """What node types does the grammar actually produce? Look before extracting."""
    result = read_fixed_format(path.read_text(errors="replace"))
    tree = get_parser().parse(result.text.encode())
    counts = Counter(n.type for n in walk(tree.root_node))
    for node_type, count in sorted(counts.items(), key=lambda kv: -kv[1]):
        print(f"{count:6d}  {node_type}")


def show_errors(path: Path) -> None:
    src = read_fixed_format(path.read_text(errors="replace"))
    tree = get_parser().parse(src.text.encode())
    errors = error_nodes(tree.root_node)
    if not errors:
        print("clean")
        return
    for node in errors:
        line = src.original_lineno(node.start_point[0])
        snippet = node.text.decode("utf-8", "replace")[:100].replace("\n", " | ")
        print(f"line {line}: {node.type}: {snippet}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("program", nargs="?")
    ap.add_argument("--all", action="store_true")
    ap.add_argument(
        "--dump-types",
        action="store_true",
        help="node type histogram -- use this before writing an extractor",
    )
    ap.add_argument("--errors", action="store_true", help="show parse errors with line numbers")
    args = ap.parse_args()

    if args.dump_types or args.errors:
        if not args.program:
            ap.error("--dump-types and --errors need a program name")
        path = source_for(args.program)
        (dump_types if args.dump_types else show_errors)(path)
        return

    names = [p["name"] for p in CFG["programs"]] if args.all else [args.program]
    if not names or names == [None]:
        ap.error("pass a program name or --all")

    PARSED.mkdir(parents=True, exist_ok=True)
    clean = 0
    for name in names:
        ast = parse_program(source_for(name))
        (PARSED / f"{name}.json").write_text(ast.model_dump_json(indent=2))
        clean += ast.parse_clean
        flag = "clean" if ast.parse_clean else f"{ast.error_count} ERRORS"
        print(
            f"  {name:10s} {flag:12s} paragraphs={len(ast.paragraphs):3d} "
            f"copybooks={len(ast.copybooks)}"
        )

    print(f"\n{clean}/{len(names)} parsed clean -> build/parsed/")
    sys.exit(0 if clean == len(names) else 1)


if __name__ == "__main__":
    main()
