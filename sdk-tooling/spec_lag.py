#!/usr/bin/env python3
"""Compare this SDK's pinned FinaticAPI spec with the API's current artifact.

Reads spec/finaticapi-v1.provenance.json (pinned sha256 + source sha) and asks the
private FinaticAPI repo (same FINATIC_API_SPEC_TOKEN that spec-sync uses) for the
artifact on ``--ref`` (default develop) and the time of the last commit that
changed it. The SDK lags when the artifact hash differs and that API change is
older than ``--max-hours`` (default 24). Prints a JSON verdict; the reusable
sdk-spec-lag workflow turns it into a GitHub issue.

Needs `gh` with GH_TOKEN = FINATIC_API_SPEC_TOKEN. No other secret.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import subprocess
from pathlib import Path

ARTIFACT = "artifacts/openapi/finaticapi-v1.json"


def gh(*args: str, raw: bool = False) -> bytes:
    cmd = ["gh", "api", *(["-H", "Accept: application/vnd.github.raw"] if raw else []), *args]
    return subprocess.run(cmd, check=True, capture_output=True).stdout


def verdict(ref: str, max_hours: float, provenance: Path, now: dt.datetime | None = None) -> dict:
    pinned = json.loads(provenance.read_text())
    commit = json.loads(gh(f"repos/FinaticORG/FinaticAPI/commits?sha={ref}&path={ARTIFACT}&per_page=1"))[0]
    sha = commit["sha"]
    changed_at = dt.datetime.fromisoformat(commit["commit"]["committer"]["date"].replace("Z", "+00:00"))
    body = gh(f"repos/FinaticORG/FinaticAPI/contents/{ARTIFACT}?ref={sha}", raw=True)
    return judge(pinned, hashlib.sha256(body).hexdigest(), sha, changed_at, ref, max_hours, now)


def judge(pinned: dict, current_sha256: str, api_sha: str, changed_at: dt.datetime, ref: str,
          max_hours: float, now: dt.datetime | None = None) -> dict:
    age_h = ((now or dt.datetime.now(dt.timezone.utc)) - changed_at).total_seconds() / 3600
    in_sync = current_sha256 == pinned["sha256"]
    return {
        "ref": ref, "lagging": (not in_sync) and age_h > max_hours, "in_sync": in_sync,
        "age_hours": round(age_h, 1), "max_hours": max_hours,
        "api_sha": api_sha, "api_sha256": current_sha256, "api_changed_at": changed_at.isoformat(),
        "pinned_source_sha": pinned.get("source_sha"), "pinned_sha256": pinned["sha256"],
    }


def render_issue(v: dict) -> str:
    return (
        f"This SDK is pinned to FinaticAPI spec `{(v['pinned_source_sha'] or '')[:12]}` "
        f"(sha256 `{v['pinned_sha256'][:12]}`), but FinaticAPI `{v['ref']}` has `{v['api_sha'][:12]}` "
        f"(sha256 `{v['api_sha256'][:12]}`), changed **{v['age_hours']} h** ago "
        f"(alert threshold {v['max_hours']:g} h).\n\n"
        "spec-sync normally opens a `bot/spec-sync` PR within minutes. Check the latest **Spec sync** run and "
        "the open `bot/spec-sync` PR (failing tests or CI there is the usual cause). Run it by hand: "
        "Actions -> Spec sync -> Run workflow.\n\n"
        "This issue is updated daily and closes itself when the SDK is in sync.\n"
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--render-issue", metavar="VERDICT_JSON", help="print the issue body for a verdict file and exit")
    parser.add_argument("--ref", default="develop")
    parser.add_argument("--max-hours", type=float, default=24)
    parser.add_argument("--provenance", default="spec/finaticapi-v1.provenance.json")
    args = parser.parse_args()
    if args.render_issue:
        print(render_issue(json.loads(Path(args.render_issue).read_text())), end="")
        return 0
    print(json.dumps(verdict(args.ref, args.max_hours, Path(args.provenance)), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
