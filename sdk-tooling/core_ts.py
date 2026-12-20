#!/usr/bin/env python3
"""Keep an SDK's copy of the shared TypeScript core byte-identical to sdk-core-ts/src.

  core_ts.py sync  <dir>   copy sdk-core-ts/src/*.ts (except index.ts) and sdk-core-ts/src/<subdir>/*.ts (one level
                           of subdirectories, e.g. realtime/) into <dir> (the SDK's src/core)
  core_ts.py check <dir>   fail when <dir> differs from sdk-core-ts/src (names, bytes)

The code lives once in FinaticORG/.github `sdk-core-ts/`; see its README.
"""
import pathlib
import shutil
import sys

SRC = pathlib.Path(__file__).resolve().parent.parent / "sdk-core-ts" / "src"


def files() -> list[pathlib.Path]:
    """Top-level *.ts (not the package index.ts) plus *.ts one subdirectory down."""
    top = [p for p in SRC.glob("*.ts") if p.name != "index.ts"]
    return sorted(top + list(SRC.glob("*/*.ts")))


def rel(p: pathlib.Path) -> str:
    return p.relative_to(SRC).as_posix()


def present(dest: pathlib.Path) -> set[str]:
    """Every *.ts the SDK copy holds, at the same two depths."""
    if not dest.is_dir():
        return set()
    return {q.relative_to(dest).as_posix() for q in [*dest.glob("*.ts"), *dest.glob("*/*.ts")]}


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[1] not in ("sync", "check"):
        print(__doc__)
        return 2
    dest = pathlib.Path(argv[2])
    if argv[1] == "sync":
        dest.mkdir(parents=True, exist_ok=True)
        for p in files():
            target = dest / rel(p)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, target)
        return 0
    names = {rel(p) for p in files()}
    bad = [rel(p) for p in files() if not (dest / rel(p)).is_file() or (dest / rel(p)).read_bytes() != p.read_bytes()]
    extra = sorted(present(dest) - names)
    if bad or extra:
        print(f"{dest}: out of date: {', '.join(bad) or '-'}; unknown files: {', '.join(extra) or '-'}\n"
              f"run: .github/sdk-tooling/core_ts.py sync {dest}", file=sys.stderr)
        return 1
    print(f"{dest}: shared core current ({len(names)} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
