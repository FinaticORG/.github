"""The shared conformance vectors are well-formed and conformance.py syncs/checks them."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

TOOLING = Path(__file__).parents[1]
VECTORS = TOOLING.parent / "sdk-conformance"
NAMES = ["errors.json", "portal-url.json", "realtime.json", "retry.json"]
SERVER_ONLY = ["webhook-signature.json"]


def conformance(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(TOOLING / "conformance.py"), *args], capture_output=True, text=True)


@pytest.mark.parametrize("name", NAMES)
def test_vector_files_parse(name: str) -> None:
    data = json.loads((VECTORS / name).read_text())
    assert data["version"] == 1 and data["description"]


def test_manifest_is_current() -> None:
    assert conformance("manifest").returncode == 0
    assert subprocess.run(["git", "diff", "--exit-code", "--", str(VECTORS / "MANIFEST.sha256")], cwd=VECTORS).returncode == 0


def test_every_vector_file_is_listed() -> None:
    assert sorted(p.name for p in VECTORS.glob("*.json")) == sorted(NAMES + SERVER_ONLY)


def test_sync_then_check_then_drift(tmp_path: Path) -> None:
    assert conformance("sync", str(tmp_path)).returncode == 0
    assert conformance("check", str(tmp_path)).returncode == 0
    (tmp_path / "retry.json").write_text("{}")
    bad = conformance("check", str(tmp_path))
    assert bad.returncode == 1 and "retry.json" in bad.stderr


def test_portal_cases_are_self_consistent() -> None:
    for case in json.loads((VECTORS / "portal-url.json").read_text())["cases"]:
        assert set(case["expect"]["params"]).isdisjoint(case["expect"].get("absent", [])), case["name"]


def test_webhook_signature_vectors_parse() -> None:
    data = json.loads((VECTORS / "webhook-signature.json").read_text())
    assert data["schema"] == "webhook-signature-fixtures.v2" and data["fixtures"]


def test_client_profile_skips_server_only_vectors(tmp_path: Path) -> None:
    assert conformance("sync", str(tmp_path), "--client").returncode == 0
    assert sorted(p.name for p in tmp_path.glob("*.json")) == NAMES
    assert conformance("check", str(tmp_path), "--client").returncode == 0
    assert conformance("check", str(tmp_path)).returncode == 1
