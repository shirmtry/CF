from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from store_assistant.alerts import AlertDispatcher, BaseNotifier, NotifierResult
from store_assistant.domain import Alert, Event, PipelineResult, PosItem, PosTransaction, VisitorSession, Zone
from store_assistant.pos import PosAuditor, PosService, extract_checkout_visits, parse_pos_csv
from store_assistant.pos.parser import parse_number

BASE = datetime(2026, 12, 27, 6, 0, 0, tzinfo=timezone.utc)


def test_parse_number_formats():
    assert parse_number("25,000") == 25000.0
    assert parse_number("1,234.56") == 1234.56
    assert parse_number("1.234,56") == 1234.56
    assert parse_number("25.5") == 25.5
    assert parse_number("(10,000)") == -10000.0
    assert parse_number(" 12 000 VND ") == 12000.0
    assert parse_number("") is None
    with pytest.raises(ValueError):
        parse_number("abc")


def test_parse_pos_csv_multi_item_and_duplicates():
    content = """transaction_id,timestamp,store_id,sku,item_name,quantity,unit_price,line_total,subtotal,discount,tax,total,cashier,payment_method,status,currency
T1,2026-12-27 06:00:00,s1,SKU1,Milk,2,10000,20000,30000,0,0,30000,Alice,cash,completed,VND
T1,2026-12-27 06:00:00,s1,SKU2,Bread,1,10000,10000,30000,0,0,30000,Alice,cash,completed,VND
T1,2026-12-27 06:00:00,s1,SKU2,Bread,1,10000,10000,30000,0,0,30000,Alice,cash,completed,VND
T2,2026-12-27 06:01:00,s1,,,,,,5000,0,0,5000,Bob,card,completed,VND
T2,2026-12-27 06:01:00,s1,,,,,,5000,0,0,5000,Bob,card,completed,VND
"""
    parsed = parse_pos_csv(content, "default-store")
    assert parsed.errors == []
    assert parsed.row_count == 5
    assert len(parsed.transactions) == 2
    t1, t2 = parsed.transactions
    assert t1.transaction_id == "T1" and t1.store_id == "s1"
    assert len(t1.items) == 2
    assert t1.items_total == 30000.0 and t1.subtotal == 30000.0 and t1.total == 30000.0
    assert t1.cashier == "Alice" and t1.status == "completed"
    assert t2.transaction_id == "T2" and t2.items == []
    assert t2.subtotal == 5000.0 and t2.total == 5000.0
    assert parsed.duplicates == ["T1", "T2"]
    assert len(parsed.warnings) == 2


def test_parse_pos_csv_transaction_level_duplicates():
    content = """transaction_id,timestamp,total,payment_method,status
T1,2026-12-27 06:00:00,100,cash,completed
T1,2026-12-27 06:00:00,100,cash,completed
T2,2026-12-27 06:01:00,"1,500",card,paid
"""
    parsed = parse_pos_csv(content, "s1")
    assert len(parsed.transactions) == 2
    assert parsed.duplicates == ["T1"]
    t1, t2 = parsed.transactions
    assert t1.total == 100.0 and t1.subtotal == 100.0 and t1.status == "completed"
    assert t2.total == 1500.0 and t2.status == "completed"
    assert t2.store_id == "s1"


def test_parse_pos_csv_row_errors_and_header_errors():
    content = """transaction_id,timestamp,total
T1,not-a-date,100
,2026-12-27 06:00:00,100
T2,2026-12-27 06:00:00,abc
T3,2026-12-27 06:00:00,25000
"""
    parsed = parse_pos_csv(content, "s1")
    assert len(parsed.transactions) == 1
    assert parsed.transactions[0].transaction_id == "T3"
    assert parsed.row_count == 4
    assert len(parsed.errors) == 3
    assert {e.row for e in parsed.errors} == {2, 3, 4}

    missing = parse_pos_csv("foo,bar\n1,2\n", "s1")
    assert missing.transactions == []
    assert "transaction_id" in missing.errors[0].message

    empty = parse_pos_csv("", "s1")
    assert empty.errors and empty.transactions == []


