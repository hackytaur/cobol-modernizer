#!/usr/bin/env bash
# Build the tree-sitter COBOL grammar into build/cobol.so
#
# There is no PyPI package for this grammar -- pip install tree-sitter-cobol
# does not exist. The grammar ships as C source and has to be compiled.
set -euo pipefail

GRAMMAR_REPO=https://github.com/yutaro-sakamoto/tree-sitter-cobol.git
GRAMMAR_DIR=vendor/tree-sitter-cobol
OUT=build/cobol.so

mkdir -p vendor build
if [ ! -d "$GRAMMAR_DIR" ]; then
  git clone --depth 1 "$GRAMMAR_REPO" "$GRAMMAR_DIR"
fi

SRCS="$GRAMMAR_DIR/src/parser.c"
[ -f "$GRAMMAR_DIR/src/scanner.c" ] && SRCS="$SRCS $GRAMMAR_DIR/src/scanner.c"

gcc -shared -fPIC -O1 -I "$GRAMMAR_DIR/src" $SRCS -o "$OUT"

echo "built $OUT"
# The exported symbol is tree_sitter_COBOL (uppercase), not tree_sitter_cobol.
nm -D "$OUT" | grep -E "T tree_sitter_[A-Za-z]+$"
