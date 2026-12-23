# sdk-tooling — the one place for Finatic SDK plumbing

Applies to all 11 SDK repos (`FinaticServerSDK-{Node,Python,Go,Java,DotNet,PHP,Ruby}`, `FinaticClientSDK`,
`FinaticClientSDK-{Swift,Kotlin,Dart}`). Behaviour that is the same in every language lives **here, once**;
a repo keeps only what is genuinely per-language (generator wrapper `scripts/generate.sh`, `ci.yml`, publish job,
`sdk-tooling.json`). This `.github` repo is public, so reusable workflows need no Actions "access" setting.

## What is where

| Concern | Shared (this repo) | Per SDK repo |
| --- | --- | --- |
| Spec curation + credential guard | `curate_spec.py` | `sdk-tooling.json` → `profile`, `curate` (variants, helper schemas) |
| Pin a FinaticAPI artifact | `pull_spec.sh` (default ref `develop`) | — |
| Generated-tree drift gate | `check_drift.py` | `sdk-tooling.json` → `drift` (paths, pre-checks), `scripts/generate.sh` |
| Version: one source + mirrors | `version.py get/check/set/assert-newer` | `sdk-tooling.json` → `version.source`, `version.mirrors` |
| Changelog from conventional commits | `release_changelog.py`, `changelog_entry.py` | `CHANGELOG.md` |
| Pin consistency | `check_pin.py`, `repin.sh` | — |
| Spec-lag alert | `spec_lag.py`, `sdk-spec-lag.yml` | `.github/workflows/spec-lag.yml` (thin caller) |
| Toolchain install | `actions/setup` composite action | inputs in the callers |
| Spec sync / prepare release / release / security / checks | `sdk-*.yml` reusable workflows | thin callers: `spec-sync.yml`, `prepare-release.yml`, `release.yml`, `security.yml`, `checks.yml` |
| Entry point | `tooling.sh` (identical copy at `scripts/tooling.sh`) | — |

Local use: `scripts/tooling.sh curate_spec [--check]`, `check_drift`, `pull_spec [ref]`, `version get|check|set X.Y.Z`,
`release_changelog --version X.Y.Z`, `changelog_entry X.Y.Z`, `check_pin`. `tooling.sh` fetches the pinned revision
into `.sdk-tooling/` (git-ignored); `SDK_TOOLING_DIR=/path/to/.github/sdk-tooling` points it at a local checkout.

## Pinning (the rule)

Each caller workflow pins **both** the reusable workflow and the tooling to the same full sha:

```yaml
jobs:
  sync:
    uses: FinaticORG/.github/.github/workflows/sdk-spec-sync.yml@<sha>
    with:
      tooling_ref: <sha>          # same sha, always
```

`check_pin.py` (run by every reusable workflow and by the `checks.yml` PR gate) fails when any pin in the repo is not a
full sha or when pins differ. To bump: merge the `.github` change, then in each SDK repo run
`<.github>/sdk-tooling/repin.sh <new-sha>` and open the PR. Never pin `@main`. (The nested `reusable-actionlint/-gitleaks/
-osv/-codeql/-licenses-*` workflows called from `sdk-security.yml` keep their historical `@main` convention.)
Unmerged-branch shas work while the branch exists, but re-pin to the merged sha (use a merge commit or re-pin after a squash).

## `sdk-tooling.json` (per SDK repo root)

```jsonc
{
  "profile": "server",                       // server | client: which curated spec this SDK generates from
  "curate": {                                 // all optional, see curate_spec.py docstring
    "collapse_freeform": true,                //   default true (Python: false)
    "clean_names": true,                      //   groups + methods from sdk-conformance/method-map.json (`orders.list`)
    "unwrap_envelope": true,                  //   2xx schema = envelope `success.data`; the SDK transport unwraps
    "collapse_enum_string_unions": false,     //   .NET: true
    "helper_schemas": ["FDXBrokerOrderGroup"],//   schemas kept for hand-written helpers
    "helper_schemas_all_profiles": false,     //   JS client: true
    "variants": [{ "profile": "client", "from": "oas30", "output": "client.dart.oas30.json",
                   "collapse_scalar_unions": true, "freeform": ["AccountOrderPayload"] }]
  },
  "version": {
    "source":  { "file": "version.go", "pattern": "(?m)^const Version = \"(?P<v>[^\"]+)\"$" },
    "mirrors": [{ "file": "config/openapi-generator.yaml", "pattern": "(?m)^  packageVersion: (?P<v>\\S+)$" }]
  },
  "drift": { "paths": ["src/openapi", "spec/curated"], "pre": ["python3 scripts/generate_fdx_typeddicts.py --check"] }
}
```

A language-specific generator workaround is a `variants` entry here — **never** a fork of `curate_spec.py`. A new
workaround that several SDKs need becomes a new option in `curate_spec.py` (and a test in `tests/`).

