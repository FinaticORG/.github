# Architecture overview: FinaticORG/.github

Last verified against `develop` on 2026-12-20. This repo has `develop`, `staging` and `main`; the PR targets `develop`.

## Role in Finatic

Finatic is a multi-service broker aggregation platform: **FinaticWeb** (Vercel), **FinaticAPI** (ECS), **FinaticBackground**
(ECS workers), **FinaticCore** (Python library), **Database** (Supabase), plus Infra (Terraform), the SDK repos, the MT connector
and the Tester. This public repo is the organization's shared CI/CD and policy layer. It runs no service. Because it is public,
its reusable workflows can be called from private repos without an Actions access setting.

Note: GitHub treats `/.github/` (workflows, issue templates, `CONTRIBUTING.md`) and the root-level `profile/`,
`PULL_REQUEST_TEMPLATE/` as org-wide defaults. Everything else is consumed by explicit reference or copy.

## Layout

| Path | Purpose |
|---|---|
| `.github/workflows/reusable-*.yml` | Security building blocks: `actionlint`, `gitleaks`, `secret-scan`, `osv`, `codeql`, `licenses-npm`, `licenses-pip` |
| `.github/workflows/sdk-*.yml` | The shared SDK pipeline (reusable): `sdk-checks`, `sdk-spec-sync`, `sdk-spec-lag`, `sdk-prepare-release`, `sdk-release`, `sdk-security` |
| `.github/workflows/ci.yml`, `security.yml` | This repo's own checks: actionlint, `pytest sdk-tooling/tests`, TypeScript check of `sdk-core-ts`; weekly security |
| `actions/promotion-gate`, `actions/find-staging-build` | Composite actions used by product CI: skip heavy CI when a promotion PR re-tests an already-green commit; reuse the image built and tested on staging ("build once, promote the same image") |
| `sdk-tooling/` | The single implementation of SDK plumbing: spec curation, version handling, drift checks, changelog, pin check, spec-lag. See its [README](sdk-tooling/README.md) |
| `sdk-conformance/` | Shared language-neutral test vectors for all SDKs: decimal, errors, portal-url, retry, realtime protocol (AsyncAPI), webhook-signature. `MANIFEST.sha256` pins them |
| `sdk-core-ts/` | Shared TypeScript core (decimal, enum coercion, validation, realtime client) consumed by the two JS SDKs |
| `dependabot-templates/`, `security-templates/` | Canonical `dependabot.yml` and `security.yml` files copied into each repo (npm, pip, actions-only, Terraform, orchestrator, demo apps, tester) |
| `.github/ISSUE_TEMPLATE/`, `PULL_REQUEST_TEMPLATE/` | Task / bug / feature issue forms and bug / feature PR templates |
| `profile/README.md` | Public organization profile page |

## Shared workflows

- **Security policy (all templates)**: on PR run only `actionlint` and `gitleaks`; `osv`, license checks and CodeQL run on the weekly
  schedule or manual dispatch; no push triggers on `develop`/`staging`; Dependabot PRs get the cheap jobs only; concurrency cancels
  superseded runs. Callers reference `reusable-*.yml@main`; promote changes `develop` -> `staging` -> `main`.
- **SDK pipeline**: every SDK repo keeps thin caller workflows (`checks.yml`, `spec-sync.yml`, `spec-lag.yml`, `prepare-release.yml`,
  `release.yml`, `security.yml`) pinned to a full commit sha of this repo, with `tooling_ref` equal to that sha. `check_pin.py` fails
  a PR if pins are not full shas or differ. Bump with `sdk-tooling/repin.sh <sha>`.

## Release automation

SDKs (11 repos; no `staging` branch): `feature/*` -> `develop` -> human promotion PR -> `main`; then *Prepare release* opens
`chore(release): vX.Y.Z`; merging and tagging the merge commit (Swift tags carry no `v`) triggers `sdk-release.yml`: verify tag and version
mirrors, test, build, GitHub release from `CHANGELOG.md`, develop sync PR, then the repo's own `publish` job via registry OIDC trusted
publishing (the caller's workflow file name is bound to the registry, so do not rename `release.yml`). Product repos (Web, API, Background,
Core, Database, Infra) use `feature` -> `develop` -> `staging` -> `main`; the `promotion-gate` and `find-staging-build` actions
make promotion PRs cheap and reuse the staging-tested build.

## Cross-repo dispatch

1. FinaticAPI's `sdk-spec-dispatch.yml` publishes the curated OpenAPI artifact and dispatches `finatic-api-spec-updated`
   (payload: artifact sha256) to each SDK repo.
2. Each SDK's `spec-sync.yml` calls `sdk-spec-sync.yml`: compares the hash with `spec/finaticapi-v1.provenance.json`, pulls the spec,
   regenerates, and opens or updates one `bot/spec-sync` PR into `develop` with auto-merge.
3. `sdk-spec-lag.yml` (daily 07:15 UTC) opens a `spec-lag` issue if an SDK trails the API spec by more than 24 h.

Token names only: `FINATIC_API_SPEC_TOKEN` (read FinaticAPI; used by spec-sync and spec-lag), `FINATIC_SDK_DISPATCH_TOKEN` and
`CROSS_REPO_DISPATCH_TOKEN` (used in product-repo workflows to dispatch), `GH_READ_PACKAGES_TOKEN`, `FINATIC_CORE_READ_SSH_KEY`,
`FINATIC_WEB_OPENAPI_DEPLOY_KEY`, `AWS_GITHUB_ACTIONS_ROLE_ARN` (product repos). The shared SDK workflows otherwise use the job's own `GITHUB_TOKEN`.

## Required checks

Branch protection and required-check lists are org/repo rulesets in GitHub, not files here. The check names come from the workflows
above (`ci`, `security` jobs `actionlint` and `gitleaks`, and per-SDK `checks`). Product CI uses a no-op path for Dependabot so required
checks stay green. Treat GitHub settings as the source of truth.

## Links

- [README](../README.md), [sdk-tooling README](../sdk-tooling/README.md), [sdk-conformance README](../sdk-conformance/README.md),
  [CONTRIBUTING](../.github/CONTRIBUTING.md)

## Superseded

None found. (The README correctly lists the templates; the older "SDK tooling (all 11 repos)" text matches the code.)
