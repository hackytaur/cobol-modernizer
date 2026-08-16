#!/usr/bin/env bash
# Install GnuCOBOL with a working indexed (VSAM-equivalent) file handler.
#
# THE GOTCHA: Ubuntu/Debian's `gnucobol4` package is built WITHOUT ISAM
# support. Every CardDemo VSAM program fails at compile time with
#   "compiler is not configured to support ORGANIZATION INDEXED"
# `gnucobol3` is built against Berkeley DB and works. Use it.
set -euo pipefail

case "$(uname -s)" in
  Darwin)
    brew install gnu-cobol
    ;;
  Linux)
    sudo apt-get update
    sudo apt-get remove -y gnucobol4 || true
    sudo apt-get install -y gnucobol3
    ;;
  *)
    echo "Windows: install WSL2 + Ubuntu, then re-run this script inside WSL." >&2
    exit 1
    ;;
esac

echo
cobc --version | head -1
cobc --info | grep -i "indexed file handler"
echo
if cobc --info | grep -qi "indexed file handler.*disabled"; then
  echo "FAIL: indexed handler still disabled. Build from source with --with-db." >&2
  exit 1
fi
echo "Toolchain ready."