def test_parse_pos_csv_semicolon_date_time_and_vietnamese_status():
    content = """transaction_id;date;time;sku;item_name;quantity;unit_price;total;status;payment_method
T9;27/12/2026;06:05:00;SKU9;Tea;2;25000;50000;hủy;cash
T10;2026-12-27;06:06:00;SKU10;Coffee;1;30000;30000;refunded;cash
"""
    parsed = parse_pos_csv(content, "s1")
    assert parsed.errors == []
    t9, t10 = parsed.transactions
    assert t9.timestamp == datetime(2026, 12, 27, 6, 5, 0, tzinfo=timezone.utc)
    assert t9.subtotal == 50000.0 and t9.total == 50000.0
    assert t9.status == "hủy"  # unknown statuses pass through as-is
    assert t10.status == "refunded"
    assert t10.timestamp == datetime(2026, 12, 27, 6, 6, 0, tzinfo=timezone.utc)


def _tx(tx_id="T1", **kwargs):
    defaults = dict(
        transaction_id=tx_id,
        store_id="s1",
        timestamp=BASE,
        total=95.0,
        subtotal=100.0,
        discount=10.0,
        tax=5.0,
        payment_method="cash",
        status="completed",
        items=[PosItem("SKU1", "Milk", 2, 50.0, 100.0)],
    )
    defaults.update(kwargs)
    return PosTransaction(**defaults)


def test_pos_auditor_transaction_rules():
    auditor = PosAuditor()
    good = _tx("GOOD")
    assert auditor.audit_transactions([good], store_id="s1") == []

    mismatch = _tx("MISMATCH", total=90.0)
    findings = auditor.audit_transactions([mismatch], store_id="s1")
    assert [(f.rule, f.severity) for f in findings] == [("receipt_total_mismatch", "high")]
    assert findings[0].metadata["expected_total"] == pytest.approx(95.0)

    high_discount = _tx("HD", discount=60.0, tax=0.0, total=40.0)
    findings = auditor.audit_transactions([high_discount], store_id="s1")
    assert [(f.rule, f.severity) for f in findings] == [("excessive_discount", "high")]

    medium_discount = _tx("MD", discount=40.0, tax=0.0, total=60.0)
    findings = auditor.audit_transactions([medium_discount], store_id="s1")
    assert [(f.rule, f.severity) for f in findings] == [("excessive_discount", "medium")]

    void = _tx("VOID", status="void", discount=0.0, tax=0.0, total=100.0)
    findings = auditor.audit_transactions([void], store_id="s1")
    assert [(f.rule, f.severity) for f in findings] == [("void_or_refund", "medium")]

    zero = _tx("ZERO", discount=100.0, tax=0.0, total=0.0)
    findings = auditor.audit_transactions([zero], store_id="s1")
    rules = {f.rule for f in findings}
    assert "zero_or_negative_total" in rules
    assert "excessive_discount" in rules

    bad_item = PosTransaction(
        transaction_id="BAD",
        store_id="s1",
        timestamp=BASE,
        total=100.0,
        subtotal=100.0,
        payment_method="cash",
        items=[PosItem("X", "X", -1, 100.0, -100.0)],
    )
    findings = auditor.audit_transactions([bad_item], store_id="s1")
    bad = [f for f in findings if f.rule == "invalid_line_item"]
    # line_total -100 -> items_total -100 vs subtotal 100 mismatch too
    assert bad and bad[0].severity == "high"

    arithmetic = _tx(
        "ARITH",
        subtotal=25.0,
        discount=0.0,
        tax=0.0,
        total=25.0,
        items=[PosItem("X", "X", 2, 10.0, 25.0)],
    )
    findings = auditor.audit_transactions([arithmetic], store_id="s1")
    assert [(f.rule, f.severity) for f in findings] == [("invalid_line_item", "medium")]

    missing_pay = _tx("NOPAY", payment_method="")
    findings = auditor.audit_transactions([missing_pay], store_id="s1")
    assert [(f.rule, f.severity) for f in findings] == [("missing_payment_method", "low")]

    unknown = _tx("WEIRD", status="mystery")
    findings = auditor.audit_transactions([unknown], store_id="s1")
    assert [(f.rule, f.severity) for f in findings] == [("unknown_transaction_status", "low")]

    other_store = _tx("OTHER", store_id="s2")
    assert auditor.audit_transactions([other_store], store_id="s1") == []


