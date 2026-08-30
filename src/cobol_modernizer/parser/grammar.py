"""Load the compiled tree-sitter COBOL grammar."""

from __future__ import annotations

import ctypes
from functools import lru_cache
from pathlib import Path

from tree_sitter import Language, Node, Parser

ROOT = Path(__file__).resolve().parents[3]
GRAMMAR_SO = ROOT / "build" / "cobol.so"

# NOTE: the exported symbol is uppercase. `tree_sitter_cobol` does not exist
# and produces an unhelpful "undefined symbol" error.
EXPORT_SYMBOL = "tree_sitter_COBOL"


@lru_cache(maxsize=1)
def get_language() -> Language:
    if not GRAMMAR_SO.exists():
        raise RuntimeError(f"{GRAMMAR_SO} missing. Run scripts/build_grammar.sh")
    lib = ctypes.cdll.LoadLibrary(str(GRAMMAR_SO))
    fn = getattr(lib, EXPORT_SYMBOL)
    fn.restype = ctypes.c_void_p
    return Language(fn())


def get_parser() -> Parser:
    return Parser(get_language())


def walk(node: Node):
    """Depth-first over every node."""
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        stack.extend(reversed(current.children))


def find_all(node: Node, node_type: str) -> list[Node]:
    return [n for n in walk(node) if n.type == node_type]


def find_first(node: Node, node_type: str) -> Node | None:
    return next((n for n in walk(node) if n.type == node_type), None)


def text_of(node: Node) -> str:
    return node.text.decode("utf-8", errors="replace")


def error_nodes(root: Node) -> list[Node]:
    return [n for n in walk(root) if n.type == "ERROR" or n.is_missing]
