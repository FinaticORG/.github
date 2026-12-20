#!/usr/bin/env python3
"""Shared SDK conformance vectors: copy them into an SDK repo and check the copy is byte-identical.

  conformance.py sync  <dir> [--client]   copy sdk-conformance/*.json and realtime_sim.py into <dir> (the SDK's test-resource dir)
  conformance.py check <dir> [--client]   fail when <dir> differs from the pinned vectors (names, bytes)
  conformance.py manifest      rewrite sdk-conformance/MANIFEST.sha256 (run after editing a vector)

The vectors live once, in FinaticORG/.github `sdk-conformance/`; every SDK keeps a byte-identical copy
(so its tests run offline) and CI proves the copy is current. Webhook signature vectors are owned by
the sender (FinaticBackground) and copied unchanged as webhook-signature.json; only server SDKs verify
webhooks, so `--client` leaves that file out of sync/check.
"""
import hashlib
import json
import pathlib
import shutil
import sys

SRC = pathlib.Path(__file__).resolve().parent.parent / "sdk-conformance"


SERVER_ONLY = {"webhook-signature.json"}
CLIENT = False


# Files an SDK vendors: the JSON vectors and scenarios, plus the realtime protocol simulator (stdlib Python)
# its realtime tests spawn. The specs (*.md, *.asyncapi.yaml) stay here and are not copied.
def all_vectors() -> list[pathlib.Path]:
    return sorted([*SRC.glob("*.json"), *SRC.glob("realtime_sim.py")])


def vectors() -> list[pathlib.Path]:
    return [p for p in all_vectors() if not (CLIENT and p.name in SERVER_ONLY)]


def digest(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def manifest_text() -> str:
    return "".join(f"{digest(p)}  {p.name}\n" for p in all_vectors())


def _repo_profile() -> str:
    """`profile` from ./sdk-tooling.json (CI runs from the SDK repo root), or ''."""
    try:
        return json.loads(pathlib.Path("sdk-tooling.json").read_text()).get("profile", "")
    except (OSError, ValueError):
        return ""


def main(argv: list[str]) -> int:
    global CLIENT
    if "--client" in argv:
        CLIENT = True
        argv = [a for a in argv if a != "--client"]
    if not CLIENT and _repo_profile() == "client":
        CLIENT = True  # the SDK's sdk-tooling.json says it is a client SDK: no server-only vectors
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "manifest":
        (SRC / "MANIFEST.sha256").write_text(manifest_text())
        return 0
    if cmd not in ("sync", "check") or len(argv) != 3:
        print(__doc__)
        return 2
    if (SRC / "MANIFEST.sha256").read_text() != manifest_text():
        print("MANIFEST.sha256 is stale: run conformance.py manifest", file=sys.stderr)
        return 1
    dest = pathlib.Path(argv[2])
    if cmd == "sync":
        dest.mkdir(parents=True, exist_ok=True)
        for p in vectors():
            shutil.copyfile(p, dest / p.name)
        return 0
    bad = []
    for p in vectors():
        q = dest / p.name
        if not q.is_file() or q.read_bytes() != p.read_bytes():
            bad.append(p.name)
    extra = sorted(q.name for q in [*dest.glob("*.json"), *dest.glob("realtime_sim.py")] if q.name not in {p.name for p in vectors()}) if dest.is_dir() else []
    if bad or extra:
        print(f"{dest}: out of date: {', '.join(bad) or '-'}; unknown files: {', '.join(extra) or '-'}\n"
              f"run: .github/sdk-tooling/conformance.py sync {dest}", file=sys.stderr)
        return 1
    print(f"{dest}: conformance vectors current ({len(vectors())} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