def test_pos_auditor_duplicates_and_deterministic_ids():
    auditor = PosAuditor()
    findings = auditor.audit_transactions([], store_id="s1", duplicates=["T1", "T1"])
    assert len(findings) == 1
    assert findings[0].rule == "duplicate_transaction" and findings[0].severity == "high"

    tx = _tx("DET", total=90.0)
    first = auditor.audit_transactions([tx], store_id="s1")
    second = auditor.audit_transactions([tx], store_id="s1")
    assert [f.finding_id for f in first] == [f.finding_id for f in second]


def test_extract_checkout_visits_open_and_closed():
    tracks = [
        {"track_id": 1, "started_at": BASE, "ended_at": BASE + timedelta(seconds=20)},
        {"track_id": 2, "started_at": BASE + timedelta(seconds=3), "ended_at": BASE + timedelta(seconds=12)},
    ]
    events = [
        Event("zone_enter", "s1", "c1", BASE + timedelta(seconds=2), 2, track_id=1, zone_id="zc"),
        Event("zone_exit", "s1", "c1", BASE + timedelta(seconds=8), 8, track_id=1, zone_id="zc"),
        Event("zone_enter", "s1", "c1", BASE + timedelta(seconds=10), 10, track_id=1, zone_id="zc"),
        Event("zone_enter", "s1", "c1", BASE + timedelta(seconds=5), 5, track_id=2, zone_id="zc"),
        Event("zone_enter", "s1", "c1", BASE + timedelta(seconds=6), 6, track_id=2, zone_id="other"),
    ]
    visits = extract_checkout_visits(tracks, events, {"zc"})
    assert len(visits) == 3
    assert [(v["track_id"], v["entered_at"], v["exited_at"]) for v in visits] == [
        (1, BASE + timedelta(seconds=2), BASE + timedelta(seconds=8)),
        (2, BASE + timedelta(seconds=5), BASE + timedelta(seconds=12)),
        (1, BASE + timedelta(seconds=10), BASE + timedelta(seconds=20)),
    ]
    assert extract_checkout_visits(tracks, events, set()) == []


def _tracks():
    return [
        {"track_id": 1, "started_at": BASE, "ended_at": BASE + timedelta(seconds=20)},
        {"track_id": 2, "started_at": BASE + timedelta(seconds=30), "ended_at": BASE + timedelta(seconds=40)},
    ]


def _zone_events():
    return [
        Event("zone_enter", "s1", "c1", BASE + timedelta(seconds=5), 5, track_id=1, zone_id="z1"),
        Event("zone_exit", "s1", "c1", BASE + timedelta(seconds=10), 10, track_id=1, zone_id="z1"),
        Event("zone_enter", "s1", "c1", BASE + timedelta(seconds=32), 32, track_id=2, zone_id="z1"),
        Event("zone_exit", "s1", "c1", BASE + timedelta(seconds=38), 38, track_id=2, zone_id="z1"),
    ]


def _sale(tx_id: str, offset_seconds: float, **kwargs):
    return PosTransaction(
        transaction_id=tx_id,
        store_id="s1",
        timestamp=BASE + timedelta(seconds=offset_seconds),
        total=kwargs.pop("total", 100.0),
        subtotal=kwargs.pop("subtotal", 100.0),
        payment_method="cash",
        items=[PosItem("A", "A", 1, 100.0, 100.0)],
        **kwargs,
    )


