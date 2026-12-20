# Finatic realtime protocol

The one written specification of the realtime stream that every SDK realtime client implements. It replaces
"read the TypeScript client". Four artifacts, one meaning:

| Artifact | Role |
| --- | --- |
| `realtime-protocol.md` (this file) | Normative. Frames, auth, subscribe, heartbeat, reconnect, resume, dedupe, and what a client must do on every close code. |
| `realtime.asyncapi.yaml` | The frames as AsyncAPI 3.0 + JSON Schema (machine-readable; validated with `asyncapi validate`). |
| `realtime.json` | Constants and decision tables (close codes, ticket failures, backoff) every client's unit tests check. |
| `realtime_sim.py` + `realtime-sim.json` | Executable form: a scripted server speaking the real protocol, and the scenarios every client runs against it in CI. |

Where this file and the server disagree, the server (`FinaticBackground` `src/realtime/connection.py`) wins and
this file is a bug. Words MUST / SHOULD / MAY are used as in RFC 2119.

## 1. Transport and frames

- WebSocket text frames, one JSON object per frame, UTF-8, camelCase fields. The server sends no binary frames and
  closes a connection that sends one (4400).
- The client MUST NOT send a frame over `maxMessageBytes` (4096), and MUST NOT send more than
  `ready.limits.maxMessagesPerSecond` frames (10 when `ready` carries no limit) in any one-second window; the server
  answers an excess frame with `error: rate_limited` and drops it (so a dropped `subscribe` or `resume` is lost).
  **Pacing:** every client frame (`subscribe`, `unsubscribe`, `ping`, `resume`) goes through one in-order queue; a
  frame is sent at once when the last `limit` sends are more than 1 second (plus a 50 ms margin) old, else it waits.
  The history is per socket and is dropped with the socket. A burst such as "resubscribe 12 subscriptions, then
  resume" therefore takes about 1.3 s instead of losing frames.
- A client MUST ignore any frame it cannot parse and any `type` it does not know (new frame types are additive).
  It MUST also ignore **whole** a known frame that is malformed (section 8); a malformed frame never throws out of
  the client, never moves the resume position and never produces an error callback.

### Server to client

| `type` | Fields | Client action |
| --- | --- | --- |
| `ready` | `heartbeatSeconds`, `latestSequence`, `connectionId`, `environment`, `accountIds`, `limits` | section 4 |
| `event` | `sequence`, `subscriptionId`, `event` | deliver (section 6) |
| `pong` | `requestId?` | reset the missed-pong counter |
| `ack` | `requestId?`, `subscriptionId` | ignore |
| `resumed` | `replayed`, `latestSequence` | ignore |
| `resume_gap` | `fromSequence`, `earliestSequence` (**integer or `null`**: SDK types are nullable), `latestSequence`, `action: "refresh_via_rest"` | section 5 |
| `error` | `code`, `message`, `requestId?` | section 7 |

### Client to server

| `type` | Fields | When |
| --- | --- | --- |
| `auth` | `ticket` | first frame after connect, section 2 |
| `subscribe` | `requestId`, `subscriptionId`, `eventTypes?`, `accountIds?` | section 3 |
| `unsubscribe` | `subscriptionId` | one of several subscriptions ends while the socket is open |
| `ping` | | section 4 |
| `resume` | `fromSequence` | section 5 |

## 2. Authentication: the one-time ticket

1. The app's session calls `POST /api/v1/realtime/ticket` (SDK: `createRealtimeTicket` / `create_realtime_ticket`).
   The response is `{ticket, url, expiresAt}`; the ticket is valid for 30 seconds and for **one** connection.
2. The client opens `url` (no ticket in it) and sends the ticket as its first frame, `{"type": "auth", "ticket":
   "<ticket>"}`, so the ticket never reaches a proxy or access log. The older `ticket` query parameter
   (`url + (url contains "?" ? "&" : "?") + "ticket=" + percentEncode(ticket)`) is still accepted by the server and the
   simulator for one release; new client code sends the first frame.
3. A client MUST request a **new ticket for every connection attempt** (first connect and every reconnect). A
   reused ticket is closed with 4401.
4. The server accepts the WebSocket first and then closes with a code, so a client always sees the close code.
5. The ticket may be long (signed JWTs are ~1 KB; the simulator tests 3000 characters) and contain characters that
   need escaping. In the first frame it is a JSON string, sent exactly as issued. A client that still uses the query
   parameter must percent-encode every byte outside the unreserved set (`encodeURIComponent` / `quote(safe="")`
   semantics, UTF-8), never leaving `+`, `&`, `#`, `?`, `=` or a space raw.
6. Ticket request failures: HTTP 400, 401, 403, 404, 422 are fatal (status `error`, no retry). Everything else
   (429, 5xx, network errors) is transient: back off (section 5) and ask again.

The `auth` frame is the only authentication sent on the socket.

## 3. Subscribe

- One shared socket per client instance. It opens when the first subscription is made and closes (code 1000) when
  the last one is removed. The client's status is `idle` until then.
- Subscription ids are chosen by the client: `s1`, `s2`, ... in creation order, per client instance (1 to 64
  characters; the id is also sent as `requestId`).
- `events` -> `eventTypes` and `accounts` -> `accountIds`; an omitted filter is **left out of the frame** (not empty).
- A subscription made while the socket is open is sent at once. Subscriptions made earlier are all sent right after
  `ready`, in creation order, on every connection (a reconnect re-subscribes everything).
- Removing one of several subscriptions sends `unsubscribe`. Removing the last one closes the socket with 1000
  instead.
- The server limits a connection to 20 subscriptions, and delivers each event to the **first** matching
  subscription only.

## 4. Ready and heartbeat

