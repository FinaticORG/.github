# sdk-core-ts: code shared by the two TypeScript SDKs

`@finatic/server-node` and `@finatic/client` each carried the same utility files. They now come from here, once.

| File | What |
| --- | --- |
| `src/request-id.ts` | `generateRequestId()` (UUID v4) |
| `src/enum-coercion.ts` | case-insensitive enum value coercion |
| `src/plain-object.ts` | class instances to plain objects |
| `src/response-utils.ts` | unwrap an axios response |

## How an SDK consumes it

The package is **not published** (publishing to npm is a release decision, not part of the move). Each SDK keeps a
byte-identical copy in `src/core/` and re-exports it from `src/utils/index.ts`, so its public API is unchanged:

```
python3 .github/sdk-tooling/core_ts.py sync  src/core    # copy sdk-core-ts/src/*.ts (not index.ts)
python3 .github/sdk-tooling/core_ts.py check src/core    # CI: fails on any difference
```

`sdk-checks.yml` runs the check when the caller passes `core_ts_dir: src/core`. Edit the file here, run `sync` in
both SDKs, release both. Never edit `src/core/*` in an SDK.

## Why a copy and not an npm dependency

An npm dependency needs the package published first, and each SDK's `dist` must stay self-contained. When
`@finatic/sdk-core` is published (and bundled into each SDK by rollup, so installs do not change), replace
`src/core/` with the dependency and delete `core_ts.py`; nothing else changes because the SDKs import through
`src/core/index.ts` paths only.

## What is not here yet, and why

`validation.ts` imports each SDK's own `config` and `error-handling`; `logger.ts`, `error-handling.ts` and
`realtime/client.ts` are near-identical but differ (HTTP client coupling, `status` accessor, ticket error
handling). They move once those differences are reconciled; moving them as they are would change behaviour.
