#!/usr/bin/env python3
"""Keep an SDK's copy of the shared TypeScript core byte-identical to sdk-core-ts/src.

  core_ts.py sync  <dir>   copy sdk-core-ts/src/*.ts (except index.ts) into <dir> (the SDK's src/core)
  core_ts.py check <dir>   fail when <dir> differs from sdk-core-ts/src (names, bytes)

The code lives once in FinaticORG/.github `sdk-core-ts/`; see its README.
"""
import pathlib
import shutil
import sys

SRC = pathlib.Path(__file__).resolve().parent.parent / "sdk-core-ts" / "src"


def files() -> list[pathlib.Path]:
    return sorted(p for p in SRC.glob("*.ts") if p.name != "index.ts")


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[1] not in ("sync", "check"):
        print(__doc__)
        return 2
    dest = pathlib.Path(argv[2])
    if argv[1] == "sync":
        dest.mkdir(parents=True, exist_ok=True)
        for p in files():
            shutil.copyfile(p, dest / p.name)
        return 0
    names = {p.name for p in files()}
    bad = [p.name for p in files() if not (dest / p.name).is_file() or (dest / p.name).read_bytes() != p.read_bytes()]
    extra = sorted(q.name for q in dest.glob("*.ts") if q.name not in names) if dest.is_dir() else []
    if bad or extra:
        print(f"{dest}: out of date: {', '.join(bad) or '-'}; unknown files: {', '.join(extra) or '-'}\n"
              f"run: .github/sdk-tooling/core_ts.py sync {dest}", file=sys.stderr)
        return 1
    print(f"{dest}: shared core current ({len(names)} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
