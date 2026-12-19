# sdk-conformance: shared vectors for all 11 SDKs

One set of JSON vectors, consumed by every SDK's own test suite. Where behaviour must be the same in every
language, the expectation lives here once; a language cannot quietly drift.

| File | Covers |
| --- | --- |
| `portal-url.json` | Connect URL building: every option incl. the `asset_types` alias, merge/dedupe, `functional_capabilities`, invalid base URLs |
| `errors.json` | Error normalization: `category`, `code`, `message`, `status`, `field` cascade, `trace_id`, `retryable` |
| `retry.json` | Which requests/statuses retry, `Retry-After` parsing, full-jitter backoff, idempotency-key rules |
| `realtime.json` | Realtime constants, close-code and ticket-failure decisions, reconnect backoff, frame scenarios |

Webhook signature vectors are separate (owned by the webhook signature work).

## Using them in an SDK repo

1. `.github/sdk-tooling/conformance.py sync <test-resource-dir>` copies the files (byte-identical).
2. Each SDK has a small test that loads them and runs them against its public API (see the SDK's `conformance` test).
3. CI runs `conformance.py check <dir>`; the reusable `sdk-checks.yml` does it when the caller passes `conformance_dir`.

After editing a vector run `sdk-tooling/conformance.py manifest`, merge, then re-pin the SDKs (`repin.sh`) and
`sync` again. A vector change that an SDK fails is a real bug in that SDK: fix the SDK, never loosen the vector.
Fields not listed in a case's `expect` are not checked for that case. Compare decoded values, never raw strings
(query order and percent-encoding style are not part of the contract).
