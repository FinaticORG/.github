#!/usr/bin/env python3
"""Exercise the actual workflow shells only on disposable synthetic Git history."""
import argparse
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path.cwd()  # the caller repo checkout (holds the gitleaks config)
CONFIG = os.environ.get("GITLEAKS_CONFIG", ".gitleaks.toml")
WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/reusable-secret-scan.yml"
SYNTHETIC = "Z7q4M9v2L8r5B3n6H1x0D4p9"
ZERO = "0" * 40
MISSING = "1" * 40


def workflow_shell(name):
    lines = WORKFLOW.read_text().splitlines()
    start = lines.index("      - name: " + name)
    start = lines.index("        run: |", start) + 1
    body = []
    for line in lines[start:]:
        if line and not line.startswith("          "):
            break
        body.append(line[10:])
    assert body, "workflow shell not found"
    return "\n".join(body)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--gitleaks", type=Path, required=True)
    args = parser.parse_args()
    binary = args.gitleaks.resolve()
    assert binary.is_file()
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null", GIT_TERMINAL_PROMPT="0")
    resolver = workflow_shell("Resolve commit range")
    scanner = workflow_shell("Scan added lines (values redacted)")
    checks = []
    with tempfile.TemporaryDirectory(prefix="secret-scan-", dir=os.environ.get("RUNNER_TEMP") or os.environ.get("TMPDIR")) as tmp:
        tmp = Path(tmp)
        tools = tmp / "tools"
        tools.mkdir()
        (tools / "gitleaks").symlink_to(binary)
        env["RUNNER_TEMP"] = str(tools)

        def run(argv, cwd, extra=None):
            return subprocess.run(argv, cwd=cwd, env=env | (extra or {}), text=True, capture_output=True)

        def git(cwd, *argv):
            p = run(["git", *argv], cwd)
            assert p.returncode == 0, "synthetic Git setup failed: " + argv[0]
            return p.stdout.strip()

        def init(name):
            d = tmp / name
            d.mkdir()
            git(d, "init", "-q")
            git(d, "config", "user.name", "Synthetic Test")
            git(d, "config", "user.email", "synthetic@example.invalid")
            shutil.copyfile(ROOT / CONFIG, d / ".gitleaks.toml")
            return d

        def commit(d, label):
            git(d, "add", "-A")
            git(d, "commit", "-qm", label)
            return git(d, "rev-parse", "HEAD")

        def check(name, condition):
            assert condition, name
            checks.append(name)

        def resolve(d, event, head, before=ZERO, base=""):
            out = tmp / "range.output"
            out.write_text("")
            p = run(["bash", "-c", resolver], d, dict(EVENT_NAME=event, PUSH_AFTER=head, PUSH_BEFORE=before, PR_HEAD=head, PR_BASE=base, GITHUB_OUTPUT=str(out)))
            text = out.read_text()
            scope = text.removeprefix("range=").strip()
            return p, scope

        def detected(p):
            return p.returncode == 1 and "finatic-env-secret-assignment" in p.stdout + p.stderr

        def scan(d, scope):
            p = run(["bash", "-c", scanner], d, {"RANGE": scope, "GITLEAKS_CONFIG": ".gitleaks.toml"})
            check("redacted scanner output", SYNTHETIC not in p.stdout + p.stderr)
            return p

        d = init("history")
        (d / "clean.txt").write_text("clean\n")
        base = commit(d, "clean root")
        (d / ".env.fixture").write_text("DATABASE_PASS=" + SYNTHETIC + "\n")
        commit(d, "synthetic addition")
        (d / ".env.fixture").unlink()
        commit(d, "synthetic removal")
        (d / "clean.txt").write_text("clean tip\n")
        head = commit(d, "clean tip")
        for label, event, before, expected in [
            ("normal PR", "pull_request", "", base + ".." + head),
            ("normal push", "push", base, base + ".." + head),
            ("zero-before add/remove before clean tip", "push", ZERO, head),
        ]:
            p, scope = resolve(d, event, head, before, base)
            check(label + " scope", p.returncode == 0 and scope == expected)
            check(label + " detects historical addition", detected(scan(d, scope)))
        for label, before in [("missing nonzero before", MISSING), ("absent before", ""), ("malformed before", "HEAD")]:
            p, scope = resolve(d, "push", head, before)
            check(label + " fails closed without output", p.returncode != 0 and not scope)
        for event, h, b in [("push", MISSING, ZERO), ("push", "HEAD", ZERO), ("unknown", head, ZERO)]:
            p, scope = resolve(d, event, h, b)
            check("invalid event/head fails closed", p.returncode != 0 and not scope)
        git(d, "checkout", "-qb", "base-side", base)
        (d / "base-side.txt").write_text("base only\n")
        divergent = commit(d, "divergent base")
        p, scope = resolve(d, "pull_request", head, base=divergent)
        check("divergent PR merge-base", p.returncode == 0 and scope == base + ".." + head)
        check("divergent PR detects addition", detected(scan(d, scope)))
        p, scope = resolve(d, "push", head, divergent)
        check("available nonancestor before", p.returncode == 0 and scope == divergent + ".." + head)
        check("nonancestor push detects addition", detected(scan(d, scope)))
        p, scope = resolve(d, "push", head, head)
        check("valid empty range", p.returncode == 0 and scan(d, scope).returncode == 0)

        root = init("root-positive")
        (root / ".env.fixture").write_text("DATABASE_PASS=" + SYNTHETIC + "\n")
        root_head = commit(root, "synthetic positive root")
        p, scope = resolve(root, "push", root_head)
        check("root-only scope", p.returncode == 0 and scope == root_head)
        check("root-only positive detected", detected(scan(root, scope)))
        clean = init("root-negative")
        (clean / "hello.txt").write_text("clean\n")
        clean_head = commit(clean, "clean root")
        p, scope = resolve(clean, "push", clean_head)
        check("clean root succeeds", p.returncode == 0 and scan(clean, scope).returncode == 0)
        for scope in ["", root_head + "^.." + root_head, MISSING, "--all", root_head + "xx" + root_head]:
            check("invalid scanner scope rejected", scan(root, scope).returncode != 0)
        # A missing parent must not yield a clean scan or resolver output.
        git(d, "checkout", "--detach", head)
        parent = git(d, "rev-parse", head + "^")
        obj = d / ".git/objects" / parent[:2] / parent[2:]
        saved = obj.read_bytes()
        obj.unlink()
        p, scope = resolve(d, "push", head)
        check("missing history fails closed", p.returncode != 0 and not scope)
        check("scanner rejects missing history", scan(d, head).returncode != 0)
        obj.write_bytes(saved)
        shallow = tmp / "shallow"
        git(tmp, "clone", "-q", "--depth=1", d.as_uri(), str(shallow))
        p, scope = resolve(shallow, "push", head)
        check("shallow resolver rejected", p.returncode != 0 and not scope)
        check("shallow scanner rejected", scan(shallow, head).returncode != 0)
    print(f"PASS: {len(checks)} synthetic assertions (workflow resolver + actual pinned scanner)")


if __name__ == "__main__":
    main()
