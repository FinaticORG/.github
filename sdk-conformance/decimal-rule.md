# The decimal rule (COV15-04)

Specification, not vendored. The vectors are `decimal.json`.

**Money, price, quantity, balance, fee and rate values never pass through a binary float** (IEEE-754 double), in any
SDK, in either direction: reading an API response, webhook or realtime event, and writing an order body.

A balance of `0.1000000000000000055511`, a price of `12345678901234567.89`, or an 18-decimal crypto quantity is more
precise than a double (about 15-17 significant digits). A double rounds it silently on parse, and balances are sums.
`0.1 + 0.2` built as a double is sent as `0.30000000000000004`.

## The type per language

| SDK | Type for decimal fields | How the raw text is kept |
| --- | --- | --- |
| Python | `decimal.Decimal` | `json.loads(..., parse_float=Decimal)`; pydantic fields `Decimal` |
| Java, Kotlin | `java.math.BigDecimal` | Jackson `USE_BIG_DECIMAL_FOR_FLOATS`; Moshi `BigDecimal` adapter |
| .NET | `decimal` | System.Text.Json reads `decimal` natively |
| Swift | `Decimal` | decode through `Decimal`, not `Double`; `JSONValue` has a decimal case |
| Go | a decimal string type (`json.Number` or a `Decimal` string wrapper); never `float64` | `json.Decoder.UseNumber()`; generator `number: string`-style type mapping |
| Ruby | `BigDecimal` | `JSON.parse(..., decimal_class: BigDecimal)` |
| PHP | `string` (the exact digits) | `json_decode` with `JSON_BIGINT_AS_STRING` plus raw-text extraction for fractional numbers; `bcmath` for arithmetic |
| Node / TypeScript | decimal string field (`string`), never `number` | parse the raw text (`JSON.parse` reviver with `context.source`, or a tokenizer fallback) and keep the digits as a string |
| Dart | decimal string field (`String`) | parse the raw text; never `jsonDecode` a money number into `num`/`double` |

Where a language already has a typed decimal REST model (.NET `decimal`, Java/Kotlin `BigDecimal`) only the untyped
paths (webhook and realtime event maps, `JSONValue`, untyped rows) change.

## Rules

1. Which fields: every field the API spec types as a decimal amount (`quantity`, `price`, `limitPrice`, `stopPrice`,
   `balance`, `commission`, `fee*`, `*Amount`, `*Value`, `rate`, ...). Counts, sequences and timestamps stay integers.
2. Parsing accepts both a JSON number and a JSON string for the same field; the digits are kept either way.
3. Equality is by decimal value (`1.50` equals `1.5`). Scale is not part of the contract.
4. Writing: build the body from the decimal type; emit its exact digits as a JSON number (or a string where the
   endpoint takes one). Examples and READMEs show prices as decimals/strings, never `0.1 + 0.2`.
5. Floats are accepted on input, for compatibility, and converted by the rule below. Order inputs accept the
   language's decimal type, a decimal string, or a native float/double. Nothing else lossy is allowed: no
   response field is typed as a float, and a float is never put on the wire through the language's default float
   serialization. A helper that returns a double for convenience is named `...AsDouble` and is never used on the wire.
6. A public type change (response field number -> decimal type) is BREAKING: say so in that SDK's CHANGELOG.
   Accepting a float on input is compatible and is not marked as breaking.

## Floats (input compatibility)

Every SDK handles a native float/double the same way, so callers that already pass `0.1` keep working:

- A float is converted with its **shortest round-trip representation**, the fewest digits that parse back to the
  same double (`0.1` -> `0.1`; `0.1 + 0.2` -> `0.30000000000000004`). Never its binary expansion
  (`0.1000000000000000055511...`), and never a fixed precision such as `%.2f`.
- The digits are written in plain positional notation: no exponent (`1e-7` -> `0.0000001`, `1e21` ->
  `1000000000000000000000`) and no trailing `.0` (`5.0` -> `5`, `-0.0` -> `0`).
- The result is sent as an exact JSON number literal, like a decimal value (or as a string where the endpoint takes one).
- `NaN` and `Infinity` are rejected with the SDK's validation error and never sent.
- Shortest digits per language: Python `repr(float)` into `Decimal`; Java/Kotlin `BigDecimal(Double.toString(d))`
  (never `new BigDecimal(double)`); .NET `decimal.Parse(d.ToString("R"))`; Swift `Decimal(string: "\(d)")` (never
  `Decimal(d)`); Go `strconv.FormatFloat(f, 'f', -1, 64)`; Ruby `BigDecimal(f.to_s)`; PHP `json_encode`/`var_export`
  under `serialize_precision = -1`; Node `String(n)` expanded to positional notation; Dart `n.toString()` expanded.
- Response fields never use floats; this applies to order and other request inputs.

## Shared field list

The decimal field names live once, in `decimal.json` `fields`. `sdk-core-ts/src/decimal.ts` carries a block generated
from it (`sdk-tooling/decimal_fields.py sync`; CI runs `check`); other SDKs read the vendored `decimal.json`.
Adding a name means editing `decimal.json` and running the sync.

## Testing

Every SDK loads `decimal.json` and, for each `parse` case, decodes `json` through its real decode path (REST model
where the field exists, plus webhook and realtime event decode) and compares `expect`; for each `serialize` case
it builds a request body from the decimal and checks the wire text. For each `serialize_float` case it passes the
native double that `double` parses to and checks the same wire text; each `serialize_float_reject` value must be refused. A vector an SDK fails is a bug in the SDK.
