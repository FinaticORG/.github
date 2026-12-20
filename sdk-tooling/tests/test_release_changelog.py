from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "release_changelog.py"
spec = importlib.util.spec_from_file_location("release_changelog", SCRIPT)
assert spec and spec.loader
rc = importlib.util.module_from_spec(spec)
sys.modules["release_changelog"] = rc
spec.loader.exec_module(rc)


def test_classify_sections_scope_and_breaking() -> None:
    assert rc.classify("feat(v1): add x (#12)") == rc.Change(
        "feat", "**v1:** add x (#12)"
    )
    assert rc.classify("fix: y") == rc.Change("fix", "y")
    assert rc.classify("perf(api): z").section == "perf"
    assert rc.classify("feat!: drop a").section == "breaking"
    assert rc.classify("refactor: b", "BREAKING CHANGE: gone").section == "breaking"
    assert rc.classify("docs: c").section == "other"
    assert rc.classify("Plain subject") == rc.Change("other", "Plain subject")


def test_promote_bodies_expand_and_release_commits_skip() -> None:
    commits = [
        ("chore(release): v1.0.11", ""),
        (
            "chore(release): promote develop → staging (#150)",
            "* fix(v1): stop loop\n\n* feat(v1): add page token (#148)\n---\n",
        ),
        ("Merge pull request #1 from x/y", ""),
        ("feat(v1): add page token", ""),  # duplicate of the squashed bullet
        ("fix(deps): pin (#154)", ""),
    ]
    changes = rc.changes_from_commits(commits)
    assert [c.text for c in changes] == [
        "**v1:** stop loop",
        "**v1:** add page token (#148)",
        "**deps:** pin (#154)",
    ]


def test_render_and_fold_unreleased() -> None:
    existing = (
        "# Changelog\n\n## Unreleased\n\n- hand note\n  continued\n\n"
        "## 1.0.0\n\n- old\n"
    )
    out = rc.insert_entry(
        existing, "1.1.0", [rc.Change("feat", "new"), rc.Change("breaking", "boom")]
    )
    assert out.startswith("# Changelog\n\n## 1.1.0\n\n### Breaking changes\n\n- boom")
    assert "### Features\n\n- new" in out
    assert "### Notes\n\n- hand note\n  continued" in out
    assert "## Unreleased" not in out
    assert out.endswith("## 1.0.0\n\n- old\n")
    assert rc.insert_entry(out, "1.1.0", []) == out  # idempotent
    assert "No user-facing changes" in rc.render_entry("2.0.0", [], [])


def test_drop_already_released() -> None:
    changes = [rc.Change("feat", "**v1:** a (#1)"), rc.Change("fix", "b")]
    kept = rc.drop_already_released(changes, "## 1.0.0\n\n- **v1:** a\n")
    assert kept == [rc.Change("fix", "b")]


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def test_end_to_end_with_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "config", "user.email", "t@example.com")
    _git(tmp_path, "config", "user.name", "t")
    (tmp_path / "CHANGELOG.md").write_text("# Changelog\n\n## 1.0.0\n\n- first\n")

    def commit(message: str) -> None:
        _git(tmp_path, "commit", "-q", "--allow-empty", "-m", message)

    _git(tmp_path, "add", ".")
    commit("feat: first")
    _git(tmp_path, "tag", "v1.0.0")
    commit("fix(v1): second (#2)")
    commit("chore(release): v1.0.1")
    monkeypatch.chdir(tmp_path)
    assert rc.previous_tag("1.0.1") == "v1.0.0"
    assert rc.main(["--version", "1.0.1"]) == 0
    text = (tmp_path / "CHANGELOG.md").read_text()
    assert text.startswith(
        "# Changelog\n\n## 1.0.1\n\n### Fixes\n\n- **v1:** second (#2)"
    )
    assert "first" in text and "Release from" not in text


def test_sync_entry_copies_release_and_drops_folded_unreleased_bullets() -> None:
    develop = (
        "# Changelog\n\n## Unreleased\n\n"
        "- Released note that wraps\n  onto a second line.\n"
        "- Landed on develop after the release.\n\n"
        "## 1.0.0\n\n- Old.\n"
    )
    main = (
        "# Changelog\n\n## 1.0.1\n\n### Fixes\n\n- y (#3)\n\n### Notes\n\n"
        "- Released note that wraps\n  onto a second line.\n\n"
        "## 1.0.0\n\n- Old.\n"
    )
    synced = rc.sync_entry(develop, main, "1.0.1")
    assert synced == (
        "# Changelog\n\n## Unreleased\n\n- Landed on develop after the release.\n\n"
        "## 1.0.1\n\n### Fixes\n\n- y (#3)\n\n### Notes\n\n"
        "- Released note that wraps\n  onto a second line.\n\n"
        "## 1.0.0\n\n- Old.\n"
    )
    # idempotent; empty Unreleased disappears
    assert rc.sync_entry(synced, main, "1.0.1") == synced
    only_released = "# Changelog\n\n## Unreleased\n\n- y\n\n## 1.0.0\n\n- Old.\n"
    assert rc.sync_entry(only_released, main, "1.0.1").startswith(
        "# Changelog\n\n## 1.0.1\n"
    )
    with pytest.raises(ValueError):
        rc.sync_entry(develop, main, "9.9.9")


def test_sync_from_cli(tmp_path: Path) -> None:
    source = tmp_path / "main.md"
    target = tmp_path / "develop.md"
    source.write_text("# Changelog\n\n## 2.0.0\n\n- a\n\n## 1.0.0\n\n- b\n")
    target.write_text("# Changelog\n\n## 1.0.0\n\n- b\n")
    assert (
        rc.main(
            [
                "--version",
                "2.0.0",
                "--changelog",
                str(target),
                "--sync-from",
                str(source),
            ]
        )
        == 0
    )
    assert target.read_text() == source.read_text()