## Spec sync (FinaticAPI → SDK)

1. FinaticAPI dispatches `finatic-api-spec-updated` (or a human runs *Spec sync* manually).
2. `sdk-spec-sync.yml` compares the artifact sha256 with `spec/finaticapi-v1.provenance.json`; unchanged → stop.
3. `scripts/tooling.sh pull_spec <sha>` → `scripts/generate.sh` (curate + generator) → toolchain tests.
4. Opens/updates the single `bot/spec-sync` PR against `develop`, runs CI on it and enables auto-merge.
   Older superseded spec-sync PRs are closed with `--delete-branch`. Branch name `bot/spec-sync` is unchanged
   (the old timestamped `bot/sdk-sync-*` branches were a retired scheme and are cleaned up; see below).
5. Needs the existing `FINATIC_API_SPEC_TOKEN` secret (read on `FinaticORG/FinaticAPI`). No new secret anywhere.

> New API operations: a new `operationId` needs a `METHOD_NAMES` entry in `curate_spec.py` (reviewed naming). Until that
> tooling PR is merged and the SDKs are re-pinned, spec-sync fails curation on purpose and the lag alert fires after 24 h.

## Spec-lag alert

`sdk-spec-lag.yml` (caller `spec-lag.yml`, daily 07:15 UTC + manual): compares the pinned artifact hash with the artifact on
FinaticAPI `develop` and the age of the last commit that changed it. Differs **and** older than 24 h → opens (or updates)
one issue labelled `spec-lag` in the SDK repo and fails the run (red scheduled run); in sync again → closes the issue.
Uses only `FINATIC_API_SPEC_TOKEN` (same as spec-sync) and the job's `GITHUB_TOKEN`; skips with a warning when the token is
absent. Note: GitHub runs `schedule` only from the default branch (`main`), so the alert starts once the caller reaches `main`
(the next develop→main promotion). Run it manually from `develop` any time: Actions → *Spec lag* → Run workflow.

## Release system (one for all 11)

Chosen: **prepare-release (version PR before publish) + tag-driven release**, already used by 8 of 11 SDKs. Reasons:
language-neutral (regex version source, no per-ecosystem release tool), `main` always equals what was published (no
publish-then-PR window as in the old Node/Python/JS dispatch workflows), idempotent, no conventional-commit bot to babysit.
release-please would have required a config per ecosystem and still left the Go/Swift/Dart/Kotlin/PHP/Ruby/Java/.NET version
files to custom updaters.

Branch flow, identical everywhere (no `staging` branch for SDKs):

```
feature/* ──PR──▶ develop ──promotion PR (human)──▶ main
                                                    │  Actions → "Prepare release" (version X.Y.Z)
                                                    ▼  opens chore(release): vX.Y.Z → main
                                              merge it, then tag the merge commit:  git tag vX.Y.Z <sha> && git push origin vX.Y.Z
                                                    ▼  release.yml (sdk-release.yml): verify tag + version mirrors + main,
                                                       test, build, GitHub release from CHANGELOG, develop sync PR,
                                                       then the repo's own `publish` job (OIDC trusted publishing / registry)
```

Version is stored **once** (`version.source`); mirrors are listed explicitly in `sdk-tooling.json`, rewritten together by
`version set` and verified on every PR (`checks.yml`) and again at release time. Swift tags have no `v` prefix (SwiftPM);
all others use `vX.Y.Z`. File names matter for trusted publishing: keep `release.yml` (JS client keeps `publish.yml`, which
its npm trusted publisher is bound to — rename both together).

## Versions

See the PR bodies. Node 1.4.1→2.0.0, Python 1.4.1→2.0.0, JS client 1.5.1→2.0.0 (owner-portal client and MT-ingest methods
removed). The 0.4.1 SDKs (Go, Java, .NET, PHP, Ruby, Swift, Kotlin, Dart) → **1.0.0**: the API is v1/GA, these SDKs
already omit the portal client, the wire surface they expose is unchanged, and 0.x signals instability the product no
longer claims; a 0.5.0 would keep the registries on 0.x without a reason. Releases are run by a human: promote `develop`
to `main`, then *Prepare release* with the version above.

## Tests

`python -m pytest sdk-tooling/tests` (CI job `sdk-tooling-tests`). CI also gates coverage: it runs
`coverage run --rcfile=sdk-tooling/.coveragerc -m pytest sdk-tooling/tests`, then `coverage combine` + `coverage report`
(floor `fail_under` in `.coveragerc`, set just under the measured 94%). Scripts that tests run as subprocesses are measured
too (`patch = subprocess`, coverage >= 7.10); raise the floor as tests are added. The per-SDK acceptance test for curation is
`scripts/tooling.sh curate_spec --check`: the committed `spec/curated/*` must be byte-identical to what the pinned tool
produces (enforced on every PR by `checks.yml`).
