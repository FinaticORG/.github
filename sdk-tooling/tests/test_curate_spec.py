"""Behavior tests for curate_spec.py: filtering, profiles, guards, variants, CLI."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from test_tools import TOOLING, load

SCHEMA = "#/components/schemas/"


def op(op_id: str, *, tags=("accounts",), audiences=("sdk",), security=None, params=(), **extra) -> dict:
    out = {"operationId": op_id, "tags": list(tags), "x-sdk-audiences": list(audiences),
           "parameters": list(params), "responses": {"200": {"content": {"application/json": {"schema": {"$ref": SCHEMA + "Account"}}}}}}
    if security is not None:
        out["security"] = security
    out.update(extra)
    return out


def base_spec() -> dict:
    return {
        "openapi": "3.1.0",
        "info": {"title": "t", "version": "1"},
        "tags": [{"name": "accounts"}, {"name": "webhooks"}, {"name": "portal"}],
        "paths": {
            "/api/v1/accounts": {"get": op("finaticV1GetAccounts", security=[{"FinaticSession": []}]), "summary": "s"},
            "/api/v1/sessions": {"post": op("finaticV1PostSessions", security=[{"FinaticCompanyApiKey": []}],
                                            params=[{"in": "header", "name": "X-API-Key"}, {"in": "query", "name": "q"}])},
            "/api/v1/webhooks/catalog": {"get": op("finaticV1GetWebhooksCatalog", tags=("webhooks",))},
            "/api/v1/internal": {"get": op("finaticV1Internal", **{"x-finatic-internal": True})},
            "/api/v1/portal": {"get": op("finaticV1Portal", tags=("portal",))},
            "/api/v1/not-sdk": {"get": op("finaticV1NotSdk", audiences=("web",))},
            "/api/v1/session/mcp/x": {"get": op("finaticV1Mcp")},
        },
        "components": {
            "securitySchemes": {
                "FinaticSession": {"type": "apiKey", "in": "header", "name": "X-Session-ID"},
                "FinaticCompanyApiKey": {"type": "apiKey", "in": "header", "name": "X-API-Key"},
                "FinaticOwnerJWT": {"type": "http", "scheme": "bearer"},
            },
            "schemas": {
                "Account": {"properties": {"owner": {"$ref": SCHEMA + "Owner"}}},
                "Owner": {"properties": {"id": {"type": "string"}}},
                "Unused": {"type": "object"},
                "FDXWebhookPayload": {"type": "object"},
            },
        },
    }


@pytest.fixture()
def curate():
    mod = load("curate_spec")
    mod.CFG = {}
    return mod


def test_server_profile_keeps_company_key_ops_and_prunes(curate) -> None:
    out = curate.curate(base_spec(), "server")
    assert set(out["paths"]) == {"/api/v1/accounts", "/api/v1/sessions", "/api/v1/webhooks/catalog"}
    sessions = out["paths"]["/api/v1/sessions"]["post"]
    assert sessions["operationId"] == "createSession"
    assert sessions["x-finatic-operation-id"] == "finaticV1PostSessions"
    assert [p["name"] for p in sessions["parameters"]] == ["q"]  # secret header param dropped
    assert out["paths"]["/api/v1/accounts"]["summary"] == "s"
    # transitive schema closure + helper schemas on server; unused pruned
    assert set(out["components"]["schemas"]) == {"Account", "Owner", "FDXWebhookPayload"}
    assert "FinaticOwnerJWT" not in out["components"]["securitySchemes"]
    assert "FinaticCompanyApiKey" in out["components"]["securitySchemes"]
    assert [t["name"] for t in out["tags"]] == ["accounts", "webhooks"]
    assert out["info"]["x-finatic-sdk-profile"] == "server"


def test_client_profile_removes_every_company_key_operation(curate) -> None:
    out = curate.curate(base_spec(), "client")
    assert set(out["paths"]) == {"/api/v1/accounts"}
    assert "FinaticCompanyApiKey" not in out["components"]["securitySchemes"]
    assert "FDXWebhookPayload" not in out["components"]["schemas"]  # helpers are server-only by default
    curate.assert_no_mcp(out, "client")
    curate.CFG = {"helper_schemas_all_profiles": True}
    assert "FDXWebhookPayload" in curate.curate(base_spec(), "client")["components"]["schemas"]


def test_client_drops_header_api_key_even_without_security_scheme(curate) -> None:
    spec = base_spec()
    spec["paths"]["/api/v1/accounts"]["get"]["parameters"] = [{"in": "header", "name": "x-api-key"}]
    assert "/api/v1/accounts" not in curate.curate(spec, "client")["paths"]
    assert "/api/v1/accounts" in curate.curate(spec, "server")["paths"]


def test_new_operation_without_method_name_fails_curation(curate) -> None:
    spec = base_spec()
    spec["paths"]["/api/v1/new"] = {"get": op("finaticV1BrandNew")}
    with pytest.raises(SystemExit, match="METHOD_NAMES entry for new operation finaticV1BrandNew"):
        curate.curate(spec, "server")


def test_method_names_are_unique_and_camel_case(curate) -> None:
    names = list(curate.METHOD_NAMES.values())
    assert len(names) == len(set(names))
    assert all(n[0].islower() and "_" not in n for n in names)


def test_collapse_freeform_unions(curate) -> None:
    ff = dict(curate.FREEFORM)
    node = {"a": {"anyOf": [ff, {"type": "string"}]}, "b": {"oneOf": [ff, {"type": "null"}]},
            "c": [{"anyOf": [{"type": "string"}, {"type": "integer"}]}]}
    curate.collapse_freeform_unions(node)
    assert node["a"] == ff
    assert node["b"] == {"anyOf": [ff, {"type": "null"}]}
    assert node["c"][0]["anyOf"]  # unions without a free-form member are untouched


def test_collapse_enum_string_unions(curate) -> None:
    node = {"x": {"anyOf": [{"type": "string", "enum": ["a", "b"]}, {"type": "string"}]},
            "y": {"anyOf": [{"type": "string", "enum": ["a"]}, {"type": "string"}, {"type": "null"}]},
            "z": {"anyOf": [{"type": "integer"}, {"type": "string"}]}}
    curate.collapse_enum_string_unions(node)
    assert node["x"]["type"] == "string" and "Known values: a, b." in node["x"]["description"]
    assert node["y"]["anyOf"] == [{"type": "string"}, {"type": "null"}]
    assert "anyOf" in node["z"]


@pytest.mark.parametrize("name,expected", [
    ("FinaticResponse_list_FDXBrokerOrder__", "FDXBrokerOrderListEnvelope"),
    ("SuccessPayload_TokenResponseData_", "TokenResponseDataPayload"),
    ("FinaticResponse_list_dict_str__Any___", "ObjectListEnvelope"),
    ("FinaticResponse_dict_str_Any_", "ObjectEnvelope"),
    ("Plain", "Plain"),
])
def test_friendly_schema_name(curate, name, expected) -> None:
    assert curate.friendly_schema_name(name) == expected


def test_rename_schemas_rewrites_refs_and_detects_collisions(curate) -> None:
    spec = {"components": {"schemas": {
        "SuccessPayload_Foo_": {"properties": {"f": {"$ref": SCHEMA + "Foo"}}}, "Foo": {}}},
        "paths": {"/x": {"get": {"r": {"$ref": SCHEMA + "SuccessPayload_Foo_"}}}}}
    curate.rename_schemas(spec)
    assert set(spec["components"]["schemas"]) == {"FooPayload", "Foo"}
    assert spec["paths"]["/x"]["get"]["r"]["$ref"] == SCHEMA + "FooPayload"
    clash = {"components": {"schemas": {"FinaticResponse_Foo_": {}, "FooEnvelope": {}}}, "paths": {}}
    with pytest.raises(SystemExit, match="collision"):
        curate.rename_schemas(clash)


def test_downgrade_to_oas30(curate) -> None:
    spec = {"openapi": "3.1.0", "components": {"schemas": {
        "A": {"anyOf": [{"$ref": SCHEMA + "B"}, {"type": "null"}]},
        "S": {"anyOf": [{"type": "string", "format": "date"}, {"type": "null"}]},
        "M": {"anyOf": [{"type": "string"}, {"type": "integer"}, {"type": "null"}]},
        "K": {"const": "x"},
        "E": {"examples": [1, 2]},
        "B": {}}}}
    out = curate.downgrade_to_oas30(spec)
    s = out["components"]["schemas"]
    assert out["openapi"] == "3.0.3" and spec["openapi"] == "3.1.0"
    assert s["A"] == {"nullable": True, "allOf": [{"$ref": SCHEMA + "B"}]}
    assert s["S"] == {"nullable": True, "type": "string", "format": "date"}
    assert s["M"] == {"nullable": True, "anyOf": [{"type": "string"}, {"type": "integer"}]}
    assert s["K"] == {"enum": ["x"]}
    assert s["E"] == {"example": 1}


def test_collapse_scalar_unions_keeps_known_values(curate) -> None:
    spec = {"components": {"schemas": {
        "Kind": {"enum": ["x", "y"]},
        "Mixed": {"anyOf": [{"$ref": SCHEMA + "Kind"}, {"type": "string"}]},
        "NullableMixed": {"anyOf": [{"type": "string", "enum": ["q"]}, {"type": "number"}, {"type": "null"}]},
        "Object": {"anyOf": [{"type": "object"}, {"type": "string"}]}}}}
    s = curate.collapse_scalar_unions(spec)["components"]["schemas"]
    assert s["Mixed"]["type"] == "string" and "Known values: x, y." in s["Mixed"]["description"]
    assert s["NullableMixed"]["anyOf"] == [{"type": "string"}, {"type": "null"}]
    assert "anyOf" in s["Object"]


def test_header_arrays_to_string(curate) -> None:
    spec = {"paths": {"/x": {"get": {"parameters": [
        {"in": "header", "name": "If-None-Match", "schema": {"anyOf": [{"type": "array"}, {"type": "null"}]}},
        {"in": "query", "name": "ids", "schema": {"type": "array"}}]}, "summary": "skipped"}}}
    ps = curate.header_arrays_to_string(spec)["paths"]["/x"]["get"]["parameters"]
    assert ps[0]["schema"] == {"type": "string"}
    assert ps[1]["schema"] == {"type": "array"}


def test_freeform_models_replace_and_inline(curate) -> None:
    spec = {"components": {"schemas": {"Order": {"description": "d", "properties": {"a": {}}}, "Other": {}}},
            "paths": {"/x": {"get": {"s": {"$ref": SCHEMA + "Order"}, "l": [{"$ref": SCHEMA + "Other"}]}}}}
    replaced = curate.freeform_models(spec, ["Order", "Missing"], "replace")
    assert replaced["components"]["schemas"]["Order"] == {"type": "object", "additionalProperties": True, "description": "d"}
    inlined = curate.freeform_models(spec, ["Order"], "inline")
    assert "Order" not in inlined["components"]["schemas"]
    assert inlined["paths"]["/x"]["get"]["s"] == {"type": "object", "additionalProperties": True}
    assert inlined["paths"]["/x"]["get"]["l"] == [{"$ref": SCHEMA + "Other"}]


def test_make_variant_picks_base_by_from(curate) -> None:
    b30, b31 = {"v": "3.0"}, {"v": "3.1"}
    assert curate.make_variant(b30, b31, {"from": "oas30"}) == b30
    assert curate.make_variant(b30, b31, {}) == b31


def test_assert_no_mcp_catches_obfuscated_markers_and_client_key(curate) -> None:
    ok = {"paths": {"/a": {}}, "components": {"securitySchemes": {"S": {"description": "send x-api-key"}}}}
    curate.assert_no_mcp(ok, "client")
    with pytest.raises(SystemExit, match="MCP"):
        curate.assert_no_mcp({"paths": {"/api/v1/session/mcp/z": {}}}, "server")
    with pytest.raises(SystemExit, match="MCP"):
        curate.assert_no_mcp({"paths": {"/a": {"get": {"operationId": "Link_User_To_MCP_Session"}}}}, "server")
    with pytest.raises(SystemExit, match="company API key"):
        curate.assert_no_mcp({"paths": {"/a": {"get": {"parameters": [{"name": "X-API-Key"}]}}}}, "client")
    curate.assert_no_mcp({"paths": {"/a": {"get": {"parameters": [{"name": "X-API-Key"}]}}}}, "server")


# --- CLI end to end ----------------------------------------------------------


@pytest.fixture()
def sdk_root(tmp_path: Path) -> Path:
    spec = base_spec()
    (tmp_path / "spec").mkdir()
    raw = json.dumps(spec).encode()
    (tmp_path / "spec/finaticapi-v1.json").write_bytes(raw)
    (tmp_path / "spec/finaticapi-v1.provenance.json").write_text(json.dumps({"sha256": hashlib.sha256(raw).hexdigest()}))
    (tmp_path / "sdk-tooling.json").write_text(json.dumps({
        "profile": "server",
        "curate": {"variants": [{"profile": "server", "from": "oas30", "output": "server.v.json",
                                  "freeform": ["Owner"], "freeform_mode": "inline"},
                                 {"profile": "client", "output": "client.v.json"}]},
    }))
    return tmp_path


def cli(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(TOOLING / "curate_spec.py"), "--root", str(root), *args],
                          capture_output=True, text=True)


def test_cli_writes_then_checks_clean_then_detects_stale(sdk_root: Path) -> None:
    first = cli(sdk_root)
    assert first.returncode == 0, first.stderr
    assert "server: 3 operations" in first.stdout
    out = sdk_root / "spec/curated"
    assert {p.name for p in out.iterdir()} == {"server.json", "server.oas30.json", "server.v.json"}
    assert "Owner" not in json.loads((out / "server.v.json").read_text())["components"]["schemas"]
    assert cli(sdk_root, "--check").returncode == 0
    (out / "server.json").write_text("{}\n")
    stale = cli(sdk_root, "--check")
    assert stale.returncode == 1 and "stale" in stale.stderr


def test_cli_client_profile_flag_and_missing_outputs_are_stale(sdk_root: Path) -> None:
    assert cli(sdk_root, "--profile", "client", "--check").returncode == 1  # nothing written yet
    assert cli(sdk_root, "--profile", "client").returncode == 0
    assert (sdk_root / "spec/curated/client.v.json").exists()
    assert not (sdk_root / "spec/curated/server.json").exists()


def test_cli_rejects_artifact_that_does_not_match_provenance(sdk_root: Path) -> None:
    (sdk_root / "spec/finaticapi-v1.json").write_text(json.dumps({"tampered": True}))
    result = cli(sdk_root)
    assert result.returncode != 0 and "provenance" in result.stderr


def test_cli_fails_when_credential_surface_survives(sdk_root: Path) -> None:
    spec = base_spec()
    spec["components"]["schemas"]["Account"]["properties"]["password"] = {"type": "string"}
    raw = json.dumps(spec).encode()
    (sdk_root / "spec/finaticapi-v1.json").write_bytes(raw)
    (sdk_root / "spec/finaticapi-v1.provenance.json").write_text(json.dumps({"sha256": hashlib.sha256(raw).hexdigest()}))
    result = cli(sdk_root)
    assert result.returncode != 0 and "broker-credential surface" in result.stderr


# --- clean call shape: one rename map, unwrapped responses -------------------------------------

def _envelope_spec() -> dict:
    spec = base_spec()
    schemas = spec["components"]["schemas"]
    schemas["AccountListEnvelope"] = {"properties": {
        "success": {"anyOf": [{"$ref": SCHEMA + "AccountListPayload"}, {"type": "null"}]},
        "error": {"type": "object"}}}
    schemas["AccountListPayload"] = {"properties": {
        "data": {"anyOf": [{"items": {"$ref": SCHEMA + "Account"}, "type": "array"}, {"type": "null"}]},
        "meta": {"$ref": SCHEMA + "PageMeta"}}}
    schemas["PageMeta"] = {"type": "object"}
    spec["paths"]["/api/v1/accounts"]["get"]["responses"]["200"]["content"]["application/json"]["schema"] = {
        "$ref": SCHEMA + "AccountListEnvelope"}
    spec["paths"]["/api/v1/webhooks/catalog"]["get"]["requestBody"] = {"content": {"application/json": {"schema": {"type": "object"}}}}
    return spec


def test_method_map_covers_every_method_name_and_is_unique(curate) -> None:
    entries = curate.clean_names_map()
    assert set(entries) == set(curate.METHOD_NAMES)
    pairs = [(e["group"], e["method"]) for e in entries.values()]
    assert len(pairs) == len(set(pairs))
    assert all(e["method"][0].islower() and "_" not in e["method"] for e in entries.values())
    assert all(e["profiles"] and set(e["profiles"]) <= {"server", "client"} for e in entries.values())


def test_clean_names_retag_and_name_body(curate) -> None:
    curate.CFG = {"clean_names": True}
    out = curate.curate(_envelope_spec(), "server")
    accounts = out["paths"]["/api/v1/accounts"]["get"]
    assert (accounts["tags"], accounts["operationId"]) == (["accounts"], "list")
    assert accounts["x-finatic-operation-id"] == "finaticV1GetAccounts"
    catalog = out["paths"]["/api/v1/webhooks/catalog"]["get"]
    assert (catalog["tags"], catalog["operationId"], catalog["x-codegen-request-body-name"]) == (["webhooks"], "catalog", "body")
    assert out["paths"]["/api/v1/sessions"]["post"]["operationId"] == "create"
    assert [t["name"] for t in out["tags"]] == ["accounts", "sessions", "webhooks"]


def test_clean_names_off_keeps_legacy_names(curate) -> None:
    out = curate.curate(_envelope_spec(), "server")
    assert out["paths"]["/api/v1/accounts"]["get"]["operationId"] == "listAccounts"
    assert "x-codegen-request-body-name" not in out["paths"]["/api/v1/webhooks/catalog"]["get"]


def test_unwrap_envelope_returns_the_data_schema_and_flags_lists(curate) -> None:
    curate.CFG = {"unwrap_envelope": True}
    out = curate.curate(_envelope_spec(), "server")
    accounts = out["paths"]["/api/v1/accounts"]["get"]
    schema = accounts["responses"]["200"]["content"]["application/json"]["schema"]
    assert schema == {"items": {"$ref": SCHEMA + "Account"}, "type": "array"}
    assert accounts["x-finatic-paged"] is True
    assert "AccountListEnvelope" not in out["components"]["schemas"]  # envelope pruned once unreferenced
    # an object response is unwrapped but not flagged as paged
    spec = _envelope_spec()
    spec["components"]["schemas"]["AccountListPayload"]["properties"]["data"] = {"$ref": SCHEMA + "Account"}
    obj = curate.curate(spec, "server")["paths"]["/api/v1/accounts"]["get"]
    assert obj["responses"]["200"]["content"]["application/json"]["schema"] == {"$ref": SCHEMA + "Account"}
    assert "x-finatic-paged" not in obj


def test_clean_names_moves_the_idempotency_key_into_the_options(curate) -> None:
    curate.CFG = {"clean_names": True}
    spec = _envelope_spec()
    spec["paths"]["/api/v1/sessions"]["post"]["parameters"] = [
        {"in": "header", "name": "Idempotency-Key", "required": True, "schema": {"type": "string"}},
        {"in": "query", "name": "q", "required": True},
    ]
    post = curate.curate(spec, "server")["paths"]["/api/v1/sessions"]["post"]
    key, q = post["parameters"]
    assert (key["required"], key["x-finatic-required"], post["x-finatic-options-required"]) == (False, True, True)
    assert q["required"] is True  # other required parameters stay positional


def test_method_map_positional_lists_are_well_formed(curate) -> None:
    for entry in curate.clean_names_map().values():
        assert isinstance(entry["positional"], list) and isinstance(entry["optionsRequired"], bool)
        assert entry["positional"].count("body") <= 1
        assert not entry["positional"] or entry["positional"][-1] == "body" or "body" not in entry["positional"]


def test_idempotency_key_required_flag_mode_keeps_it_required_but_flagged(curate) -> None:
    curate.CFG = {"clean_names": True, "idempotency_key_mode": "required-flag"}
    spec = _envelope_spec()
    spec["paths"]["/api/v1/sessions"]["post"]["parameters"] = [
        {"in": "header", "name": "Idempotency-Key", "required": True, "schema": {"type": "string"}},
    ]
    post = curate.curate(spec, "server")["paths"]["/api/v1/sessions"]["post"]
    key = post["parameters"][0]
    assert (key["required"], key["x-finatic-required"], post["x-finatic-options-required"]) == (True, True, True)


def test_unknown_idempotency_key_mode_is_rejected(curate) -> None:
    curate.CFG = {"clean_names": True, "idempotency_key_mode": "requiredflag"}
    spec = _envelope_spec()
    spec["paths"]["/api/v1/sessions"]["post"]["parameters"] = [
        {"in": "header", "name": "Idempotency-Key", "required": True, "schema": {"type": "string"}},
    ]
    with pytest.raises(SystemExit, match="idempotency_key_mode"):
        curate.curate(spec, "server")
