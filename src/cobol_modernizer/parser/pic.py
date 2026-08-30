"""PICTURE clause semantics: how many bytes, and what Python type.

Validated against CardDemo: the seven record copybooks in corpus/programs.yaml
sum to exactly their registered record lengths (300/500/150/50/50/50/350), and
CBACT01C's OUTFILE and ARRYFILE golden outputs are byte-exact at 107 and 110.

Get this module wrong and every downstream week inherits the error silently.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

Usage = Literal[
    "DISPLAY",
    "COMP",
    "COMP-1",
    "COMP-2",
    "COMP-3",
    "COMP-4",
    "COMP-5",
    "BINARY",
    "PACKED-DECIMAL",
    "INDEX",
    "POINTER",
]

_SYMBOL = re.compile(r"([9AXZSVP.,\-+*$/]|CR|DB)(?:\((\d+)\))?", re.IGNORECASE)
_COMP3 = {"COMP-3", "PACKED-DECIMAL"}
_BINARY = {"COMP", "COMP-4", "COMP-5", "BINARY"}


@dataclass(frozen=True)
class PictureInfo:
    raw: str
    usage: str
    size: int  # bytes on disk
    digits: int  # total digit positions
    scale: int  # digits after the implied decimal point
    signed: bool
    is_numeric: bool

    @property
    def python_type(self) -> str:
        if not self.is_numeric:
            return "str"
        return "Decimal" if self.scale else "int"

    @property
    def spark_type(self) -> str:
        if not self.is_numeric:
            return "StringType()"
        if self.scale:
            return f"DecimalType({self.digits}, {self.scale})"
        return "LongType()" if self.digits > 9 else "IntegerType()"

    def quantum(self) -> Decimal:
        """The Decimal exponent to quantize to. COBOL truncates to this."""
        return Decimal(1).scaleb(-self.scale)


def expand(picture: str) -> str:
    """`S9(10)V99` -> `S9999999999V99`."""
    out: list[str] = []
    for symbol, count in _SYMBOL.findall(picture.upper()):
        out.append(symbol * (int(count) if count else 1))
    return "".join(out)


def parse_picture(
    picture: str, usage: str = "DISPLAY", *, sign_separate: bool = False
) -> PictureInfo:
    """Byte size and numeric shape for one PICTURE clause.

    Sizing rules that trip people up:

    - `V` is an IMPLIED decimal point. It occupies no byte. The scale is
      carried in metadata, not in the data.
    - `S` is an overpunch sign folded into the final digit byte. It occupies
      no byte either, UNLESS `SIGN IS SEPARATE` is specified. CardDemo never
      uses SIGN IS SEPARATE.
    - `P` is a scaling position outside the stored digits. No byte.
    - COMP-3 packs two digits per byte plus a sign nibble, so an odd digit
      count rounds up: `(digits // 2) + 1`. `S9(10)V99` is 12 digits and
      occupies 7 bytes, not 12.
    - COMP/BINARY sizes by digit count, not by digits themselves: 1-4 digits
      -> 2 bytes, 5-9 -> 4 bytes, 10-18 -> 8 bytes.
    """
    expanded = expand(picture)
    usage = usage.upper().replace("COMPUTATIONAL", "COMP").strip()

    digit_symbols = expanded.count("9") + expanded.count("Z") + expanded.count("*")
    alpha_symbols = expanded.count("X") + expanded.count("A")
    signed = "S" in expanded
    is_numeric = digit_symbols > 0 and alpha_symbols == 0

    if "V" in expanded:
        scale = len(expanded.split("V", 1)[1].replace("S", ""))
    elif "." in expanded and is_numeric:
        scale = len(expanded.split(".", 1)[1])
    else:
        scale = 0

    if usage in _COMP3:
        size = (digit_symbols // 2) + 1
    elif usage in _BINARY:
        size = 2 if digit_symbols <= 4 else 4 if digit_symbols <= 9 else 8
    elif usage == "COMP-1":
        size = 4
    elif usage == "COMP-2":
        size = 8
    else:
        editing = sum(expanded.count(c) for c in ".,-+/*$")
        editing += 2 * (expanded.count("CR") + expanded.count("DB"))
        size = digit_symbols + alpha_symbols + editing
        if signed and sign_separate:
            size += 1

    return PictureInfo(
        raw=picture,
        usage=usage,
        size=size,
        digits=digit_symbols,
        scale=scale,
        signed=signed,
        is_numeric=is_numeric,
    )


# --- Overpunch signs -------------------------------------------------------
# A signed DISPLAY field carries its sign in the final byte, merged with the
# last digit. `00000001940{` is +194.00: the `{` is both the digit 0 and a
# positive sign. This is the single most common source of wrong translations.

_POSITIVE = "{ABCDEFGHI"
_NEGATIVE = "}JKLMNOPQR"


def decode_overpunch(raw: str, scale: int = 0) -> Decimal:
    """Decode a zoned-decimal DISPLAY field into a Decimal."""
    if not raw:
        return Decimal(0)
    body, last = raw[:-1], raw[-1]
    sign = 1
    if last in _POSITIVE:
        digit, sign = _POSITIVE.index(last), 1
    elif last in _NEGATIVE:
        digit, sign = _NEGATIVE.index(last), -1
    elif last.isdigit():
        digit = int(last)
    else:
        raise ValueError(f"not a zoned-decimal byte: {last!r}")
    value = Decimal(f"{body}{digit}" or "0") * sign
    return value.scaleb(-scale) if scale else value


def encode_overpunch(value: Decimal, digits: int, scale: int = 0) -> str:
    """Inverse of decode_overpunch. Round-trips for every value in the corpus."""
    scaled = int(value.scaleb(scale).to_integral_value(rounding="ROUND_DOWN"))
    negative = scaled < 0
    text = str(abs(scaled)).rjust(digits, "0")[-digits:]
    table = _NEGATIVE if negative else _POSITIVE
    return text[:-1] + table[int(text[-1])]
