"""decimal.json: float vectors follow the shortest round-trip rule; the field list is sane."""
from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

VEC = json.loads((Path(__file__).parents[2] / "sdk-conformance" / "decimal.json").read_text())


def shortest_plain(text: str) -> str:
    s = format(Decimal(repr(float(text))), "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def test_float_vectors_are_shortest_round_trip() -> None:
    assert VEC["serialize_float"]
    for case in VEC["serialize_float"]:
        assert case["expect_wire_number"] == shortest_plain(case["double"]), case["name"]
        assert "e" not in case["expect_wire_number"].lower()


def test_float_vectors_never_use_the_binary_expansion() -> None:
    zero_point_one = next(c for c in VEC["serialize_float"] if c["double"] == "0.1")
    assert zero_point_one["expect_wire_number"] == "0.1"


def test_float_reject_list() -> None:
    assert set(VEC["serialize_float_reject"]) == {"NaN", "Infinity", "-Infinity"}


def test_field_list_is_unique_and_covers_the_vector_fields() -> None:
    names = VEC["fields"]
    keys = [n.replace("_", "").lower() for n in names]
    assert len(keys) == len(set(keys)) and len(names) > 60
    for case in VEC["parse"]:
        if "field" in case:
            assert case["field"].lower() in keys


def test_ts_field_block_is_generated_from_the_vectors() -> None:
    import subprocess
    import sys

    tool = Path(__file__).parents[1] / "decimal_fields.py"
    assert subprocess.run([sys.executable, str(tool), "check"], capture_output=True, text=True).returncode == 0