def test_audit_video_correlation_rules():
    auditor = PosAuditor(correlation_window_seconds=2.0)
    tracks = _tracks()
    events = _zone_events()

    matched = [_sale("T1", 8), _sale("T2", 35)]
    assert (
        auditor.audit_video_correlation(
            matched, tracks, events, {"z1"}, store_id="s1", run_id="run-1", camera_id="c1"
        )
        == []
    )

    none = auditor.audit_video_correlation(
        [], tracks, events, {"z1"}, store_id="s1", run_id="run-1", camera_id="c1", evidence_by_track={1: "ev-1"}
    )
    assert [(f.rule, f.severity, f.track_id) for f in none] == [
        ("checkout_without_transaction", "high", 1),
        ("checkout_without_transaction", "high", 2),
    ]
    assert none[0].evidence_id == "ev-1" and none[1].evidence_id is None

    only_first = auditor.audit_video_correlation(
        [_sale("T1", 8)], tracks, events, {"z1"}, store_id="s1", run_id="run-1"
    )
    assert [(f.rule, f.track_id) for f in only_first] == [("checkout_without_transaction", 2)]

    outside = auditor.audit_video_correlation(
        [_sale("T9", 100)], tracks, events, {"z1"}, store_id="s1", run_id="run-1"
    )
    assert [f.rule for f in outside].count("checkout_without_transaction") == 2
    assert [f.rule for f in outside].count("transaction_without_customer") == 1

    void = auditor.audit_video_correlation(
        [_sale("V1", 8, status="void"), _sale("T2", 35)],
        tracks,
        events,
        {"z1"},
        store_id="s1",
        run_id="run-1",
    )
    assert [(f.rule, f.track_id) for f in void] == [("checkout_without_transaction", 1)]

    bridged = auditor.audit_video_correlation(
        [_sale("T3", 3), _sale("T4", 35)],
        tracks,
        events,
        {"z1"},
        store_id="s1",
        run_id="run-1",
        window_seconds=2.0,
    )
    assert bridged == []
    assert (
        auditor.audit_video_correlation(
            matched, tracks, events, set(), store_id="s1", run_id="run-1"
        )
        == []
    )


class RecordingNotifier(BaseNotifier):
    channel = "recording"

    def __init__(self) -> None:
        self.alerts: list[Alert] = []

    @property
    def enabled(self) -> bool:
        return True

    def send(self, alert: Alert) -> NotifierResult:
        self.alerts.append(alert)
        return NotifierResult(self.channel, True, 200, 1)


