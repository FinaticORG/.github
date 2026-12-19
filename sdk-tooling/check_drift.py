#!/usr/bin/env python3
"""CI gate: the curated spec and the generated tree must match what is committed.

Steps (run from the SDK repo root; ``scripts/tooling.sh check_drift``):
  1. curate_spec --check        (offline, cheap)
  2. optional ``drift.pre`` commands from sdk-tooling.json
  3. scripts/generate.sh        (the SDK's own generator wrapper; needs Docker)
  4. ``git status`` over ``drift.paths`` (default: whole repo except build/ and
     .sdk-tooling/) must be empty.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run(*cmd: str, shell: bool = False) -> None:
    subprocess.run(cmd[0] if shell else list(cmd), check=True, shell=shell)


def main() -> int:
    cfg = json.loads(Path("sdk-tooling.json").read_text())
    drift = cfg.get("drift", {})
    paths = drift.get("paths") or [".", ":(exclude)build", ":(exclude).sdk-tooling"]
    try:
        run(sys.executable, str(HERE / "curate_spec.py"), "--check")
        for pre in drift.get("pre", []):
            run(pre, shell=True)
        run("scripts/generate.sh")
    except subprocess.CalledProcessError as exc:
        return exc.returncode or 1
    status = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all", "--", *paths],
                            check=True, capture_output=True, text=True).stdout
    if status.strip():
        print("Generated code drifts from the committed tree. Run scripts/generate.sh and commit:", file=sys.stderr)
        print("\n".join(status.splitlines()[:50]), file=sys.stderr)
        return 1
    print("generated SDK is reproducible from spec/finaticapi-v1.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
