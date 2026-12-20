#!/usr/bin/env python3
"""Generate the decimal field list of the shared TypeScript core from the shared vectors.

  decimal_fields.py sync    rewrite the DECIMAL_FIELDS block of sdk-core-ts/src/decimal.ts from sdk-conformance/decimal.json
  decimal_fields.py check   fail when the block differs (CI)

The names live once, in `decimal.json` `fields`; the TypeScript parser/serializer list is generated, not maintained by hand.
"""
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
VECTORS = ROOT / "sdk-conformance" / "decimal.json"
TARGET = ROOT / "sdk-core-ts" / "src" / "decimal.ts"
BEGIN = "// DECIMAL_FIELDS:begin"
END = "// DECIMAL_FIELDS:end"
HEADER = (
    "// DECIMAL_FIELDS:begin (GENERATED from sdk-conformance/decimal.json `fields` by sdk-tooling/decimal_fields.py; "
    "do not edit by hand. scripts/decimal_spec.py in each SDK reads this block)"
)


def block() -> str:
    names = json.loads(VECTORS.read_text())["fields"]
    keys = [n.replace("_", "").lower() for n in names]
    if len(keys) != len(set(keys)) or not all(re.fullmatch(r"[A-Za-z0-9_]+", n) for n in names):
        raise SystemExit("decimal.json fields: duplicate or invalid name")
    body = "".join(f"  '{n}',\n" for n in names)
    return f"{HEADER}\nconst DECIMAL_FIELD_LIST = [\n{body}];\n"


def render(src: str) -> str:
    head, rest = src.split(BEGIN, 1)
    _, tail = rest.split(END, 1)
    return head + block() + END + tail


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] not in ("sync", "check"):
        print(__doc__)
        return 2
    src = TARGET.read_text()
    out = render(src)
    if argv[1] == "sync":
        TARGET.write_text(out)
        return 0
    if out != src:
        print("decimal.ts DECIMAL_FIELDS is out of date: run .github/sdk-tooling/decimal_fields.py sync", file=sys.stderr)
        return 1
    print("decimal.ts DECIMAL_FIELDS current")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
