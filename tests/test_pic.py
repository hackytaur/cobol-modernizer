from decimal import Decimal

import pytest

from cobol_modernizer.parser.pic import (
    decode_overpunch,
    encode_overpunch,
    expand,
    parse_picture,
)


@pytest.mark.parametrize(
    "pic,expected",
    [
        ("S9(10)V99", "S9999999999V99"),
        ("X(10)", "XXXXXXXXXX"),
        ("9(11)", "99999999999"),
    ],
)
def test_expand(pic, expected):
    assert expand(pic) == expected


@pytest.mark.parametrize(
    "pic,usage,size",
    [
        ("9(11)", "DISPLAY", 11),
        ("X(01)", "DISPLAY", 1),
        ("S9(10)V99", "DISPLAY", 12),  # V and S take no bytes
        ("S9(10)V99", "COMP-3", 7),  # 12 digits -> 6 bytes + sign nibble
        ("S9(9)", "COMP", 4),
        ("S9(4)", "COMP", 2),
        ("S9(18)", "COMP", 8),
        ("X(178)", "DISPLAY", 178),
    ],
)
def test_sizes(pic, usage, size):
    assert parse_picture(pic, usage).size == size


def test_sign_separate_adds_a_byte():
    assert parse_picture("S9(5)", "DISPLAY", sign_separate=True).size == 6


def test_scale_and_type():
    info = parse_picture("S9(10)V99")
    assert (info.scale, info.digits, info.signed) == (2, 12, True)
    assert info.python_type == "Decimal"
    assert info.spark_type == "DecimalType(12, 2)"


@pytest.mark.parametrize(
    "raw,scale,expected",
    [
        ("00000001940{", 2, Decimal("194.00")),  # from acctdata.txt record 1
        ("00000000000}", 2, Decimal("0.00")),  # negative zero
        ("00000000001A", 2, Decimal("0.11")),
        ("00000000001J", 2, Decimal("-0.11")),
    ],
)
def test_decode_overpunch(raw, scale, expected):
    assert decode_overpunch(raw, scale) == expected


@pytest.mark.parametrize("value", ["194.00", "-0.11", "0.00", "-99999999.99"])
def test_overpunch_round_trip(value):
    encoded = encode_overpunch(Decimal(value), digits=12, scale=2)
    assert len(encoded) == 12
    assert decode_overpunch(encoded, 2) == Decimal(value)
