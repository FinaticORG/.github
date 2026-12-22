# Contributing (Issue Hygiene)

Use the shared GitHub Issue Forms for all repositories unless a repository has an explicit override.

## Required planning fields

- Problem / Why
- Scope and Out of Scope
- Priority (`P0`-`P3`)
- Size (`XS/S/M/L/XL`)
- Estimate (days)
- Acceptance Criteria
- Dependencies / Blockers
- Verification Plan

## Size standard

- `XS`: < 1 day
- `S`: 1-2 days
- `M`: 3-4 days
- `L`: 5-6 days
- `XL`: 7+ days
# Contributing (Issue Hygiene)

Use GitHub Issue Forms for all new work so planning stays consistent across repositories.

## Which template to use

- **Bug**: broken behavior, regressions, production defects
- **Task**: implementation/refactor/cleanup/operations work
- **Feature**: net-new product capability or enhancement

## Required planning fields

Every issue should include:

- Problem / Why
- Scope and Out of Scope
- Priority (`P0`-`P3`)
- Size (`XS/S/M/L/XL`)
- Estimate (days)
- Acceptance Criteria (checkboxes)
- Dependencies / Blockers
- Verification Plan

## Sizing standard

- `XS`: < 1 day
- `S`: 1-2 days
- `M`: 3-4 days
- `L`: 5-6 days
- `XL`: 7+ days

## Status flow (project board)

`Freezer` -> `Backlog` -> `Ready` -> `In Progress` -> `In Review` -> `Complete`

## Linking related work

- Add a **Related Issues** section with direct links to dependent/coupled tasks.
- Add a **Subtasks** checklist for child tasks when work can be split.
- Keep relationships current as issues move across statuses.

## How we work here

- **Docs:** `README.md` covers the Dependabot and security templates; `docs/ARCHITECTURE.md` is the overview of this repo and the single home of the shared SDK facts (generation, auth, webhook verification, release); `sdk-tooling/README.md` owns the SDK tooling details; `sdk-conformance/README.md` owns the cross-language test vectors.
- **Cross-repo truths** (service ownership, credentials, flags) are in the cross-repo sources-of-truth map (workspace file `knowledgebase/arch-review/SOURCES_OF_TRUTH.md`, not in this repo). The consolidated service-to-service credential table lives in the Infra repo only.
- **Reuse, do not rewrite:** SDK plumbing goes into `sdk-tooling/` (never fork `curate_spec.py` in an SDK repo; add an option plus a test), shared TypeScript helpers into `sdk-core-ts/`, language-neutral test data into `sdk-conformance/`, security jobs into `reusable-*.yml`, and promotion and deploy logic into `actions/promotion-gate`, `actions/find-staging-build`, `actions/ecs-lane` and `actions/protect-ecr-image`.
- **Docs rule:** a PR that changes behavior, config or flags, endpoints, schemas or service-to-service auth updates the matching doc in the same PR.