- On `ready` the client: (a) sends every `subscribe`; (b) if it has no position yet, sets its position to
  `latestSequence`, otherwise sends `resume` (section 5); (c) starts the heartbeat; (d) reports status `open`
  and resets the reconnect attempt counter to 0. The first connection never sends `resume`.
- Heartbeat: every `heartbeatSeconds` (production 30; fractions are legal; default 30 if absent) the client sends
  `ping` and counts it as pending. A `pong` clears the pending count. If, at a tick, 2 pings are already pending
  (`max_missed_pongs`), the client drops the socket (close 1000 from the client side) and reconnects with backoff
  instead of sending a third. The timer stops whenever the socket closes.

## 5. Reconnect and resume

Close handling (`realtime.json` `close_codes` is the table; these are the rules):

| Server close | Client |
| --- | --- |
| 1000 | status `closed`; no reconnect |
| 4400 (malformed message), 4403 (no granted account left) | status `error` with that code; no reconnect |
| 4401 (ticket invalid or reused), 4410 (session expired) | reconnect **now** with a new ticket, if this is the first attempt (attempt 0); otherwise backoff |
| anything else (1001, 1006 no close frame, 1011, 4429 cap, 4503 slow consumer, ...) | reconnect with backoff |

- Backoff: attempt `n` (0 first) waits `random() * min(30000, 500 * 2^n)` ms (full jitter; `realtime.json`
  `backoff_ceiling_ms`). The counter resets on `ready`, and on a fatal error. "Reconnect now" (4401/4410 at attempt
  0) waits 0 ms: the simulator measures the gap between the end of one socket and the next accept and asserts an
  upper bound (250 ms for reconnect-now; 800 ms for the first backoff). The jitter's lower bound is random and is
  not asserted.
- Status during a reconnect is `reconnecting`; the first connection is `connecting`.
- **Position.** The client keeps `lastSequence`: set from the first `ready.latestSequence`, raised to the highest
  `event.sequence` it sees (even for events it does not deliver, e.g. an unknown subscription id), and raised to
  `resume_gap.latestSequence`. It is cleared only when the client closes itself.
- **Resume.** After a reconnect `ready`, after the subscribes, send `{"type":"resume","fromSequence":lastSequence}`.
  Once per connection. The server replays `sequence > fromSequence`, then `resumed`; replayed events may repeat
  events already delivered, so dedupe (section 6) applies.
- **Gap.** If the server cannot replay everything it sends `resume_gap`. The client emits one gap callback
  `{action: "refresh_via_rest", fromSequence, earliestSequence, latestSequence}` (`earliestSequence` is `null` when
  nothing is buffered) and moves its position to `latestSequence`. The app reloads state through REST; live
  delivery continues.

## 6. Delivery and dedupe

Delivery is at-least-once. The client delivers an `event` frame to the handler of the subscription named by
`subscriptionId` (a frame for an unknown subscription is not delivered). It keeps the last 1000 `subscriptionId +
eventId` keys, oldest evicted first (`dedupe_capacity`); a key already in the window is not delivered again. The
same `eventId` on two subscriptions is delivered to both. A handler that throws is reported through the error
callback (`handler_error`) and does not stop the stream. The dedupe window is cleared only when the client closes
itself.

## 7. Error frames

`error` frames are reported through the error callback with `code`, `message` and, when present, the
`subscriptionId` it refers to (the frame's `requestId` when that is one of the client's subscription ids). The
codes are `invalid_subscription`, `subscription_limit`, `rate_limited`, `unknown_message`, `resume_already_used`,
`invalid_resume`; new codes may appear and are reported the same way. Only `invalid_subscription` for a known
subscription changes state: that subscription is removed (it would be rejected again on every reconnect), which
closes the socket if it was the last one. An error frame never closes the socket by itself.

## 8. Validity of a received frame

Accepted only if: `event` has integer `sequence` >= 0, string `subscriptionId`, object `event`; `resume_gap` has
integer `fromSequence` and `latestSequence`, and `earliestSequence` is an integer or `null`. Booleans are not
integers. Anything else is ignored whole.

## 9. Conformance

Every realtime client runs `realtime-sim.json` against `realtime_sim.py` (a real WebSocket server on localhost)
in its own CI. The scenario list is the checklist of section 1-8; each scenario's `why` says which rule it
pins. Clients also keep their fast fake-socket unit tests (`realtime.json` decision tables).

Run the simulator by hand:

```
python3 realtime_sim.py           # prints {"port": N}
curl -s -XPOST localhost:N/scenarios/<id>/ticket
curl -s localhost:N/scenarios/<id>/report
```

### Harness contract (what a client's test must do)

For each scenario: build the client with a ticket callback that POSTs `/scenarios/<id>/ticket` and, on a non-200
status, fails with an error that carries the HTTP status; run `client.steps` (`subscribe`, `unsubscribe`,
`sleep_ms`, `await`); then check `GET /scenarios/<id>/report` is `ok` and compare `expect`. The JS/TS client, the
Node server SDK and the Python server SDK harnesses are the reference implementations. A language without
Python 3 in CI can spawn the simulator from the vendored copy; there are no third-party dependencies.

## 10. Generating clients from this spec: is it worth it?

Not now. The frame types are seven short objects; a generator would save little. The cost of the ten clients is
the **behaviour** (reconnect, resume, dedupe, heartbeat), which AsyncAPI cannot express, and no AsyncAPI tool
generates that state machine in all ten languages. The simulator already turns the behaviour into a shared test,
which is what removes the drift. Revisit if the frame set grows past ~15 types, or if one language needs a
generated type layer; the YAML in this folder is the input for it. If ten hand-written state machines keep
hurting, the better step is one reference implementation of the machine bound into each language, not generated
types.
