#!/usr/bin/env python3
"""Fail unless every sdk-tooling pin in this repo's workflows is the same sha.

A caller pins the tooling twice:

    uses: FinaticORG/.github/.github/workflows/sdk-release.yml@<sha>
    with:
      tooling_ref: <sha>

Both must be a full 40-char sha, and every pin in every workflow file of the SDK
repo must be identical, so the reusable workflow and the scripts it runs can never
come from different revisions. (Nested ``reusable-*.yml`` calls to the security
workflows keep their own ``@main`` convention and are ignored.)

Usage: check_pin.py [--workflows .github/workflows] [--expect SHA]
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

USES = re.compile(r"^\s*uses:\s*FinaticORG/\.github/\.github/workflows/(sdk-[\w.-]+\.yml)@(\S+)\s*(?:#.*)?$", re.M)
REF = re.compile(r"^\s*tooling_ref:\s*['\"]?([^\s'\"#]+)['\"]?\s*(?:#.*)?$", re.M)
SHA = re.compile(r"^[0-9a-f]{40}$")


def collect(directory: Path) -> list[tuple[str, str, str]]:
    found = []
    for path in sorted(directory.glob("*.y*ml")):
        text = path.read_text(encoding="utf-8")
        found += [(path.name, f"uses {m.group(1)}", m.group(2)) for m in USES.finditer(text)]
        found += [(path.name, "tooling_ref", m.group(1)) for m in REF.finditer(text)]
    return found


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workflows", default=".github/workflows")
    parser.add_argument("--expect", help="require this sha (the reusable workflow's tooling_ref input)")
    args = parser.parse_args()
    pins = collect(Path(args.workflows))
    if not pins:
        print("no sdk-tooling pins found in workflows", file=sys.stderr)
        return 1
    errors = [f"{f}: {what} @ {ref!r} is not a full 40-char sha" for f, what, ref in pins if not SHA.match(ref)]
    distinct = {ref for _, _, ref in pins}
    if args.expect:
        distinct.add(args.expect)
    if len(distinct) > 1:
        errors.append("sdk-tooling pins differ: " + ", ".join(sorted(r[:12] for r in distinct)))
        errors += [f"  {f}: {what} @ {ref[:12]}" for f, what, ref in pins]
    if errors:
        print("\n".join(errors), file=sys.stderr)
        print("fix: sdk-tooling/repin.sh <sha> rewrites every pin at once", file=sys.stderr)
        return 1
    print(f"sdk-tooling pinned consistently at {next(iter(distinct))[:12]} ({len(pins)} pins)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
