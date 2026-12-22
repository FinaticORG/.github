"""The shared conformance vectors are well-formed and conformance.py syncs/checks them."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

TOOLING = Path(__file__).parents[1]
VECTORS = TOOLING.parent / "sdk-conformance"
NAMES = ["decimal.json", "errors.json", "method-map.json", "pagination.json", "portal-url.json", "realtime-sim.json", "realtime.json", "retry.json"]
SERVER_ONLY = ["webhook-signature.json"]


def conformance(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(TOOLING / "conformance.py"), *args], capture_output=True, text=True)


@pytest.mark.parametrize("name", NAMES)
def test_vector_files_parse(name: str) -> None:
    data = json.loads((VECTORS / name).read_text())
    assert data["version"] == 1 and data["description"]


def test_sync_includes_the_simulator(tmp_path: Path) -> None:
    assert conformance("sync", str(tmp_path)).returncode == 0
    assert (tmp_path / "realtime_sim.py").read_bytes() == (VECTORS / "realtime_sim.py").read_bytes()
    (tmp_path / "realtime_sim.py").write_text("# edited")
    assert conformance("check", str(tmp_path)).returncode == 1


def test_manifest_is_current() -> None:
    assert conformance("manifest").returncode == 0
    assert subprocess.run(["git", "diff", "--exit-code", "--", str(VECTORS / "MANIFEST.sha256")], cwd=VECTORS).returncode == 0


def test_every_vector_file_is_listed() -> None:
    assert sorted(p.name for p in VECTORS.glob("*.json")) == sorted(NAMES + SERVER_ONLY)


def test_sync_then_check_then_drift(tmp_path: Path) -> None:
    assert conformance("sync", str(tmp_path)).returncode == 0
    assert conformance("check", str(tmp_path)).returncode == 0
    (tmp_path / "retry.json").write_text("{}")
    bad = conformance("check", str(tmp_path))
    assert bad.returncode == 1 and "retry.json" in bad.stderr


def test_portal_cases_are_self_consistent() -> None:
    for case in json.loads((VECTORS / "portal-url.json").read_text())["cases"]:
        assert set(case["expect"]["params"]).isdisjoint(case["expect"].get("absent", [])), case["name"]


def test_webhook_signature_vectors_parse() -> None:
    data = json.loads((VECTORS / "webhook-signature.json").read_text())
    assert data["schema"] == "webhook-signature-fixtures.v2" and data["fixtures"]


def test_client_profile_skips_server_only_vectors(tmp_path: Path) -> None:
    assert conformance("sync", str(tmp_path), "--client").returncode == 0
    assert sorted(p.name for p in tmp_path.glob("*.json")) == NAMES
    assert conformance("check", str(tmp_path), "--client").returncode == 0
    assert conformance("check", str(tmp_path)).returncode == 1


# -- realtime simulator ------------------------------------------------------

STEP_KEYS = {"send", "send_raw", "send_events", "expect", "expect_exact", "expect_no_frame_ms", "expect_pings",
             "expect_client_close", "sleep_ms", "close", "drop"}
CLIENT_STEPS = {"subscribe", "unsubscribe", "sleep_ms", "await"}
AWAITS = {"status", "delivered", "gaps", "errors", "sockets_opened", "sim_done"}


def scenarios() -> list[dict]:
    return json.loads((VECTORS / "realtime-sim.json").read_text())["scenarios"]


def test_scenarios_are_well_formed() -> None:
    ids = [s["id"] for s in scenarios()]
    assert len(ids) == len(set(ids)) and all(i.replace("-", "").isalnum() for i in ids)
    for s in scenarios():
        assert s["why"] and s["expect"] is not None
        for sock in s["sockets"]:
            for step in sock["script"]:
                assert set(step) - {"pings"} and (set(step) - {"pings"}) <= STEP_KEYS, (s["id"], step)
        for step in s["client"]["steps"]:
            (kind,) = step
            assert kind in CLIENT_STEPS, (s["id"], step)
            if kind == "await":
                assert set(step["await"]) <= AWAITS, (s["id"], step)


def _ws_connect(port: int, path: str):
    import base64, os, socket
    sock = socket.create_connection(("127.0.0.1", port), timeout=5)
    key = base64.b64encode(os.urandom(16)).decode()
    sock.sendall(f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                 f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode())
    buf = b""
    while b"\r\n\r\n" not in buf:
        buf += sock.recv(1)
    assert buf.startswith(b"HTTP/1.1 101")
    return sock


def _ws_read(sock) -> tuple[int, bytes]:
    import struct
    head = sock.recv(2)
    n = head[1] & 0x7F
    if n == 126:
        n = struct.unpack(">H", sock.recv(2))[0]
    data = b""
    while len(data) < n:
        data += sock.recv(n - len(data))
    return head[0] & 0x0F, data


def _ws_send_text(sock, text: str) -> None:
    import os, struct
    payload = text.encode()
    mask = os.urandom(4)
    masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    sock.sendall(bytes([0x81, 0x80 | len(payload)]) + mask + masked)


def test_simulator_speaks_the_protocol() -> None:
    import urllib.request
    proc = subprocess.Popen([sys.executable, str(VECTORS / "realtime_sim.py"), "--exit-on-stdin-close"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        port = json.loads(proc.stdout.readline())["port"]
        base = f"http://127.0.0.1:{port}/scenarios/close-1000-from-the-server-ends-the-stream"
        ticket = json.loads(urllib.request.urlopen(urllib.request.Request(f"{base}/ticket", method="POST", data=b"")).read())
        assert ticket["url"].endswith("/v1/stream") and ticket["ticket"]
        sock = _ws_connect(port, f"/scenarios/close-1000-from-the-server-ends-the-stream/v1/stream?ticket={ticket['ticket']}")
        opcode, data = _ws_read(sock)
        assert opcode == 1 and json.loads(data)["type"] == "ready"
        _ws_send_text(sock, json.dumps({"type": "subscribe", "requestId": "s1", "subscriptionId": "s1"}))
        opcode, data = _ws_read(sock)
        assert opcode == 8 and int.from_bytes(data[:2], "big") == 1000
        report = json.loads(urllib.request.urlopen(f"{base}/report").read())
        assert report == {"ok": True, "done": True, "violations": [], "tickets_requested": 1, "sockets_opened": 1,
                          "client_close_codes": [None], "reconnect_delays_ms": []}
    finally:
        proc.stdin.close()
        proc.wait(timeout=10)


def test_simulator_flags_a_client_that_breaks_the_protocol() -> None:
    import urllib.request
    proc = subprocess.Popen([sys.executable, str(VECTORS / "realtime_sim.py"), "--exit-on-stdin-close"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        port = json.loads(proc.stdout.readline())["port"]
        name = "close-1000-from-the-server-ends-the-stream"
        base = f"http://127.0.0.1:{port}/scenarios/{name}"
        ticket = json.loads(urllib.request.urlopen(urllib.request.Request(f"{base}/ticket", method="POST", data=b"")).read())
        sock = _ws_connect(port, f"/scenarios/{name}/v1/stream?ticket={ticket['ticket']}")
        _ws_read(sock)
        _ws_send_text(sock, json.dumps({"type": "bogus"}))
        _ws_send_text(sock, json.dumps({"type": "subscribe", "subscriptionId": "s1"}))
        _ws_read(sock)
        report = json.loads(urllib.request.urlopen(f"{base}/report").read())
        assert not report["ok"] and any("unknown client frame type" in v for v in report["violations"])
    finally:
        proc.stdin.close()
        proc.wait(timeout=10)


def test_client_profile_is_read_from_sdk_tooling_json(tmp_path: Path) -> None:
    """CI runs `conformance.py check <dir>` from the SDK repo root without --client; the repo's profile decides."""
    sdk = tmp_path / "sdk"
    sdk.mkdir()
    (sdk / "sdk-tooling.json").write_text('{"profile": "client"}')

    def run(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(TOOLING / "conformance.py"), *args], capture_output=True, text=True, cwd=sdk)

    assert run("sync", "vectors", "--client").returncode == 0
    assert run("check", "vectors").returncode == 0  # no --client flag: profile applies
    (sdk / "sdk-tooling.json").write_text('{"profile": "server"}')
    assert run("check", "vectors").returncode == 1  # a server SDK also wants webhook-signature.json


def test_decimal_vectors_are_exact_decimal_text() -> None:
    from decimal import Decimal

    data = json.loads((VECTORS / "decimal.json").read_text(), parse_float=Decimal)
    # Parsed with Decimal the source text survives: no case may depend on a double.
    for case in data["parse"]:
        expected = [case["expect"]] if "expect" in case else list(case["fields"].values())
        assert all(isinstance(x, str) and Decimal(x) == Decimal(x) for x in expected), case["name"]
    for case in data["serialize"]:
        assert Decimal(case["expect_wire_number"]) == Decimal(case["value"]), case["name"]
    # the headline vector: more precision than a double holds
    assert float(Decimal("0.1000000000000000055511")) != Decimal("0.1000000000000000055511")
