"""Turn raw fixed-format COBOL into something a parser can accept.

Mainframe COBOL source is column-significant. Cols 1-6 are a sequence number,
col 7 is an indicator, cols 8-72 are code, and cols 73-80 are an identification
area that programmers used for anything. Feeding raw source to a grammar that
assumes free format produces spurious errors that look like syntax bugs.

Measured on the CardDemo batch corpus: 7/12 programs parse clean from raw
source, 9/12 after this pass. All six registered corpus programs are in the
clean set.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Indicator characters in column 7.
COMMENT_INDICATORS = frozenset("*/")
CONTINUATION_INDICATOR = "-"
DEBUG_INDICATOR = "D"

# The grammar requires whitespace around relational operators. Real COBOL
# does not: `IF WS-FLAG NOT= 'Y'` is legal and appears in CBACT04C line 194
# and CBTRN03C line 181. Both parse clean once normalized.
_TIGHT_RELATION = re.compile(r"\b(NOT|GREATER|LESS|EQUAL)\s*(=|<|>)")


@dataclass
class SourceLine:
    """One physical line, with its origin preserved for error reporting."""

    lineno: int  # 1-based, in the original file
    indicator: str
    text: str  # cols 8-72, right-stripped
    is_comment: bool = False
    is_continuation: bool = False


@dataclass
class ReadResult:
    """Normalized source plus a map back to original line numbers."""

    text: str
    lines: list[SourceLine] = field(default_factory=list)
    # logical line index -> original file lineno. Needed because continuation
    # lines collapse, so tree-sitter row numbers no longer match the file.
    line_map: dict[int, int] = field(default_factory=dict)

    def original_lineno(self, parsed_row: int) -> int:
        """Map a 0-based tree-sitter row back to a 1-based file line."""
        return self.line_map.get(parsed_row, parsed_row + 1)


def read_fixed_format(source: str, *, keep_debug: bool = False) -> ReadResult:
    """Normalize fixed-format COBOL for parsing.

    - drops cols 73-80 (identification area)
    - preserves comment lines as comments rather than deleting them, because
      the business rules extractor in Week 6 reads them
    - joins continuation lines (col 7 = '-') onto the previous line
    - drops debug lines (col 7 = 'D') unless keep_debug
    - normalizes tight relational operators
    """
    out: list[str] = []
    lines: list[SourceLine] = []
    line_map: dict[int, int] = {}

    for lineno, raw in enumerate(source.splitlines(), start=1):
        padded = raw.ljust(80)
        indicator = padded[6]
        body = padded[7:72].rstrip()

        if indicator in COMMENT_INDICATORS:
            lines.append(SourceLine(lineno, indicator, body, is_comment=True))
            line_map[len(out)] = lineno
            out.append("      *" + body)
            continue

        if indicator.upper() == DEBUG_INDICATOR and not keep_debug:
            continue

        if indicator == CONTINUATION_INDICATOR and out:
            # A continuation splits a literal mid-token. The fragment on this
            # line opens with the same quote character the previous line left
            # dangling; strip it and splice the pieces together.
            lines.append(SourceLine(lineno, indicator, body, is_continuation=True))
            out[-1] = out[-1].rstrip() + body.strip().lstrip("'\"")
            continue

        lines.append(SourceLine(lineno, indicator, body))
        line_map[len(out)] = lineno
        out.append("       " + body)

    text = "\n".join(out)
    text = _TIGHT_RELATION.sub(r"\1 \2", text)

    return ReadResult(text=text, lines=lines, line_map=line_map)


def strip_comments(result: ReadResult) -> str:
    """Code only. Use for parsing; keep the comments for rule extraction."""
    return "\n".join(line for line in result.text.splitlines() if not line.lstrip().startswith("*"))
