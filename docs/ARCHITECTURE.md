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
| `actions/promotion-gate`, `actions/find-staging-build`, `actions/ecs-lane`, `actions/ecr-tag-digest` | Composite actions used by product CI and deploy: skip heavy CI when a promotion PR re-tests an already-green commit; reuse the image built and tested on staging ("build once, promote the same image"); map the deploy lane to its ECS cluster, environment and ECR tags; tag the deployed digest in ECR (lane tag and lifecycle-protected rollback tag, with the one shared `ecr_tag_digest.sh`); their shell is tested offline in `scripts/test_actions.py` and `scripts/test-ecr-tag-digest.sh`. Callers pin them by full commit sha, like the reusable workflows |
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

## Shared SDK facts (single home; SDK repos link here)

Applies to all 11 SDK repos: `FinaticServerSDK-{Node,Python,Go,Java,PHP,Ruby,DotNet}`, `FinaticClientSDK` (JS) and `FinaticClientSDK-{Dart,Swift,Kotlin}`.

**Generated vs handwritten.** Each SDK is OpenAPI-generated client code (never edited by hand) plus a thin handwritten layer: entry class,
transport with retries and typed errors, pagination, exact-decimal handling, order-body rules, Connect URL helpers, realtime and (server SDKs) webhook
verification. Each SDK's own overview lists its files.

**Contract and regeneration.** The contract is the FinaticAPI OpenAPI artifact, pinned in each SDK as `spec/finaticapi-v1.json` with
`spec/finaticapi-v1.provenance.json`. FinaticAPI's `sdk-spec-dispatch.yml` dispatches `finatic-api-spec-updated`; the SDK's
`spec-sync.yml` runs `scripts/generate.sh` and opens one `bot/spec-sync` PR into `develop`. `generate.sh` runs shared `curate_spec.py` (keeps only
operations with `x-sdk-audiences: sdk`, prunes unused schemas, aborts if any credential-accepting route or model survives) into `spec/curated/*.json`,
then OpenAPI Generator `7.18.0` (pinned Docker image). `checks.yml` fails a PR whose committed generated tree differs from a fresh generation
(`scripts/tooling.sh check_drift`). A new API operation needs a method name in `curate_spec.py` first. Manual pull: `scripts/tooling.sh pull_spec [ref]`.

**Auth.** Server SDKs hold the company API key (never in a browser or app) and mint a short-lived one-time token (`getToken`) or start a session
(`startSession`; the session id is sent as `x-session-id`). Requests carry `X-Finatic-SDK` and `X-Finatic-Environment` (`live` or `sandbox`; a `fntc_sandbox_`
key selects sandbox). Client SDKs (JS, Dart, Swift, Kotlin) only ever receive the 90-second one-time token and exchange it for a session. Default base URL
`https://api.finatic.dev`; staging is `https://api-staging.finatic.dev`.

**Webhook signature verification (server SDKs).** v2: header `Finatic-Signature-Timestamp` (Unix seconds of this send attempt) and `Finatic-Signature-V2: v2=<hex>`,
HMAC-SHA256 of `<timestamp>.<raw body>` keyed with the endpoint secret's UTF-8 bytes, constant-time compare, 300 s default replay window measured on the
signed send time. v1 fallback: `Finatic-Signature: sha256=<hex>` over the raw body with no freshness check (dedupe on `eventId`). Pass several secrets to
survive rotation; verify raw bytes before parsing; unknown event types are returned, not rejected. Vectors: `sdk-conformance/webhook-signature.json`.

**Release.** One flow for all (see `sdk-tooling/README.md`): `feature/*` -> `develop` -> promotion PR -> `main`; *Prepare release* opens `chore(release): vX.Y.Z`; tag the
merge commit; the caller's `release.yml` (shared `sdk-release.yml`) verifies, tests, builds, creates the GitHub release from `CHANGELOG.md`, opens a develop sync PR, then publishes.

**Docs ship with the SDK.** The public developer docs live in FinaticWeb (`apps/web/lib/sdks/snippets/`, `sdk-catalog.ts`, `sdk-docs.ts`; the `sdks/*.mdoc` pages and `generated-sdk-object/` are generated from them with `UPDATE_SDK_DOCS=1`). A release that changes a public method, package name, install command, minimum runtime version or webhook verification behavior is not done until a FinaticWeb PR updating those snippets is ready to merge when the new version is published, and the docs must describe the version users get from the registry (not unreleased develop). A breaking major (for example the 2.0 that removes `finatic.v1`) needs the snippet rewrite in the same release train.

| SDK | Registry and mechanism |
|---|---|
| Node `@finatic/server-node`, JS client `@finatic/client` | npm, OIDC trusted publishing (bound to `release.yml`; the JS client to `publish.yml`) |
| Python `finatic-server-python` | PyPI, trusted publishing (`release.yml`) |
| Go | Go module proxy fetches the tag; no credentials |
| Java `dev.finatic:finatic-server`, Kotlin `dev.finatic:finatic-client` | Maven Central via Central Portal; secrets `MAVEN_CENTRAL_USERNAME`, `MAVEN_CENTRAL_PASSWORD`, `MAVEN_GPG_PRIVATE_KEY`, `MAVEN_GPG_PASSPHRASE`; skipped when absent |
| PHP `finatic/server-sdk` | Packagist; `PACKAGIST_USERNAME`, `PACKAGIST_TOKEN` optional, else the Packagist GitHub hook |
| Ruby `finatic_server` | rubygems.org trusted publishing, gated on variable `RUBYGEMS_PUBLISH` |
| .NET `Finatic.Server` | nuget.org trusted publishing, gated on variable `NUGET_USER` |
| Dart `finatic_client` | pub.dev automated publishing, gated on variable `PUB_DEV_PUBLISH` |
| Swift `FinaticClient` | SwiftPM: the plain `X.Y.Z` tag (no `v`) is the release |

## Required checks

Branch protection and required-check lists are org/repo rulesets in GitHub, not files here. The check names come from the workflows
above (`ci`, `security` jobs `actionlint` and `gitleaks`, and per-SDK `checks`). Product CI uses a no-op path for Dependabot so required
checks stay green. Treat GitHub settings as the source of truth.

## Links

- [README](../README.md) (templates and security policy), [sdk-tooling README](../sdk-tooling/README.md), [sdk-conformance README](../sdk-conformance/README.md),
  [CONTRIBUTING](../.github/CONTRIBUTING.md)
