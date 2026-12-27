"""CP08 POS webhook, idempotency, timestamp and verifiability tests."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from store_assistant.api.app import create_app
from store_assistant.domain import utcnow
from store_assistant.pos import PosService
from store_assistant.pos.webhook import (
    PosWebhookPayloadError,
    parse_pos_webhook_payload,
    sign_pos_payload,
    verify_pos_signature,
)
from store_assistant.storage.database import Database

SECRET = "pos-webhook-signing-secret-123456"


def _tx(tx_id: str = "T1", ts: str = "2026-12-27T13:00:00+07:00", **overrides):
    data = {
        "transaction_id": tx_id,
        "timestamp": ts,
        "subtotal": 100.0,
        "discount": 0.0,
        "tax": 0.0,
        "total": 100.0,
        "cashier": "Alice",
        "register": "R1",
        "payment_method": "cash",
        "status": "completed",
        "currency": "VND",
        "items": [{"sku": "SKU1", "name": "Milk", "quantity": 1, "unit_price": 100.0}],
    }
    data.update(overrides)
    return data


def _payload(*transactions, store_id: str = "pos-store"):
    return {"store_id": store_id, "transactions": list(transactions)}


def _signed_post(client, payload, *, secret: str = SECRET, idempotency_key: str | None = None, raw: bytes | None = None):
    body = raw if raw is not None else json.dumps(payload).encode("utf-8")
    headers = {
        "X-POS-Signature": sign_pos_payload(secret, body),
        "Content-Type": "application/json",
    }
    if idempotency_key is not None:
        headers["Idempotency-Key"] = idempotency_key
    return client.post("/webhooks/pos", content=body, headers=headers)


def test_signature_helpers_and_parser_direct():
    body = b'{"store_id":"s"}'
    header = sign_pos_payload(SECRET, body)
    assert header.startswith("sha256=") and len(header) == 7 + 64
    assert verify_pos_signature(SECRET, body, header) is True
    assert verify_pos_signature("other-secret", body, header) is False
    assert verify_pos_signature(SECRET, body, None) is False
    assert verify_pos_signature(SECRET, body, header.replace("sha256=", "")) is False
    assert verify_pos_signature(SECRET, body + b"x", header) is False

    parsed = parse_pos_webhook_payload(
        {
            "store_id": "s1",
            "transaction": _tx("SINGLE", ts="2026-12-27T06:00:00Z"),
        },
        now=datetime(2026, 12, 27, 6, 0, 5, tzinfo=timezone.utc),
    )
    assert len(parsed.transactions) == 1
    assert parsed.transactions[0].store_id == "s1"
    assert parsed.transactions[0].timestamp == datetime(2026, 12, 27, 6, 0, tzinfo=timezone.utc)
    assert parsed.transactions[0].subtotal == 100.0

    empty = parse_pos_webhook_payload(
        {"store_id": "s1", "transactions": []}, allow_empty_transactions=True
    )
    assert empty.transactions == [] and empty.received_count == 0

    with pytest.raises(PosWebhookPayloadError):
        parse_pos_webhook_payload([])
    with pytest.raises(PosWebhookPayloadError):
        parse_pos_webhook_payload({"transactions": [_tx()]})  # missing store_id
    with pytest.raises(PosWebhookPayloadError):
        parse_pos_webhook_payload({"store_id": "bad id!", "transactions": [_tx()]})
    with pytest.raises(PosWebhookPayloadError):
        parse_pos_webhook_payload({"store_id": "s1", "transactions": "nope"})
    with pytest.raises(PosWebhookPayloadError):
        parse_pos_webhook_payload({"store_id": "s1", "transactions": []})

    # Boolean and NaN numbers are rejected (not silently coerced).
    bad = parse_pos_webhook_payload(
        {
            "store_id": "s1",
            "transactions": [
                _tx("BAD1", total=True),
                _tx("BAD2", total=float("nan")),
                _tx("GOOD", total=50.0, subtotal=50.0, items=[]),
            ],
        }
    )
    assert [tx.transaction_id for tx in bad.transactions] == ["GOOD"]
    assert {e["code"] for e in bad.errors} == {"invalid_field"}
    assert len(bad.errors) >= 2


def test_pos_webhook_not_configured_and_auth(settings, db):
    app = create_app(settings, db)
    client = TestClient(app)
    body = json.dumps(_payload(_tx())).encode("utf-8")
    resp = client.post("/webhooks/pos", content=body, headers={"X-POS-Signature": sign_pos_payload("anything", body)})
    assert resp.status_code == 503
    assert "not configured" in resp.json()["detail"].lower()

    settings.pos_webhook_secret = SECRET
    app2 = create_app(settings, db)
    client2 = TestClient(app2)
    assert client2.post("/webhooks/pos", content=body).status_code == 401
    assert (
        client2.post(
            "/webhooks/pos", content=body, headers={"X-POS-Signature": sign_pos_payload("wrong-secret", body)}
        ).status_code
        == 401
    )
    assert (
        client2.post(
            "/webhooks/pos", content=body, headers={"X-POS-Signature": "sha256=deadbeef"}
        ).status_code
        == 401
    )
    ok = client2.post("/webhooks/pos", content=body, headers={"X-POS-Signature": sign_pos_payload(SECRET, body)})
    assert ok.status_code == 200, ok.text
    assert ok.json()["store_id"] == "pos-store"
    assert SECRET not in ok.text


def test_pos_webhook_imports_normalizes_timestamps_and_deduplicates(settings, db):
    settings.pos_webhook_secret = SECRET
    app = create_app(settings, db)
    client = TestClient(app)

    payload = _payload(
        _tx("T1", ts="2026-12-27T13:00:00+07:00"),  # -> 06:00 UTC
        _tx("T2", ts="2026-12-27 06:05:00"),  # naive -> UTC warning
    )
    resp = _signed_post(client, payload)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["transactions_received"] == 2
    assert body["transactions_valid"] == 2
    assert body["inserted"] == 2 and body["updated"] == 0 and body["unchanged"] == 0
    assert body["transactions_imported"] == 2
    assert body["idempotent_replay"] is False
    warning_codes = {w["code"] for w in body["warnings"]}
    assert "naive_timestamp_assumed_utc" in warning_codes

    txs = {t.transaction_id: t for t in db.list_pos_transactions(store_id="pos-store")}
    assert txs["T1"].timestamp == datetime(2026, 12, 27, 6, 0, tzinfo=timezone.utc)
    assert txs["T2"].timestamp == datetime(2026, 12, 27, 6, 5, tzinfo=timezone.utc)

    # Retry of the same payload without an idempotency key is still safe.
    again = _signed_post(client, payload)
    assert again.status_code == 200
    body2 = again.json()
    assert body2["inserted"] == 0 and body2["unchanged"] == 2 and body2["updated"] == 0
    assert body2["transactions_imported"] == 0
    assert db.count_pos_transactions("pos-store") == 2

    # Changed content for the same transaction id updates it and audits it.
    changed = _payload(_tx("T1", ts="2026-12-27T13:00:00+07:00", total=95.0, subtotal=100.0))
    updated = _signed_post(client, changed).json()
    assert updated["inserted"] == 0 and updated["updated"] == 1 and updated["unchanged"] == 0
    assert updated["transactions_imported"] == 1
    assert db.get_pos_transaction("pos-store", "T1").total == 95.0
    rules = {f["rule"] for f in db.list_findings(store_id="pos-store")}
    assert "receipt_total_mismatch" in rules
    assert db.count_pos_transactions("pos-store") == 2

    # Duplicate transaction ids inside one payload: first kept, duplicate reported.
    dup_payload = _payload(_tx("T3", total=50.0, subtotal=50.0), _tx("T3", total=50.0, subtotal=50.0))
    dup_resp = _signed_post(client, dup_payload)
    assert dup_resp.status_code == 200
    dup_body = dup_resp.json()
    assert dup_body["duplicates"] == ["T3"]
    assert dup_body["transactions_received"] == 2 and dup_body["transactions_valid"] == 1
    assert dup_body["inserted"] == 1
    assert any(w["code"] == "duplicate_transaction_id" for w in dup_body["warnings"])
    assert db.count_pos_transactions("pos-store") == 3

    # Future timestamps are accepted with an explicit reconciliation warning.
    future_ts = (utcnow() + timedelta(hours=1)).replace(microsecond=0)
    future = _signed_post(
        client,
        _payload(_tx("T4", ts=future_ts.isoformat(), total=20.0, subtotal=20.0)),
    )
    assert future.status_code == 200
    future_warnings = [w for w in future.json()["warnings"] if w["code"] == "future_timestamp"]
    assert future_warnings and future_warnings[0]["skew_seconds"] > 3000


def test_pos_webhook_idempotency_key_replay_and_conflict(settings, db):
    settings.pos_webhook_secret = SECRET
    app = create_app(settings, db)
    client = TestClient(app)
    payload = _payload(_tx("IDEM-1"))
    first = _signed_post(client, payload, idempotency_key="order-42")
    assert first.status_code == 200 and first.json()["idempotent_replay"] is False
    assert first.json()["inserted"] == 1
    assert db.get_pos_webhook_receipt("order-42") is not None

    replay = _signed_post(client, payload, idempotency_key="order-42")
    assert replay.status_code == 200
    assert replay.json()["idempotent_replay"] is True
    assert replay.json()["inserted"] == 1  # cached response
    assert db.count_pos_transactions("pos-store") == 1

    # Different payload with the same key is rejected.
    changed = _signed_post(client, _payload(_tx("IDEM-2")), idempotency_key="order-42")
    assert changed.status_code == 409
    assert db.count_pos_transactions("pos-store") == 1

    # A known idempotency key does not bypass signature authentication.
    body = json.dumps(payload).encode("utf-8")
    unauth = client.post(
        "/webhooks/pos",
        content=body,
        headers={"X-POS-Signature": "sha256=" + "0" * 64, "Idempotency-Key": "order-42"},
    )
    assert unauth.status_code == 401

    too_long = _signed_post(client, _payload(_tx("LONG-KEY")), idempotency_key="k" * 250)
    assert too_long.status_code == 422


def test_pos_webhook_validation_and_size_limits(settings, db, monkeypatch):
    settings.pos_webhook_secret = SECRET
    app = create_app(settings, db)
    client = TestClient(app)

    # Invalid JSON with a valid signature.
    raw = b"{not-json"
    resp = _signed_post(client, None, raw=raw)
    assert resp.status_code == 422
    assert "invalid json" in resp.json()["detail"].lower()

    # Top-level validation failures.
    for bad_payload in (
        {"transactions": [_tx()]},
        {"store_id": "pos-store", "transactions": []},
        {"store_id": "pos-store", "transactions": "nope"},
        {"store_id": "pos-store", "transactions": [_tx(f"T{i}") for i in range(1001)]},
    ):
        r = _signed_post(client, bad_payload)
        assert r.status_code == 422, (bad_payload if not isinstance(bad_payload.get("transactions"), list) else "list", r.text)

    # Partial validation: one bad transaction, one good one.
    partial = _payload(
        _tx("BAD", total="100"),  # wrong type
        _tx("BAD-ITEMS", items=[{"sku": "X", "name": "Y", "quantity": True}]),
        _tx("BAD-CUR", currency="USDT"),
        _tx("GOOD", total=75.0, subtotal=75.0, items=[]),
    )
    partial_resp = _signed_post(client, partial)
    assert partial_resp.status_code == 200, partial_resp.text
    body = partial_resp.json()
    assert body["transactions_valid"] == 1 and body["inserted"] == 1
    assert {e["transaction_id"] for e in body["errors"]} == {"BAD", "BAD-ITEMS", "BAD-CUR"}
    assert db.count_pos_transactions("pos-store") == 1

    # Payload where every transaction is invalid returns 422 with error details.
    all_bad = _signed_post(client, _payload(_tx("BAD", total="abc")))
    assert all_bad.status_code == 422
    assert all_bad.json()["errors"]

    # Oversized body (limit is read from settings per request).
    settings.pos_webhook_max_bytes = 4096
    huge = _payload(*[_tx(f"HUGE-{i}") for i in range(80)])
    huge_resp = _signed_post(client, huge)
    assert huge_resp.status_code == 413
    settings.pos_webhook_max_bytes = 2 * 1024 * 1024

    # Non-object transaction entries are reported.
    mixed = _signed_post(client, {"store_id": "pos-store", "transactions": ["nope", _tx("OK-2")]})
    assert mixed.status_code == 200
    assert mixed.json()["errors"][0]["code"] == "invalid_transaction"


def test_pos_webhook_busy_database_returns_503_and_retry_is_safe(settings, db):
    settings.pos_webhook_secret = SECRET
    app = create_app(settings, db)
    client = TestClient(app)
    payload = _payload(_tx("RETRY-1"))
    original = Database.upsert_pos_transactions

    def busy(self, transactions):
        raise sqlite3.OperationalError("database is locked")

    Database.upsert_pos_transactions = busy
    try:
        failed = _signed_post(client, payload, idempotency_key="retry-key")
    finally:
        Database.upsert_pos_transactions = original
    assert failed.status_code == 503
    assert failed.headers.get("retry-after") == "2"
    assert "busy" in failed.json()["detail"].lower()
    assert db.get_pos_webhook_receipt("retry-key") is None
    assert db.count_pos_transactions("pos-store") == 0

    retried = _signed_post(client, payload, idempotency_key="retry-key")
    assert retried.status_code == 200
    assert retried.json()["inserted"] == 1 and retried.json()["idempotent_replay"] is False
    assert db.count_pos_transactions("pos-store") == 1


def test_audit_verifiability_not_verifiable_then_verifiable_after_webhook(settings, db):
    settings.pos_webhook_secret = SECRET
    app = create_app(settings, db)
    client = TestClient(app)

    # Empty store: nothing is verifiable.
    empty = client.get("/api/pos/reconciliation?store_id=empty-store").json()
    assert empty["status"] == "NOT_VERIFIABLE"
    assert set(empty["reasons"]) == {"no_pos_data", "no_checkout_zone", "no_camera_tracks", "no_events"}
    assert "observational" in empty["note"].lower()
    assert "fraud" in empty["note"].lower()

    demo = client.post(
        "/api/demo/run",
        json={"store_id": "verify-store", "camera_id": "verify-cam", "frames": 40, "fps": 10.0, "create_pos": False},
    )
    assert demo.status_code == 200, demo.text
    demo_body = demo.json()
    run_id = demo_body["run"]["run_id"]
    assert any(f["rule"] == "checkout_without_transaction" for f in demo_body["findings"])

    # No POS data has ever arrived for the store => NOT_VERIFIABLE, annotated findings.
    audit = client.post(
        "/api/pos/audit",
        json={"store_id": "verify-store", "run_id": run_id, "dispatch_alerts": False},
    )
    assert audit.status_code == 200
    audit_body = audit.json()
    assert audit_body["verifiability"]["status"] == "NOT_VERIFIABLE"
    assert "no_pos_data" in audit_body["verifiability"]["reasons"]
    correlation = [f for f in audit_body["findings"] if f["rule"] == "checkout_without_transaction"]
    assert correlation
    for finding in correlation:
        assert finding["metadata"]["verifiability"] == "NOT_VERIFIABLE"
        assert "no_pos_data" in finding["metadata"]["verifiability_reasons"]

    # Import a real-shaped POS transaction at the checkout visit timestamp via webhook.
    events = client.get(
        f"/api/events?store_id=verify-store&run_id={run_id}&event_type=zone_enter&ascending=true"
    ).json()["events"]
    checkout_event = [
        e for e in events if (e.get("metadata") or {}).get("zone_type") == "checkout"
    ][0]
    tx_payload = _payload(
        _tx("VERIFY-1", ts=checkout_event["timestamp"], subtotal=50.0, total=50.0, items=[]),
        store_id="verify-store",
    )
    webhook = _signed_post(client, tx_payload)
    assert webhook.status_code == 200 and webhook.json()["inserted"] == 1

    resolved = client.post(
        "/api/pos/audit",
        json={"store_id": "verify-store", "run_id": run_id, "dispatch_alerts": False},
    )
    assert resolved.status_code == 200
    resolved_body = resolved.json()
    assert resolved_body["findings"] == []
    assert resolved_body["verifiability"]["status"] == "VERIFIABLE"
    assert resolved_body["verifiability"]["pos_data_available"] is True
    assert resolved_body["verifiability"]["matched_transactions"] >= 1
    assert resolved_body["verifiability"]["reasons"] == []

    reconciliation = client.get(
        f"/api/pos/reconciliation?store_id=verify-store&run_id={run_id}"
    ).json()
    assert reconciliation["status"] == "VERIFIABLE"

    # A verifiable missing transaction (POS exists, checkout visit unmatched) is reported as such.
    demo2 = client.post(
        "/api/demo/run",
        json={"store_id": "missing-store", "camera_id": "missing-cam", "frames": 40, "fps": 10.0, "create_pos": False},
    )
    assert demo2.status_code == 200
    run2 = demo2.json()["run"]["run_id"]
    # Import an unrelated old POS transaction so the store has POS data but the run is unmatched.
    _signed_post(
        client,
        _payload(
            _tx("OLD-POS", ts="2026-01-01T00:00:00Z", total=10.0, subtotal=10.0, items=[]),
            store_id="missing-store",
        ),
    )
    audit2 = client.post(
        "/api/pos/audit",
        json={"store_id": "missing-store", "run_id": run2, "dispatch_alerts": False},
    ).json()
    assert any(f["rule"] == "checkout_without_transaction" for f in audit2["findings"])
    assert audit2["verifiability"]["status"] == "VERIFIABLE"
    assert audit2["verifiability"]["checkout_visits_without_transaction"] >= 1
    for finding in audit2["findings"]:
        if finding["rule"] == "checkout_without_transaction":
            assert finding["metadata"]["verifiability"] == "VERIFIABLE"


def test_service_assess_verifiability_reasons_for_missing_zones_and_tracks(db, settings):
    service = PosService(db, settings)
    report = service.assess_verifiability("unknown-store")
    assert report["status"] == "NOT_VERIFIABLE"
    assert "no_pos_data" in report["reasons"]
    assert "no_checkout_zone" in report["reasons"]
    assert isinstance(report["note"], str) and report["note"]
    assert "observational" in report["note"].lower()
