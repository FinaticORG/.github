"""Offline tests for the composite deploy actions: their shell runs against disposable git history, a fake `gh`, and synthetic env.

find-staging-build: moved here from the Background and API repos, which now only check that they call it (pinned by sha).
ecs-lane: lane to cluster / environment / tag map.
"""
import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
GH_STUB = '#!/bin/bash\n# Fake `gh api URL --jq EXPR`: canned JSON through the action\'s own jq filter.\nW="$WORKFLOW"\ncase "$2" in\n  *"head_sha=$GOOD_SHA&"*) json=\'{"workflow_runs":[\n    {"id":70,"run_attempt":1,"name":\'"\\"$W\\""\',"head_branch":"staging","event":"push","created_at":"2026-12-12T10:00:00Z"},\n    {"id":77,"run_attempt":2,"name":\'"\\"$W\\""\',"head_branch":"staging","event":"workflow_dispatch","created_at":"2026-12-12T11:00:00Z"},\n    {"id":98,"run_attempt":1,"name":"Security","head_branch":"staging","event":"push","created_at":"2026-12-12T13:00:00Z"},\n    {"id":99,"run_attempt":1,"name":\'"\\"$W\\""\',"head_branch":"main","event":"workflow_dispatch","created_at":"2026-12-12T12:00:00Z"}]}\' ;;\n  *"/actions/runs?"*) json=\'{"workflow_runs":[]}\' ;;\n  *"/actions/runs/77/attempts/2/jobs"*) json=\'{"jobs":[{"name":"ci","conclusion":"success"},{"name":"deploy","conclusion":"\'"$DEPLOY"\'"}]}\' ;;\n  *) json=\'{}\' ;;\nesac\nprintf \'%s\' "$json" | jq -r "$4"\n'


def action_script(name):
    steps = yaml.safe_load((ROOT / "actions" / name / "action.yml").read_text())["runs"]["steps"]
    return steps[0]["run"]


def git(repo, *args):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
    return subprocess.run(["git", "-C", str(repo), *args], env=env, check=True, capture_output=True, text=True).stdout.strip()


@pytest.mark.parametrize(
    ("deploy_conclusion", "same_tree", "reused"),
    [("success", True, True), ("skipped", True, False), ("success", False, False)],
)
@pytest.mark.parametrize("pin_file", [".finatic-core-ref", ".github/core-revision"])
def test_find_staging_build_reuses_only_a_deployed_staging_run_with_equal_tree(tmp_path, deploy_conclusion, same_tree, reused, pin_file):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "staging")
    (repo / pin_file).parent.mkdir(parents=True, exist_ok=True)
    (repo / pin_file).write_text("b" * 40 + "\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "staging")
    staging = git(repo, "rev-parse", "HEAD")
    if not same_tree:
        (repo / "extra").write_text("x")
        git(repo, "add", ".")
    git(repo, "commit", "-q", "--allow-empty", "-m", "main merge")
    head = git(repo, "rev-parse", "HEAD")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "gh").write_text(GH_STUB)
    (bindir / "gh").chmod(0o755)
    output = tmp_path / "out"
    result = subprocess.run(
        ["/bin/bash", "-c", action_script("find-staging-build")],
        cwd=repo,
        env={**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}", "GITHUB_OUTPUT": str(output), "REPO": "FinaticORG/X", "WORKFLOW": "X CI/CD",
             "CORE_PIN_FILE": pin_file, "GH_TOKEN": "t", "GOOD_SHA": staging, "DEPLOY": deploy_conclusion},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    values = dict(line.split("=", 1) for line in output.read_text().splitlines())
    assert values["head_sha"] == head
    assert values["core_revision"] == "b" * 40
    assert values["reuse_sha"] == (staging if reused else "")
    assert values["reuse_tag"] == (f"staging-{staging}-77-2" if reused else "")


@pytest.mark.parametrize(
    ("lane", "expected"),
    [
        ("main", ("finatic-cluster-production", "prod", "production", "prod")),
        ("staging", ("finatic-cluster-staging", "staging", "staging", "staging")),
        ("develop", ("finatic-cluster-staging", "staging", "staging", "staging")),
        ("", ("finatic-cluster-staging", "staging", "staging", "staging")),
    ],
)
def test_ecs_lane_maps_main_to_production_and_everything_else_to_staging(tmp_path, lane, expected):
    output = tmp_path / "out"
    result = subprocess.run(
        ["/bin/bash", "-c", action_script("ecs-lane")],
        env={**os.environ, "GITHUB_OUTPUT": str(output), "LANE": lane, "CORE_REF": "c" * 40},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    values = dict(line.split("=", 1) for line in output.read_text().splitlines())
    assert (values["cluster"], values["runtime_env"], values["ecr_manifest_tag"], values["protected_tag_prefix"]) == expected
    assert values["broker_ref"] == "c" * 40
