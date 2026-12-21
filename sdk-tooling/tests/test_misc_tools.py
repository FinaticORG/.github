"""Tests for check_drift.py, changelog_entry.py and spec_lag.py's CLI/network seams."""
from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

import pytest

from test_tools import TOOLING, load


# --- check_drift.py ----------------------------------------------------------


@pytest.fixture()
def drift(tmp_path: Path, monkeypatch):
    mod = load("check_drift")
    monkeypatch.chdir(tmp_path)
    (tmp_path / "sdk-tooling.json").write_text(json.dumps({"drift": {"pre": ["echo pre"], "paths": ["src"]}}))
    calls: list = []
    status = {"out": ""}

    def fake_run(cmd, check=False, shell=False, capture_output=False, text=False):
        calls.append((cmd, shell))
        if cmd and cmd[0] == "git":
            return subprocess.CompletedProcess(cmd, 0, stdout=status["out"], stderr="")
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    return mod, calls, status


def test_check_drift_runs_curate_pre_generate_then_git_status(drift, capsys) -> None:
    mod, calls, _ = drift
    assert mod.main() == 0
    kinds = [c[0] if isinstance(c[0], str) else c[0][1] if c[0][0] == sys.executable else c[0][0] for c in calls]
    assert kinds[0].endswith("curate_spec.py")
    assert kinds[1:3] == ["echo pre", "scripts/generate.sh"]
    git = calls[-1][0]
    assert git[:2] == ["git", "status"] and git[-2:] == ["--", "src"]
    assert "reproducible" in capsys.readouterr().out


def test_check_drift_reports_drifted_files(drift, capsys) -> None:
    mod, _, status = drift
    status["out"] = " M src/a.go\n?? src/b.go\n"
    assert mod.main() == 1
    err = capsys.readouterr().err
    assert "drifts" in err and "src/a.go" in err and "src/b.go" in err


def test_check_drift_propagates_generator_failure(drift, monkeypatch) -> None:
    mod, _, _ = drift

    def boom(*cmd, shell=False):
        raise subprocess.CalledProcessError(7, "x")

    monkeypatch.setattr(mod, "run", boom)
    assert mod.main() == 7


def test_check_drift_default_paths_exclude_build(drift) -> None:
    mod, calls, _ = drift
    Path("sdk-tooling.json").write_text("{}")
    assert mod.main() == 0
    assert calls[-1][0][-3:] == [".", ":(exclude)build", ":(exclude).sdk-tooling"]


# --- changelog_entry.py ------------------------------------------------------

CHANGELOG = "# Changelog\n\n## [1.2.0] - 2026-12-01\n- added x\n\n## 1.1.0\n- fixed y\n\n## [1.0.0]\n"


def entry(tmp_path: Path, version: str) -> subprocess.CompletedProcess:
    (tmp_path / "CHANGELOG.md").write_text(CHANGELOG)
    return subprocess.run([sys.executable, str(TOOLING / "changelog_entry.py"), version], cwd=tmp_path,
                          capture_output=True, text=True)


def test_changelog_entry_prints_one_version_and_strips_v_prefix(tmp_path: Path) -> None:
    assert entry(tmp_path, "v1.2.0").stdout.strip() == "- added x"
    assert entry(tmp_path, "1.1.0").stdout.strip() == "- fixed y"


def test_changelog_entry_fails_when_missing_or_empty(tmp_path: Path) -> None:
    assert entry(tmp_path, "9.9.9").returncode == 1
    empty = entry(tmp_path, "1.0.0")
    assert empty.returncode == 1 and "no entry for 1.0.0" in empty.stderr


# --- spec_lag.py -------------------------------------------------------------


def test_spec_lag_verdict_uses_api_commit_and_hash_of_artifact(tmp_path: Path, monkeypatch) -> None:
    lag = load("spec_lag")
    prov = tmp_path / "p.json"
    prov.write_text(json.dumps({"sha256": "pinned", "source_sha": "s" * 40}))
    seen: list = []

    def fake_gh(*args, raw=False):
        seen.append(args[0])
        if raw:
            return b"artifact-bytes"
        return json.dumps([{"sha": "c" * 40, "commit": {"committer": {"date": "2026-12-18T00:00:00Z"}}}]).encode()

    monkeypatch.setattr(lag, "gh", fake_gh)
    now = dt.datetime(2026, 12, 19, 12, tzinfo=dt.timezone.utc)
    v = lag.verdict("develop", 24, prov, now)
    assert v["lagging"] is True and v["age_hours"] == 36.0 and v["api_sha"] == "c" * 40
    assert "sha=develop" in seen[0] and f"ref={'c' * 40}" in seen[1]


def test_spec_lag_cli_prints_verdict_and_renders_issue(tmp_path: Path, monkeypatch, capsys) -> None:
    lag = load("spec_lag")
    verdict = {"ref": "develop", "lagging": True, "in_sync": False, "age_hours": 30.0, "max_hours": 24,
               "api_sha": "a" * 40, "api_sha256": "b" * 64, "api_changed_at": "x",
               "pinned_source_sha": None, "pinned_sha256": "c" * 64}
    monkeypatch.setattr(lag, "verdict", lambda ref, hours, prov: verdict)
    monkeypatch.setattr(sys, "argv", ["spec_lag.py", "--ref", "develop"])
    assert lag.main() == 0
    assert json.loads(capsys.readouterr().out)["lagging"] is True
    path = tmp_path / "v.json"
    path.write_text(json.dumps(verdict))
    monkeypatch.setattr(sys, "argv", ["spec_lag.py", "--render-issue", str(path)])
    assert lag.main() == 0
    assert "**30.0 h** ago" in capsys.readouterr().out


def test_spec_lag_gh_wrapper_builds_command(monkeypatch) -> None:
    lag = load("spec_lag")
    got = {}

    def fake_run(cmd, check, capture_output):
        got["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0, stdout=b"ok")

    monkeypatch.setattr(lag.subprocess, "run", fake_run)
    assert lag.gh("repos/x", raw=True) == b"ok"
    assert got["cmd"] == ["gh", "api", "-H", "Accept: application/vnd.github.raw", "repos/x"]
    lag.gh("repos/y")
    assert got["cmd"] == ["gh", "api", "repos/y"]
