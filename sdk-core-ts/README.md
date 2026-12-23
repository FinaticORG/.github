# sdk-core-ts: code shared by the two TypeScript SDKs

`@finatic/server-node` and `@finatic/client` each carried the same utility files. They now come from here, once.

| File | What |
| --- | --- |
| `src/request-id.ts` | `generateRequestId()` (UUID v4) |
| `src/enum-coercion.ts` | case-insensitive enum value coercion |
| `src/plain-object.ts` | class instances to plain objects |
| `src/response-utils.ts` | unwrap an axios response |
| `src/validation.ts` | zod `validateParamsWith(schema, params, config, createError)`, `numberSchema`, `stringSchema` |
| `src/decimal.ts` | lossless decimals (COV15-04): `parseJsonLossless`, `stringifyJsonLossless`, `canonicalDecimal`, `isDecimalField`, `DecimalString` |
| `src/realtime/types.ts` | realtime status/error/ticket/socket types; the event-carrying ones are generic (`...Of<TEvent>`) |
| `src/realtime/client.ts` | `RealtimeClientCore<TEvent, TEventType>`: the WebSocket client (reconnect, resume, dedupe, pacing) |

## How an SDK consumes it

The package is **not published** (publishing to npm is a release decision, not part of the move). Each SDK keeps a
byte-identical copy in `src/core/` (`core_ts.py` copies `src/*.ts` except `index.ts`, plus one level of subdirectory,
here `src/realtime/`) and re-exports it from its own files, so its public API is unchanged:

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

## Thin per-SDK adapters (what stays in each SDK)

What differs between the SDKs is injected, never branched on inside the core, and each SDK keeps its old surface:

| Module | Core | SDK adapter (stays in the SDK) |
| --- | --- | --- |
| validation | `validateParamsWith(..., createError)`, schema helpers | `src/utils/validation.ts`: `validateParams(schema, params, config?: SdkConfig)` passes `(m) => new ValidationError(m)` (each SDK's own class) and re-exports `numberSchema`/`stringSchema` |
| realtime types | generic types, `RealtimeError`, socket/ticket types | `src/realtime/types.ts`: binds `RealtimeEvent` / `RealtimeEventType` to the SDK's generated `FDXWebhookPayload` and re-exports the rest |
| realtime client | `RealtimeClientCore` with `RealtimeClientHooks { ticketFailureStatus, noWebSocketMessage }` | `src/realtime/client.ts`: `class RealtimeClient extends RealtimeClientCore`. A second protocol on the same socket uses the `protected` extension points (`hasExtraDemand`, `onReadyFrame`, `onOtherFrame`, `onErrorFrame`, `onDisconnect`, `sendFrame`, `ensureConnected`, `releaseIfIdle`); the client SDK's market data is built on them. Client SDK: status from `FinaticError`/axios, message `No WebSocket implementation available`, `close()` stays non-public. Node SDK: status from `error.status ?? error.response.status`, the Node 22+/`ws` message, public `status` getter and public `close()` (which also drops every subscription) |

`src/realtime/index.ts` is identical in both SDKs but re-exports the adapters' names, so it stays in the SDK.

## What stays in the SDKs, and why (decided: SDK-CL14 is done with these left per SDK)

Decision (2026-12-20): `logger` and `error-handling` are platform-specific, not duplicates, and stay per SDK. That part of SDK-CL14 is closed for that reason. Unifying them would change behaviour or the public API of one SDK:

- **`utils/logger.ts`.** Not near-identical: the Client SDK logger is a browser-safe `console` logger (reads `MODE`/`PROD`/`NODE_ENV`
  through `globalThis`, emits its own pino-shaped JSON when `structuredLogging` is on, no dependencies). The Node logger is a
  `pino` logger (optional `pino-pretty` transport in development, `process.env`). Only the `Logger`/`LogLevel` declarations
  and the `getLogger(config?)` signature match. One implementation would either bundle pino into the browser SDK or drop pino
  (and its output format and level handling) from the Node SDK, both observable changes. The shared types alone are a handful
  of lines and would only change the module path in the exported declarations, so they were not worth a core file.
- **`utils/error-handling.ts`.** The Client SDK's `FinaticError` extends axios' `AxiosError` (so `err instanceof AxiosError`,
  `axios.isAxiosError(err)`, `err.response`, `err.config` keep working), has `field`/`category`/`traceId`/`details`/`retryAfter`
  /`retryable`, `ParsedFinaticError.field/category`, `normalizeCategory`, `toFinaticError`, and `handleError` applies category
  and trace-id defaults. The Node SDK's `FinaticError` extends `Error` with only `statusCode`/`requestId`/`originalError`/`finatic`,
  its `handleError` has no defaults, and `FinaticApiError` lives in `helpers/errors`. Moving the Client version into Node would
  make Node errors axios errors and change every `handleError` result; moving the Node version would delete public Client API.
  The injected-class route does not help: the error classes *are* the public surface that differs. If the two SDKs ever agree on one
  error model, move it then (the realtime and validation adapters already take the error type by injection).

## Tests

The core has no test runner of its own (`npm run check` is `tsc`, plus `sdk-tooling/tests/test_core_ts.py` for the sync tool).
Behaviour is pinned in each SDK, next to the adapter that binds it: `tests/unit/validation-pin.test.ts`,
`tests/unit/realtime-pin.test.ts` (the per-SDK differences), and the existing `realtime*.test.ts` / protocol-simulator suites.

## Plan: publish `@finatic/sdk-core` and replace the vendored copy (follow-up, not started)

1. **Decide the home.** A new repo `FinaticORG/FinaticSDKCore-TS` (or `packages/core` in an npm workspace in one SDK repo). Move `sdk-core-ts/` there with its history; keep `sdk-tooling/core_ts.py` until step 5.
2. **Package.** `package.json` (remove `private`), dual ESM/CJS build with `.d.ts` (rollup like the SDKs), `exports` map, `sideEffects: false`, peer-free (only `zod` as a dependency, it is the only import), `engines` same as the SDKs. Version 1.0.0 with the same release tooling (`sdk-tooling` version/changelog).
3. **First publish** is a release decision for the owner (npm org `@finatic`, provenance via trusted publishing from the repo's release workflow). Do not publish from a laptop.
4. **Consume it.** In each SDK add the dependency and bundle it: `@finatic/sdk-core` goes in `devDependencies` and rollup's `external` list excludes it, so it is inlined and installs/`dist` stay self-contained (the d.ts bundler must inline it too, or declare it a real `dependency`: decide once, test with `test:package-types` / `test:imports`).
5. **Replace the copy.** Change the imports from `src/core/...` to `@finatic/sdk-core`, delete `src/core/`, drop `core_ts_dir` from `checks.yml`, then delete `core_ts.py`, its tests and the `sdk-checks.yml` input. The adapters (`utils/validation.ts`, `realtime/client.ts`, `realtime/types.ts`) stay.
6. **Prove it.** Export-surface dump (public members, normalised paths) identical before/after, both SDKs' tests, lint, build and consumer checks green; pin tests (`validation-pin`, `realtime-pin`) unchanged.
7. **Release order afterwards:** core first, then both SDKs pin the exact core version (no ranges) and release together.

## Not done on purpose

- `core_ts.py` has no npm package behind it yet (see "Why a copy"). When `@finatic/sdk-core` is published, `src/core/` becomes the dependency.
