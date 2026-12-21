# FinaticORG shared GitHub config

Canonical Dependabot templates and reusable security workflows for FinaticORG repositories.

Overview of this repo and the shared SDK facts: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Dependabot templates

Copy from `dependabot-templates/` into each repo’s `.github/dependabot.yml`:

| Template | Repos |
| --- | --- |
| `npm.yml` | FinaticWeb, FinaticClientSDK, FinaticServerSDK-Node, FinaticTester |
| `pip.yml` | FinaticAPI, FinaticCore, FinaticBackground, FinaticServerSDK-Python, FinaticMTConnector |
| `finatic-orchestrator.yml` | Finatic |
| `demoapps-multi.yml` | FinaticDemoApps |
| `terraform-infra.yml` | Infra |
| `actions-only.yml` | Database, `.github` |

All templates: weekly schedule, `target-branch: develop`, `open-pull-requests-limit: 2`, assignees/reviewers `founders`, grouped minor/patch.

## SDK tooling (all 11 Finatic SDK repos)

`sdk-tooling/` is the single implementation of spec curation, version handling, drift checks, release
changelogs and the spec-lag alert; `sdk-*.yml` under `.github/workflows/` are the reusable workflows built
on it (spec-sync, prepare-release, release, security, checks, spec-lag). Callers pin the workflow sha and
`tooling_ref` to the same commit. Start at [`sdk-tooling/README.md`](sdk-tooling/README.md).

## Security templates (cost controls)

Copy from `security-templates/` into each repo’s `.github/workflows/security.yml`:

| Template | Repos |
| --- | --- |
| `security-python.yml` | FinaticAPI, FinaticCore, FinaticBackground, FinaticServerSDK-Python, FinaticMTConnector |
| `security-npm.yml` | FinaticWeb, FinaticClientSDK, FinaticServerSDK-Node |
| `security-tester.yml` | FinaticTester |
| `security-orchestrator.yml` | Finatic |
| `security-demoapps.yml` | FinaticDemoApps |
| `security-infra.yml` | Infra |
| `security-actions-only.yml` | Database, `.github` |

**Trigger / job policy (all templates):**

- **PR:** `actionlint` + `gitleaks` only
- **Weekly schedule / `workflow_dispatch` only:** also `osv`, licenses, CodeQL (where configured)
- **No** push triggers on `develop` / `staging` (avoids merge double-runs)
- PR cheap jobs (`actionlint`, `gitleaks`) run for Dependabot; heavy jobs still skip it
- Product CI uses a no-op path for Dependabot so required checks stay green
- `concurrency` cancels superseded runs on the same ref

Reusable workflows pin `@main`. Promote changes: `develop` → `staging` → `main`.

```yaml
jobs:
  actionlint:
    uses: FinaticORG/.github/.github/workflows/reusable-actionlint.yml@main
```
