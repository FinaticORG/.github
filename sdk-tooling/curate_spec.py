#!/usr/bin/env python3
"""Curate the pinned FinaticAPI artifact into per-audience SDK specs.

ONE implementation for all 11 Finatic SDKs (FinaticORG/.github sdk-tooling/).
Per-language differences live in the SDK's own ``sdk-tooling.json`` (key
``curate``), never in a forked copy of this file.

Run from the SDK repo root (``scripts/tooling.sh curate_spec [--check]``):

  inputs   spec/finaticapi-v1.json + spec/finaticapi-v1.provenance.json
  outputs  spec/curated/<profile>.json, <profile>.oas30.json and any
           ``curate.variants`` declared in sdk-tooling.json

Profiles:
  server  - partner backend SDKs. Company API key operations (session init /
            sessions) plus session-scoped account data.
  client  - device/browser SDKs. Same session-scoped surface, but every
            operation that needs the company API key is removed, so no key can
            ever be wired into a client binary.

Rules (identical everywhere):
  * input artifact must match spec/finaticapi-v1.provenance.json sha256
  * MCP bootstrap/link surface is forbidden (/api/v1/session/mcp*, mcpbootstrap,
    linkusertomcpsession) and fails the run if it survives curation
  * keep only operations whose x-sdk-audiences contains "sdk"
  * drop x-finatic-internal, owner-portal (owner JWT), portal (hosted UI),
    mcp, telemetry, core and mt-connectors operations
  * drop header parameters that duplicate a security scheme (x-api-key,
    x-session-id) so generated methods do not take the secret as an argument
  * prune components.schemas to the transitive closure of kept operations
  * credential guard: no broker-login route/model/property may survive

sdk-tooling.json ``curate`` keys (all optional):
  clean_names                 bool, default false. Rename every operation to its method in
                              sdk-conformance/method-map.json and retag it with its group
                              (`orders` + `list`), so generators emit `OrdersApi.list`. The map is the
                              one source for the call shape in every SDK; `x-finatic-operation-id` keeps
                              the API's id. Also names every request body `body`, and moves the required
                              Idempotency-Key header out of the positional arguments (see
                              `idempotency_key_mode`; the operation gets `x-finatic-options-required`).
  idempotency_key_mode        "optional" (default) | "required-flag". With clean_names: how the required
                              Idempotency-Key leaves the positional list (see clean_operation).
                              Call shape: required path ids in path order, other required params, the
                              required body, then options (query params, idempotency key, paging).
  unwrap_envelope             bool, default false. The 2xx response schema becomes the envelope's
                              `success.data` schema (list operations get `x-finatic-paged: true`);
                              the SDK transport unwraps the wire envelope and throws on `error`.
  collapse_freeform           bool, default true. anyOf/oneOf [free-form, X] -> free-form.
  collapse_enum_string_unions bool, default false. [string enum, string] -> string.
  helper_schemas              extra schema names kept for the hand-written helper layer.
  helper_schemas_all_profiles bool, default false. Keep helper schemas in the client
                              profile too (default: server profile only).
  variants                    list of language-specific copies of the curated spec:
    {"profile": "client", "from": "oas30" | "oas31", "output": "client.dart.oas30.json",
     "collapse_scalar_unions": false,    # enum|string|number unions -> string
     "header_arrays_to_string": false,   # array-typed header params -> string
     "freeform": ["AccountOrderPayload"],# typed models turned into free-form maps
     "freeform_mode": "replace" | "inline"}  # inline: $refs become inline maps, schema removed
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path.cwd()
ARTIFACT = ROOT / "spec/finaticapi-v1.json"
PROVENANCE = ROOT / "spec/finaticapi-v1.provenance.json"
OUT = ROOT / "spec/curated"
CONFIG_FILE = "sdk-tooling.json"
CFG: dict = {}  # the "curate" section of sdk-tooling.json (set in main)

FORBIDDEN_PATH_PREFIX = "/api/v1/session/mcp"
FORBIDDEN_MARKERS = (b"mcpbootstrap", b"linkusertomcpsession")
EXCLUDED_TAGS = {"owner-portal", "portal", "mcp", "telemetry", "core", "mt-connectors"}
# Partner-backend concerns that never belong in a device binary.
CLIENT_EXCLUDED_TAGS = {"webhooks", "user-lifecycle"}
# Idiomatic, stable method names for every curated operation. A new SDK
# operation without an entry fails curation, so naming is a reviewed decision.
# (Long-term: FinaticAPI should own these via x-sdk-method-name.)
METHOD_NAMES = {
    "finaticV1GetAccountGrants": "listAccountGrants",
    "finaticV1PostAccountGrantsBatchRevoke": "batchRevokeAccountGrants",
    "finaticV1GetAccountGrantsGrantId": "getAccountGrant",
    "finaticV1PatchAccountGrantsGrantId": "updateAccountGrant",
    "finaticV1PostAccountGrantsGrantIdRevoke": "revokeAccountGrant",
    "finaticV1GetAccounts": "listAccounts",
    "finaticV1GetAccountsAccountId": "getAccount",
    "finaticV1GetAccountsAccountIdBalances": "listBalances",
    "finaticV1GetAccountsAccountIdOrderSchemas": "getOrderSchemas",
    "finaticV1GetAccountsAccountIdOrders": "listOrders",
    "finaticV1PostAccountsAccountIdOrders": "placeOrder",
    "finaticV1DeleteAccountsAccountIdOrdersOrderId": "cancelOrder",
    "finaticV1GetAccountsAccountIdOrdersOrderId": "getOrder",
    "finaticV1PatchAccountsAccountIdOrdersOrderId": "modifyOrder",
    "finaticV1GetAccountsAccountIdOrdersOrderIdEvents": "listOrderEvents",
    "finaticV1GetAccountsAccountIdOrdersOrderIdFills": "listOrderFills",
    "finaticV1GetAccountsAccountIdPositions": "listPositions",
    "finaticV1PostAccountsAccountIdPositionsPositionIdExercise": "exercisePosition",
    "finaticV1PostAccountsAccountIdPositionsPositionIdDoNotExercise": "doNotExercisePosition",
    "finaticV1GetAccountsAccountIdRiskStatus": "getRiskStatus",
    "finaticV1GetAccountsAccountIdTransactions": "listTransactions",
    "finaticV1GetAccountsAllocation": "getAllocation",
    "finaticV1GetAccountsHistory": "getValueHistory",
    "finaticV1GetAccountsRealizedPnl": "getRealizedPnl",
    "finaticV1GetAccountsAccountIdAnalyticsBehavior": "getAccountBehaviorAnalytics",
    "finaticV1GetAccountsAccountIdAnalyticsConcentration": "getAccountConcentrationAnalytics",
    "finaticV1GetAccountsAccountIdAnalyticsRiskAdjusted": "getAccountRiskAdjustedAnalytics",
    "finaticV1GetAccountsAccountIdHoldings": "listAccountHoldings",
    "finaticV1GetAccountsAccountIdHoldingsChanges": "listAccountHoldingsChanges",
    "finaticV1GetAccountsAnalyticsBehavior": "getBehaviorAnalytics",
    "finaticV1GetAccountsAnalyticsConcentration": "getConcentrationAnalytics",
    "finaticV1GetAccountsAnalyticsRiskAdjusted": "getRiskAdjustedAnalytics",
    "finaticV1GetAccountsAccountIdAllocation": "getAccountAllocation",
    "finaticV1GetAccountsAccountIdFills": "listFills",
    "finaticV1GetAccountsAccountIdHistory": "getAccountValueHistory",
    "finaticV1GetAccountsAccountIdRealizedPnl": "getAccountRealizedPnl",
    "finaticV1GetIntegrationsBrokerOrderSchema": "getPublicOrderSchema",
    "finaticV1PostRealtimeTicket": "createRealtimeTicket",
    "finaticV1GetIntegrations": "listIntegrations",
    "finaticV1GetMarketDataAvailability": "getMarketDataAvailability",
    "finaticV1GetMarketDataAvailabilityConnectionsConnectionId": "getConnectionMarketDataAvailability",
    "finaticV1GetMarketDataBars": "getMarketDataBars",
    "finaticV1GetMarketDataQuotes": "getMarketDataQuotes",
    "finaticV1PostSessionInit": "initSession",
    "finaticV1GetSessionPortal": "getPortalUrl",
    "finaticV1PostSessionStart": "startSession",
    "finaticV1GetSessionSessionIdUser": "getSessionUser",
    "finaticV1PostSessions": "createSession",
    "finaticV1GetSessionsSessionId": "getSession",
    "finaticV1PostSessionsConnectLinks": "createConnectLink",
    "finaticV1PostSessionsSessionIdPortalLinks": "createPortalLink",
    "finaticV1GetSessionsSessionIdSyncStatus": "getSessionSyncStatus",
    "finaticV1GetSessionsSessionIdUser": "getSessionUserForCompany",
    "finaticV1PostUsersUserIdBrokerConnectionsOffboarding": "offboardUserBrokerConnections",
    "finaticV1PostUsersUserIdOffboarding": "offboardUser",
    "finaticV1GetWebhooksCatalog": "getWebhookCatalog",
    "finaticV1GetWebhooksPayloadSchema": "getWebhookPayloadSchema",
    "finaticV1GetWebhooksSubscriptions": "listWebhookSubscriptions",
    "finaticV1PostWebhooksSubscriptions": "createWebhookSubscription",
    "finaticV1PatchWebhooksSubscriptionsSubscriptionId": "updateWebhookSubscription",
    "finaticV1PostWebhooksSubscriptionsSubscriptionIdRevoke": "revokeWebhookSubscription",
    "finaticV1PostWebhooksSubscriptionsSubscriptionIdRotateSecret": "rotateWebhookSecret",
    "finaticV1PostWebhooksSubscriptionsSubscriptionIdResume": "resumeWebhookSubscription",
    "finaticV1GetWebhooksSubscriptionsSubscriptionIdRedeliveries": "listWebhookRedeliveries",
    "finaticV1PostWebhooksSubscriptionsSubscriptionIdRedeliveries": "createWebhookRedelivery",
    "finaticV1GetWebhooksSubscriptionsSubscriptionIdRedeliveriesRedeliveryId": "getWebhookRedelivery",
}
MAP_FILE = Path(__file__).resolve().parent.parent / "sdk-conformance" / "method-map.json"
METHODS = {"get", "put", "post", "delete", "patch", "head", "options"}


def verify_provenance() -> None:
    expected = json.loads(PROVENANCE.read_text())["sha256"]
    actual = hashlib.sha256(ARTIFACT.read_bytes()).hexdigest()
    if actual != expected:
        sys.exit(f"artifact sha256 {actual} != provenance {expected}")


def security_names(op: dict, spec: dict) -> set[str]:
    sec = op.get("security", spec.get("security", []))
    return {name for req in sec for name in req}


def keep(path: str, op: dict, spec: dict, profile: str) -> bool:
    if path.rstrip("/").startswith(FORBIDDEN_PATH_PREFIX):
        return False
    if "sdk" not in op.get("x-sdk-audiences", []):
        return False
    if op.get("x-finatic-internal"):
        return False
    if set(op.get("tags", [])) & EXCLUDED_TAGS:
        return False
    if profile == "client" and set(op.get("tags", [])) & CLIENT_EXCLUDED_TAGS:
        return False
    if profile == "client" and "FinaticCompanyApiKey" in security_names(op, spec):
        return False
    if profile == "client" and any(
        p.get("in") == "header" and p.get("name", "").lower() == "x-api-key"
        for p in op.get("parameters", [])
    ):
        return False
    return True


def secret_headers(spec: dict) -> set[str]:
    return {
        s["name"].lower()
        for s in spec.get("components", {}).get("securitySchemes", {}).values()
        if s.get("type") == "apiKey" and s.get("in") == "header"
    }


def refs(node, found: set[str]) -> None:
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
            found.add(ref.rsplit("/", 1)[1])
        for value in node.values():
            refs(value, found)
    elif isinstance(node, list):
        for value in node:
            refs(value, found)


def curate(spec: dict, profile: str) -> dict:
    out = copy.deepcopy(spec)
    hidden = secret_headers(spec)
    paths = {}
    for path, item in spec["paths"].items():
        new_item = {}
        for method, op in item.items():
            if method not in METHODS or not keep(path, op, spec, profile):
                continue
            op = copy.deepcopy(op)
            original = op["operationId"]
            if original not in METHOD_NAMES:
                sys.exit(f"{profile}: add a METHOD_NAMES entry for new operation {original}")
            op["operationId"] = METHOD_NAMES[original]
            op["x-finatic-operation-id"] = original
            if CFG.get("clean_names"):
                clean_operation(op, original)
            if CFG.get("unwrap_envelope"):
                unwrap_envelope(op, spec)
            op["parameters"] = [
                p
                for p in op.get("parameters", [])
                if not (p.get("in") == "header" and p.get("name", "").lower() in hidden)
            ]
            if profile == "client":
                op["security"] = [
                    r for r in op.get("security", []) if "FinaticCompanyApiKey" not in r
                ]
            new_item[method] = op
        if new_item:
            for key in ("parameters", "summary", "description"):
                if key in item:
                    new_item[key] = item[key]
            paths[path] = new_item
    out["paths"] = paths

    schemas = out.get("components", {}).get("schemas", {})
    if CFG.get("collapse_freeform", True):
        collapse_freeform_unions(schemas)
    if CFG.get("collapse_enum_string_unions", False):
        collapse_enum_string_unions(out)
    helpers = set(HELPER_SCHEMAS) | set(CFG.get("helper_schemas", []))
    needed: set[str] = helpers if (profile == "server" or CFG.get("helper_schemas_all_profiles")) else set()
    refs(paths, needed)
    frontier = list(needed)
    while frontier:
        name = frontier.pop()
        found: set[str] = set()
        refs(schemas.get(name, {}), found)
        for dep in found - needed:
            needed.add(dep)
            frontier.append(dep)
    out["components"]["schemas"] = {k: v for k, v in schemas.items() if k in needed}
    if profile == "client":
        out["components"]["securitySchemes"].pop("FinaticCompanyApiKey", None)
    out["components"]["securitySchemes"].pop("FinaticOwnerJWT", None)
    used_tags = {t for item in paths.values() for op in item.values() if isinstance(op, dict) for t in op.get("tags", [])}
    if CFG.get("clean_names"):
        out["tags"] = [{"name": t} for t in sorted(used_tags)]
    elif "tags" in out:
        out["tags"] = [t for t in out["tags"] if t.get("name") in used_tags]
    out["info"]["x-finatic-sdk-profile"] = profile
    return out


IDEMPOTENCY_KEY_MODES = {"optional", "required-flag"}


def clean_names_map() -> dict:
    return json.loads(MAP_FILE.read_text())["operations"]


def clean_operation(op: dict, original: str) -> None:
    """Group + method from the shared rename map; request bodies are always called `body`."""
    mode = CFG.get("idempotency_key_mode", "optional")
    if mode not in IDEMPOTENCY_KEY_MODES:
        sys.exit(f"curate.idempotency_key_mode must be one of {sorted(IDEMPOTENCY_KEY_MODES)}, got {mode!r}")
    entry = clean_names_map().get(original)
    if entry is None:
        sys.exit(f"add a sdk-conformance/method-map.json entry for new operation {original}")
    op["operationId"] = entry["method"]
    op["tags"] = [entry["group"]]
    if "requestBody" in op:
        op["x-codegen-request-body-name"] = "body"
    # The call shape is (required path ids, other required params, required body, options): the
    # Idempotency-Key header belongs in the options, so it must not be a positional argument. The API
    # still requires it. `idempotency_key_mode`:
    #   "optional" (default): `required: false` + x-finatic-required, for generators whose positional
    #       list is "required parameters" (TypeScript); the generator's template keeps it a required option.
    #   "required-flag": stays `required: true` + x-finatic-required, for generators whose template moves
    #       flagged parameters to required keyword-only arguments (Python: `*, idempotency_key`).
    mode = CFG.get("idempotency_key_mode", "optional")
    for param in op.get("parameters", []):
        if param.get("in") == "header" and param.get("name", "").lower() == "idempotency-key" and param.get("required"):
            if mode == "optional":
                param["required"] = False
            param["x-finatic-required"] = True
            op["x-finatic-options-required"] = True


def _non_null(schema: dict) -> dict:
    members = schema.get("anyOf")
    if isinstance(members, list):
        rest = [m for m in members if m != {"type": "null"}]
        if len(rest) == 1:
            return rest[0]
    return schema


def unwrap_envelope(op: dict, spec: dict) -> None:
    """2xx response schema: FinaticResponse envelope -> its `success.data` schema."""
    schemas = spec["components"]["schemas"]

    def resolve(node: dict) -> dict:
        node = _non_null(node)
        while "$ref" in node and node["$ref"].startswith("#/components/schemas/"):
            node = _non_null(schemas[node["$ref"].rsplit("/", 1)[1]])
        return node

    for code, response in op.get("responses", {}).items():
        if not str(code).startswith("2"):
            continue
        media = response.get("content", {}).get("application/json")
        if not media:
            continue
        envelope = resolve(media["schema"])
        success = envelope.get("properties", {}).get("success")
        if success is None:
            continue
        payload = resolve(success)
        data = payload.get("properties", {}).get("data")
        if data is None:
            continue
        media["schema"] = copy.deepcopy(_non_null(data))
        if media["schema"].get("type") == "array" and "meta" in payload.get("properties", {}):
            op["x-finatic-paged"] = True  # a list: page metadata travels with it (page_meta / pageMeta)


FREEFORM = {"additionalProperties": True, "type": "object"}
# Schemas the hand-written helpers decode (webhook events) even when no
# operation references them after collapse_freeform_unions.
HELPER_SCHEMAS = {"FDXWebhookPayload", "FDXSyncSummaryData", "FDXOrdersSyncSummaryChangeCounts"}


def collapse_freeform_unions(node) -> None:
    """anyOf/oneOf [free-form object, X, ...] -> free-form object.

    A free-form object already accepts every member, and generators mishandle
    the union (Java emits `Map<String, Object>.class`, which does not compile).
    Typed decoding of these payloads lives in each SDK's helper layer.
    """
    if isinstance(node, dict):
        for key in ("anyOf", "oneOf"):
            members = node.get(key)
            if isinstance(members, list) and any(m == FREEFORM for m in members):
                nullable = any(m == {"type": "null"} for m in members)
                del node[key]
                if nullable:
                    node["anyOf"] = [dict(FREEFORM), {"type": "null"}]
                else:
                    node.update(FREEFORM)
        for value in node.values():
            collapse_freeform_unions(value)
    elif isinstance(node, list):
        for value in node:
            collapse_freeform_unions(value)


def friendly_schema_name(name: str) -> str:
    """Pydantic generic names -> language-friendly names.

    FinaticResponse_list_FDXBrokerOrder__ -> FDXBrokerOrderListEnvelope
    SuccessPayload_TokenResponseData_     -> TokenResponseDataPayload
    FinaticResponse_list_dict_str__Any___ -> ObjectListEnvelope
    """
    def inner(text: str) -> str:
        text = text.strip("_")
        if text.startswith("list_"):
            return inner(text[5:]) + "List"
        if text.startswith("dict_str__Any") or text.startswith("dict_str_Any"):
            return "Object"
        return text

    for prefix, suffix in (("FinaticResponse_", "Envelope"), ("SuccessPayload_", "Payload")):
        if name.startswith(prefix):
            return inner(name[len(prefix):]) + suffix
    return name


def rename_schemas(spec: dict) -> None:
    schemas = spec["components"]["schemas"]
    mapping = {n: friendly_schema_name(n) for n in schemas}
    targets = list(mapping.values())
    dupes = {t for t in targets if targets.count(t) > 1}
    if dupes:
        sys.exit(f"schema rename collision: {sorted(dupes)}")
    spec["components"]["schemas"] = {mapping[k]: v for k, v in schemas.items()}

    seen: set[int] = set()  # deepcopy keeps shared sub-objects; rename each once

    def walk(node):
        if id(node) in seen:
            return
        seen.add(id(node))
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
                node["$ref"] = "#/components/schemas/" + mapping[ref.rsplit("/", 1)[1]]
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(spec)


def downgrade_to_oas30(spec: dict) -> dict:
    """OpenAPI 3.1 -> 3.0.3 for generators whose 3.1 support is beta.

    anyOf/oneOf [X, null] -> X + nullable (refs wrapped in allOf), const -> enum,
    examples -> example. Used by dart-dio, which crashes on the 3.1 form.
    """
    out = copy.deepcopy(spec)
    out["openapi"] = "3.0.3"
    seen: set[int] = set()

    def walk(node):
        if id(node) in seen:
            return
        seen.add(id(node))
        if isinstance(node, dict):
            for key in ("anyOf", "oneOf"):
                members = node.get(key)
                if isinstance(members, list) and any(m == {"type": "null"} for m in members):
                    rest = [m for m in members if m != {"type": "null"}]
                    del node[key]
                    node["nullable"] = True
                    if len(rest) == 1:
                        only = rest[0]
                        if "$ref" in only:
                            node["allOf"] = [only]
                        else:
                            for k, v in only.items():
                                node.setdefault(k, v)
                    elif rest:
                        node[key] = rest
            if "const" in node:
                node["enum"] = [node.pop("const")]
            if isinstance(node.get("examples"), list) and "schema" not in node:
                examples = node.pop("examples")
                if examples:
                    node.setdefault("example", examples[0])
            for value in list(node.values()):
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(out)
    return out


# --- language variants ------------------------------------------------------
# Some generators mishandle shapes that are valid OpenAPI (see each flag). The
# variant is a derived copy of the curated spec; the committed base spec stays
# generator-neutral. Declared per SDK in sdk-tooling.json (curate.variants).

def collapse_scalar_unions(spec: dict) -> dict:
    """Open enums (anyOf [enum, string]) become plain strings; built_value cannot
    deserialize a scalar anyOf (the enum member type is never emitted)."""
    out = copy.deepcopy(spec)
    schemas = out["components"]["schemas"]
    scalar = {"string", "number", "integer", "boolean"}

    def is_scalar(member: dict) -> bool:
        if "$ref" in member:
            target = schemas.get(member["$ref"].rsplit("/", 1)[1], {})
            return "enum" in target
        return member.get("type") in scalar

    def enum_values(member: dict) -> list:
        if "$ref" in member:
            return schemas[member["$ref"].rsplit("/", 1)[1]].get("enum", [])
        return member.get("enum", [])

    seen: set[int] = set()

    def walk(node):
        if id(node) in seen:
            return
        seen.add(id(node))
        if isinstance(node, dict):
            for key in ("anyOf", "oneOf"):
                members = node.get(key)
                if not isinstance(members, list):
                    continue
                rest = [m for m in members if m != {"type": "null"}]
                if len(rest) > 1 and all(is_scalar(m) for m in rest):
                    values = [v for m in rest for v in enum_values(m)]
                    collapsed = {"type": "string"}
                    if values:
                        note = "Known values: " + ", ".join(map(str, values)) + "."
                        node["description"] = (node.get("description", "") + " " + note).strip()
                    del node[key]
                    if len(rest) < len(members):
                        node["anyOf"] = [collapsed, {"type": "null"}]
                    else:
                        node.update(collapsed)
            for value in list(node.values()):
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(out)
    return out


def header_arrays_to_string(spec: dict) -> dict:
    """Send array-typed header parameters as plain strings.

    Kotlin jvm-okhttp4 emits collectionDelimiter() for array-typed header
    parameters (If-None-Match) without importing it.
    """
    out = copy.deepcopy(spec)
    for item in out["paths"].values():
        for op in item.values():
            if not isinstance(op, dict):
                continue
            for param in op.get("parameters", []):
                schema = param.get("schema", {})
                members = [schema] + schema.get("anyOf", []) + schema.get("oneOf", [])
                if param.get("in") == "header" and any(m.get("type") == "array" for m in members):
                    param["schema"] = {"type": "string"}
    return out


def inline_freeform(node, names: set[str]):
    """Replace $refs to the named schemas with an inline free-form object (the
    swift6 generator names a bare free-form schema `Dictionary`, which does not
    compile; inline it becomes [String: JSONValue])."""
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.rsplit("/", 1)[-1] in names:
            return {"type": "object", "additionalProperties": True}
        return {k: inline_freeform(v, names) for k, v in node.items()}
    if isinstance(node, list):
        return [inline_freeform(v, names) for v in node]
    return node


def freeform_models(spec: dict, names: list[str], mode: str) -> dict:
    """Typed models that must round-trip provider-specific fields become plain maps."""
    if mode == "inline":
        out = inline_freeform(copy.deepcopy(spec), set(names))
        for name in names:
            out["components"]["schemas"].pop(name, None)
        return out
    out = copy.deepcopy(spec)
    schemas = out["components"]["schemas"]
    for name in names:
        if name in schemas:
            schemas[name] = {
                "type": "object",
                "additionalProperties": True,
                "description": schemas[name].get("description", ""),
            }
    return out


def make_variant(base30: dict, base31: dict, cfg: dict) -> dict:
    out = base30 if cfg.get("from", "oas31") == "oas30" else base31
    if cfg.get("collapse_scalar_unions"):
        out = collapse_scalar_unions(out)
    if cfg.get("header_arrays_to_string"):
        out = header_arrays_to_string(out)
    if cfg.get("freeform"):
        out = freeform_models(out, cfg["freeform"], cfg.get("freeform_mode", "replace"))
    return out


def collapse_enum_string_unions(node) -> None:
    """anyOf/oneOf [inline string enum, plain string] -> string.

    openapi-generator's csharp generichost emits a constructor with two
    parameters both named `string` for this union (CS0100), so the model does
    not compile. The enum values stay in the description. Only the exact
    [enum, string] shape (optionally nullable) is touched.
    """
    if isinstance(node, dict):
        for key in ("anyOf", "oneOf"):
            members = node.get(key)
            if not isinstance(members, list):
                continue
            rest = [m for m in members if m != {"type": "null"}]
            enums = [m for m in rest if m.get("type") == "string" and "enum" in m]
            plain = [m for m in rest if m == {"type": "string"}]
            if len(rest) == 2 and len(enums) == 1 and len(plain) == 1:
                note = "Known values: " + ", ".join(map(str, enums[0]["enum"])) + "."
                node["description"] = (node.get("description", "") + " " + note).strip()
                del node[key]
                if len(rest) < len(members):
                    node["anyOf"] = [{"type": "string"}, {"type": "null"}]
                else:
                    node["type"] = "string"
        for value in list(node.values()):
            collapse_enum_string_unions(value)
    elif isinstance(node, list):
        for value in node:
            collapse_enum_string_unions(value)


def assert_no_mcp(spec: dict, profile: str) -> None:
    blob = json.dumps(spec).encode()
    surface = re.sub(rb"[^a-z0-9]", b"", blob.lower())
    bad = [m.decode() for m in FORBIDDEN_MARKERS if m in surface]
    bad += [p for p in spec["paths"] if p.startswith(FORBIDDEN_PATH_PREFIX)]
    if bad:
        sys.exit(f"{profile}: forbidden MCP surface survived curation: {bad}")
    if profile == "client":
        # Security-scheme descriptions may mention how a *server* obtains a session
        # (x-api-key); only operations, parameters and schemes themselves count.
        scrubbed = copy.deepcopy(spec)
        for scheme in scrubbed.get("components", {}).get("securitySchemes", {}).values():
            scheme.pop("description", None)
        text = json.dumps(scrubbed)
        if "x-api-key" in text.lower() or "FinaticCompanyApiKey" in text:
            sys.exit("client: company API key surface survived curation")


# Product rule: companies / API clients are never offered anything that accepts a
# user's broker login. Curation fails if such a route or model survives.
FORBIDDEN_SCHEMA = re.compile(r"Credential|BrokerConnectionRequest|HostedMt(ConnectOffer|OwnerTerminal|Status|OptOut)")
FORBIDDEN_PROPERTIES = {"password", "credentials", "login", "username", "broker_password", "passphrase"}


def assert_no_broker_credentials(spec: dict, profile: str) -> None:
    bad = [n for n in spec["components"]["schemas"] if FORBIDDEN_SCHEMA.search(n)]
    for name, schema in spec["components"]["schemas"].items():
        bad += [f"{name}.{p}" for p in (schema.get("properties") or {}) if p.lower() in FORBIDDEN_PROPERTIES]
    bad += [p for p in spec["paths"] if "/owner-portal" in p or "/hosted-mt" in p]
    if bad:
        sys.exit(f"{profile}: broker-credential surface survived curation: {sorted(set(bad))}")


def main() -> int:
    global ROOT, ARTIFACT, PROVENANCE, OUT, CFG
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="fail if spec/curated is stale")
    parser.add_argument("--root", help="SDK repo root (default: current directory)")
    parser.add_argument("--profile", choices=("server", "client"), action="append",
                        help="profile(s) to write (default: the repo's configured profile)")
    args = parser.parse_args()
    if args.root:
        ROOT = Path(args.root).resolve()
        ARTIFACT = ROOT / "spec/finaticapi-v1.json"
        PROVENANCE = ROOT / "spec/finaticapi-v1.provenance.json"
        OUT = ROOT / "spec/curated"
    config = json.loads((ROOT / CONFIG_FILE).read_text())
    CFG = config.get("curate", {})
    profiles = args.profile or [config["profile"]]
    verify_provenance()
    spec = json.loads(ARTIFACT.read_text())
    OUT.mkdir(parents=True, exist_ok=True)
    stale = False
    for profile in profiles:
        curated = curate(spec, profile)
        rename_schemas(curated)
        assert_no_mcp(curated, profile)
        assert_no_broker_credentials(curated, profile)
        text = json.dumps(curated, indent=2, sort_keys=True) + "\n"
        text30 = json.dumps(downgrade_to_oas30(curated), indent=2, sort_keys=True) + "\n"
        target = OUT / f"{profile}.json"
        outputs = {target: text, OUT / f"{profile}.oas30.json": text30}
        for variant in CFG.get("variants", []):
            if variant["profile"] != profile:
                continue
            derived = make_variant(json.loads(text30), json.loads(text), variant)
            outputs[OUT / variant["output"]] = json.dumps(derived, indent=2, sort_keys=True) + "\n"
        if args.check:
            for path, content in outputs.items():
                stale |= not path.exists() or path.read_text() != content
            continue
        for path, content in outputs.items():
            path.write_text(content)
        ops = sum(1 for item in curated["paths"].values() for m in item if m in METHODS)
        print(f"{profile}: {ops} operations, {len(curated['components']['schemas'])} schemas -> {target.relative_to(ROOT)}")
    if stale:
        print("curated specs are stale; run scripts/generate.sh", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
