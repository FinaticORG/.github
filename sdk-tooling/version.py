#!/usr/bin/env python3
"""Single version source per SDK, plus the places that must mirror it.

Config (sdk-tooling.json in the SDK repo root):

  "version": {
    "source":  {"file": "version.go", "pattern": "(?m)^const Version = \"(?P<v>[^\"]+)\"$"},
    "mirrors": [{"file": "config/openapi-generator.yaml", "pattern": "(?m)^  packageVersion: (?P<v>\\S+)$"},
                {"file": "README.md", "pattern": "...(?P<v>...)", "count": "any"}]
  }

``pattern`` is a regex with a named group ``v`` around the version. ``count`` is the
number of expected matches (default 1; ``"any"`` = zero or more).

  version.py get              print the source version
  version.py check            fail unless every mirror equals the source
  version.py set X.Y.Z        rewrite the source and every mirror (no regeneration)
  version.py assert-newer X.Y.Z  fail unless X.Y.Z is strictly greater than the source version

Run from the SDK repo root via ``scripts/tooling.sh version <cmd>``. Stdlib only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SEMVER = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")


def load(root: Path) -> dict:
    cfg = json.loads((root / "sdk-tooling.json").read_text())["version"]
    return cfg


def entries(cfg: dict):
    yield cfg["source"]
    yield from cfg.get("mirrors", [])


def matches(root: Path, entry: dict) -> list[re.Match]:
    text = (root / entry["file"]).read_text(encoding="utf-8")
    return list(re.finditer(entry["pattern"], text))


def get(root: Path, cfg: dict) -> str:
    found = matches(root, cfg["source"])
    if len(found) != cfg["source"].get("count", 1):
        sys.exit(f"{cfg['source']['file']}: expected {cfg['source'].get('count', 1)} version match(es), found {len(found)}")
    return found[0].group("v")


def check(root: Path, cfg: dict) -> int:
    want = get(root, cfg)
    bad = []
    for entry in entries(cfg):
        found = matches(root, entry)
        expected = entry.get("count", 1)
        if expected != "any" and len(found) != expected:
            bad.append(f"{entry['file']}: expected {expected} match(es) of the version pattern, found {len(found)}")
        for m in found:
            if m.group("v") != want:
                bad.append(f"{entry['file']}: {m.group('v')} != {want}")
    if bad:
        print(f"version mirrors out of sync with {cfg['source']['file']} ({want}):", file=sys.stderr)
        print("\n".join(f"  {b}" for b in bad), file=sys.stderr)
        print("run: scripts/tooling.sh version set " + want, file=sys.stderr)
        return 1
    print(f"version {want}: source and {len(cfg.get('mirrors', []))} mirror pattern(s) agree")
    return 0


def set_version(root: Path, cfg: dict, version: str) -> None:
    if not SEMVER.match(version):
        sys.exit(f"not semver: {version}")
    for entry in entries(cfg):
        path = root / entry["file"]
        text = path.read_text(encoding="utf-8")
        found = list(re.finditer(entry["pattern"], text))
        expected = entry.get("count", 1)
        if expected != "any" and len(found) != expected:
            sys.exit(f"{entry['file']}: expected {expected} match(es), found {len(found)}; fix the pattern in sdk-tooling.json")
        for m in reversed(found):
            text = text[: m.start("v")] + version + text[m.end("v") :]
        path.write_text(text, encoding="utf-8")
    print(f"version set to {version}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("get", "check", "set", "assert-newer"))
    parser.add_argument("version", nargs="?")
    parser.add_argument("--root", default=".")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    cfg = load(root)
    if args.command == "get":
        print(get(root, cfg))
    elif args.command == "check":
        return check(root, cfg)
    elif args.command == "assert-newer":
        current = get(root, cfg)
        if not args.version or not SEMVER.match(args.version):
            sys.exit(f"not semver: {args.version}")
        key = lambda v: tuple(int(p) for p in v.split("-")[0].split("."))
        if key(args.version) <= key(current):
            sys.exit(f"{args.version} is not newer than the current version {current}")
        print(f"{current} -> {args.version}")
    else:
        if not args.version:
            sys.exit("usage: version.py set X.Y.Z")
        set_version(root, cfg, args.version)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
