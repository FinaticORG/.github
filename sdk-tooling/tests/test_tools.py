"""Tests for version.py, check_pin.py, spec_lag.py and the curate_spec guards."""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

TOOLING = Path(__file__).parents[1]


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, TOOLING / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def run(script: str, *args: str, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(TOOLING / script), *args], cwd=cwd, capture_output=True, text=True)


# --- version.py -------------------------------------------------------------


@pytest.fixture()
def sdk(tmp_path: Path) -> Path:
    (tmp_path / "version.go").write_text('package x\n\nconst Version = "0.4.1"\n')
    (tmp_path / "config").mkdir()
    (tmp_path / "config/g.yaml").write_text("generatorOptions:\n  packageVersion: 0.4.1\n")
    (tmp_path / "README.md").write_text("use dev:x:0.4.1 and dev:x:0.4.1\n")
    (tmp_path / "sdk-tooling.json").write_text(json.dumps({
        "profile": "server",
        "version": {
            "source": {"file": "version.go", "pattern": '(?m)^const Version = "(?P<v>[^"]+)"$'},
            "mirrors": [
                {"file": "config/g.yaml", "pattern": r"(?m)^  packageVersion: (?P<v>\S+)$"},
                {"file": "README.md", "pattern": r"dev:x:(?P<v>[0-9.]+)", "count": 2},
            ],
        },
    }))
    return tmp_path


def test_version_get_check_set_roundtrip(sdk: Path) -> None:
    assert run("version.py", "get", cwd=sdk).stdout.strip() == "0.4.1"
    assert run("version.py", "check", cwd=sdk).returncode == 0
    assert run("version.py", "set", "2.0.0", cwd=sdk).returncode == 0
    assert 'Version = "2.0.0"' in (sdk / "version.go").read_text()
    assert (sdk / "README.md").read_text() == "use dev:x:2.0.0 and dev:x:2.0.0\n"
    assert run("version.py", "check", cwd=sdk).returncode == 0


def test_version_check_detects_drifted_mirror(sdk: Path) -> None:
    (sdk / "config/g.yaml").write_text("  packageVersion: 0.4.0\n")
    result = run("version.py", "check", cwd=sdk)
    assert result.returncode == 1
    assert "0.4.0 != 0.4.1" in result.stderr


def test_version_check_detects_pattern_that_stopped_matching(sdk: Path) -> None:
    (sdk / "README.md").write_text("no pins here\n")
    assert run("version.py", "check", cwd=sdk).returncode == 1


def test_version_assert_newer_and_semver(sdk: Path) -> None:
    assert run("version.py", "assert-newer", "0.4.2", cwd=sdk).returncode == 0
    assert run("version.py", "assert-newer", "0.4.1", cwd=sdk).returncode == 1
    assert run("version.py", "assert-newer", "0.10.0", cwd=sdk).returncode == 0  # numeric, not lexical
    assert run("version.py", "set", "v2", cwd=sdk).returncode == 1


# --- check_pin.py -----------------------------------------------------------

SHA_A = "a" * 40
SHA_B = "b" * 40


def workflows(tmp_path: Path, **files: str) -> Path:
    wf = tmp_path / ".github/workflows"
    wf.mkdir(parents=True)
    for name, text in files.items():
        (wf / f"{name}.yml").write_text(text)
    return wf


def pin_run(wf: Path, *extra: str) -> subprocess.CompletedProcess:
    return run("check_pin.py", "--workflows", str(wf), *extra, cwd=wf)


def test_check_pin_accepts_consistent_pins(tmp_path: Path) -> None:
    wf = workflows(
        tmp_path,
        a=f"jobs:\n  s:\n    uses: FinaticORG/.github/.github/workflows/sdk-spec-sync.yml@{SHA_A}\n    with:\n      tooling_ref: {SHA_A}\n",
        b=f"jobs:\n  r:\n    uses: FinaticORG/.github/.github/workflows/sdk-release.yml@{SHA_A} # note\n    with:\n      tooling_ref: '{SHA_A}'\n",
        sec="jobs:\n  g:\n    uses: FinaticORG/.github/.github/workflows/reusable-gitleaks.yml@main\n",
    )
    assert pin_run(wf, "--expect", SHA_A).returncode == 0


def test_check_pin_rejects_uses_vs_ref_mismatch(tmp_path: Path) -> None:
    wf = workflows(tmp_path, a=f"    uses: FinaticORG/.github/.github/workflows/sdk-release.yml@{SHA_A}\n      tooling_ref: {SHA_B}\n")
    result = pin_run(wf)
    assert result.returncode == 1 and "differ" in result.stderr


def test_check_pin_rejects_branch_refs_and_expect_mismatch(tmp_path: Path) -> None:
    wf = workflows(tmp_path, a="    uses: FinaticORG/.github/.github/workflows/sdk-release.yml@main\n      tooling_ref: main\n")
    assert pin_run(wf).returncode == 1
    wf2 = workflows(tmp_path / "x", a=f"    uses: FinaticORG/.github/.github/workflows/sdk-release.yml@{SHA_A}\n      tooling_ref: {SHA_A}\n")
    assert pin_run(wf2, "--expect", SHA_B).returncode == 1


# --- spec_lag.py ------------------------------------------------------------


def test_spec_lag_judgement() -> None:
    lag = load("spec_lag")
    now = dt.datetime(2026, 12, 19, 12, tzinfo=dt.timezone.utc)
    pinned = {"sha256": "old", "source_sha": "s" * 40}

    def judge(current: str, hours_ago: float):
        return lag.judge(pinned, current, "a" * 40, now - dt.timedelta(hours=hours_ago), "develop", 24, now)

    assert judge("old", 100)["lagging"] is False  # in sync, however old
    assert judge("new", 3)["lagging"] is False  # sync PR still has time
    assert judge("new", 25)["lagging"] is True
    assert "FinaticAPI `develop`" in lag.render_issue(judge("new", 25))


# --- curate_spec guards -----------------------------------------------------


def test_curate_guard_blocks_credential_surface() -> None:
    curate = load("curate_spec")
    clean = {"paths": {"/api/v1/accounts": {}}, "components": {"schemas": {"Account": {"properties": {"id": {}}}}}}
    curate.assert_no_broker_credentials(clean, "server")
    for bad in (
        {"paths": {"/api/v1/owner-portal/brokers/connect": {}}, "components": {"schemas": {}}},
        {"paths": {}, "components": {"schemas": {"BrokerConnectionRequest": {}}}},
        {"paths": {}, "components": {"schemas": {"Login": {"properties": {"password": {}}}}}},
    ):
        with pytest.raises(SystemExit):
            curate.assert_no_broker_credentials(bad, "server")


def test_curate_variants_from_config() -> None:
    curate = load("curate_spec")
    base = {"paths": {}, "components": {"schemas": {
        "Order": {"type": "object", "description": "typed", "properties": {"a": {}}},
        "Kind": {"enum": ["x", "y"]},
        "Mixed": {"anyOf": [{"$ref": "#/components/schemas/Kind"}, {"type": "string"}]},
    }}}
    out = curate.make_variant(base, base, {"collapse_scalar_unions": True, "freeform": ["Order"]})
    assert out["components"]["schemas"]["Order"] == {"type": "object", "additionalProperties": True, "description": "typed"}
    assert out["components"]["schemas"]["Mixed"]["type"] == "string"
    assert base["components"]["schemas"]["Order"]["properties"] == {"a": {}}  # input untouched