def test_pos_service_import_and_audit_reconciles(db, settings):
    db.upsert_zone(
        Zone(
            zone_id="zc",
            store_id="s1",
            camera_id="c1",
            name="Checkout",
            zone_type="checkout",
            polygon=[(0.5, 0.5), (1, 0.5), (1, 1), (0.5, 1)],
        )
    )
    db.upsert_tracks(
        [
            VisitorSession(
                run_id="run-1",
                store_id="s1",
                camera_id="c1",
                track_id=1,
                label="person",
                started_at=BASE,
                first_frame=0,
                last_seen_at=BASE + timedelta(seconds=20),
                last_frame=200,
                hits=100,
                avg_confidence=0.9,
                ended_at=BASE + timedelta(seconds=20),
                zones_visited=["zc"],
            )
        ]
    )
    db.insert_events(
        [
            Event("zone_enter", "s1", "c1", BASE + timedelta(seconds=5), 50, track_id=1, zone_id="zc", run_id="run-1"),
            Event("zone_exit", "s1", "c1", BASE + timedelta(seconds=12), 120, track_id=1, zone_id="zc", run_id="run-1", metadata={"dwell_ms": 7000.0}),
        ]
    )
    db.upsert_run(
        PipelineResult(
            run_id="run-1", store_id="s1", camera_id="c1", source="test", status="completed",
            started_at=BASE, finished_at=BASE + timedelta(seconds=25),
        )
    )

    notifier = RecordingNotifier()
    dispatcher = AlertDispatcher([notifier])
    service = PosService(db, settings)

    csv_content = """transaction_id,timestamp,sku,item_name,quantity,unit_price,line_total,subtotal,total,payment_method,status
T1,2026-12-27 06:00:08,SKU1,Milk,1,100,100,100,100,cash,completed
T2,2026-12-27 06:00:09,SKU2,Bread,1,50,50,50,999,cash,completed
T2,2026-12-27 06:00:09,SKU2,Bread,1,50,50,50,999,cash,completed
"""
    imported = service.import_csv(csv_content, "s1")
    assert imported.transactions_imported == 2
    assert imported.duplicates == ["T2"]
    assert imported.findings_created >= 2  # duplicate + mismatch
    assert {f["rule"] for f in db.list_findings(store_id="s1")} == {
        "duplicate_transaction",
        "receipt_total_mismatch",
    }

    findings = service.audit_store(
        "s1", run_id="run-1", camera_id="c1", dispatcher=dispatcher, dispatch_alerts=True
    )
    rules_run = {f.rule for f in findings}
    assert rules_run == {"receipt_total_mismatch"}
    assert "duplicate_transaction" in {f["rule"] for f in db.list_findings(store_id="s1")}
    assert {f["rule"] for f in db.list_findings(store_id="s1", run_id="run-1")} == {
        "receipt_total_mismatch"
    }
    assert len([a for a in notifier.alerts if a.rule == "receipt_total_mismatch"]) == 1

    # Re-audit is idempotent and does not duplicate alerts/findings.
    count_before = len(db.list_findings(store_id="s1"))
    service.audit_store(
        "s1", run_id="run-1", camera_id="c1", dispatcher=dispatcher, dispatch_alerts=True
    )
    assert len(db.list_findings(store_id="s1")) == count_before
    assert len([a for a in notifier.alerts if a.rule == "receipt_total_mismatch"]) == 1

    # A run with a checkout visitor and no POS transaction raises a correlation
    # finding + alert; importing a matching transaction later clears both.
    db.upsert_zone(
        Zone(
            zone_id="zc2",
            store_id="s2",
            camera_id="c1",
            name="Checkout",
            zone_type="checkout",
            polygon=[(0.5, 0.5), (1, 0.5), (1, 1), (0.5, 1)],
        )
    )
    db.upsert_tracks(
        [
            VisitorSession(
                run_id="run-2",
                store_id="s2",
                camera_id="c1",
                track_id=2,
                label="person",
                started_at=BASE,
                first_frame=0,
                last_seen_at=BASE + timedelta(seconds=20),
                last_frame=200,
                hits=100,
                avg_confidence=0.9,
                ended_at=BASE + timedelta(seconds=20),
                zones_visited=["zc2"],
            )
        ]
    )
    db.insert_events(
        [
            Event("zone_enter", "s2", "c1", BASE + timedelta(seconds=5), 50, track_id=2, zone_id="zc2", run_id="run-2"),
            Event("zone_exit", "s2", "c1", BASE + timedelta(seconds=12), 120, track_id=2, zone_id="zc2", run_id="run-2", metadata={"dwell_ms": 7000.0}),
        ]
    )
    db.upsert_run(
        PipelineResult(
            run_id="run-2", store_id="s2", camera_id="c1", source="test", status="completed",
            started_at=BASE, finished_at=BASE + timedelta(seconds=25),
        )
    )
    no_pos = service.audit_store(
        "s2", run_id="run-2", camera_id="c1", dispatcher=dispatcher, dispatch_alerts=True
    )
    assert [f.rule for f in no_pos] == ["checkout_without_transaction"]
    assert len(db.list_alerts(store_id="s2")) == 1

    service.import_csv(
        "transaction_id,timestamp,total,payment_method,status\n"
        "T8,2026-12-27 06:00:08,100,cash,completed\n",
        "s2",
    )
    resolved = service.audit_store(
        "s2", run_id="run-2", camera_id="c1", dispatcher=dispatcher, dispatch_alerts=True
    )
    assert resolved == []
    assert db.list_findings(store_id="s2", run_id="run-2") == []
    assert db.list_alerts(store_id="s2") == []
