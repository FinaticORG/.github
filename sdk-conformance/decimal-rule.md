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
5. Never lossy-convert for convenience (`double`, `float64`, `Number`, `num`, `Float`). If a language forces it
   for a helper, name the helper `...AsDouble` and do not use it on the wire.
6. This is a public type change in every SDK: mark it BREAKING in the CHANGELOG.

## Testing

Every SDK loads `decimal.json` and, for each `parse` case, decodes `json` through its real decode path (REST model
where the field exists, plus webhook and realtime event decode) and compares `expect`; for each `serialize` case
it builds a request body from the decimal and checks the wire text. A vector an SDK fails is a bug in the SDK.
