"""core_ts.py syncs and checks the shared TypeScript core copy."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

TOOLING = Path(__file__).parents[1]
CORE = TOOLING.parent / "sdk-core-ts" / "src"


def core_ts(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(TOOLING / "core_ts.py"), *args], capture_output=True, text=True)


def test_sync_then_check_then_drift(tmp_path: Path) -> None:
    assert core_ts("sync", str(tmp_path)).returncode == 0
    assert sorted(p.name for p in tmp_path.glob("*.ts")) == sorted(p.name for p in CORE.glob("*.ts") if p.name != "index.ts")
    assert core_ts("check", str(tmp_path)).returncode == 0
    (tmp_path / "request-id.ts").write_text("// edited")
    bad = core_ts("check", str(tmp_path))
    assert bad.returncode == 1 and "request-id.ts" in bad.stderr
    (tmp_path / "request-id.ts").unlink()
    assert core_ts("check", str(tmp_path)).returncode == 1


def test_unknown_files_fail(tmp_path: Path) -> None:
    core_ts("sync", str(tmp_path))
    (tmp_path / "extra.ts").write_text("export {};")
    assert "extra.ts" in core_ts("check", str(tmp_path)).stderr


def test_index_exports_every_file() -> None:
    index = (CORE / "index.ts").read_text()
    for p in CORE.glob("*.ts"):
        if p.name != "index.ts":
            assert f"'./{p.stem}'" in index
    for p in CORE.glob("*/*.ts"):
        assert f"'./{p.parent.name}/{p.stem}'" in index


def test_subdirectory_files_sync_check_and_drift(tmp_path: Path) -> None:
    sub = sorted(p for p in CORE.glob("*/*.ts"))
    assert sub, "the core has at least one subdirectory file (realtime/)"
    assert core_ts("sync", str(tmp_path)).returncode == 0
    for p in sub:
        assert (tmp_path / p.parent.name / p.name).read_bytes() == p.read_bytes()
    victim = tmp_path / sub[0].parent.name / sub[0].name
    victim.write_text("// edited")
    bad = core_ts("check", str(tmp_path))
    assert bad.returncode == 1 and f"{sub[0].parent.name}/{sub[0].name}" in bad.stderr
    victim.unlink()
    assert core_ts("check", str(tmp_path)).returncode == 1
    core_ts("sync", str(tmp_path))
    (tmp_path / sub[0].parent.name / "extra.ts").write_text("export {};")
    assert f"{sub[0].parent.name}/extra.ts" in core_ts("check", str(tmp_path)).stderr
