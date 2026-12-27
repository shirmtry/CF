"""POS audit rules and video/POS correlation."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

from store_assistant.config import Settings
from store_assistant.domain import (
    AuditFinding,
    PosTransaction,
    ensure_utc,
    parse_datetime,
    utcnow,
)

SALE_STATUSES = frozenset({"completed"})
NON_SALE_STATUSES = frozenset({"void", "refunded"})
KNOWN_STATUSES = frozenset({"completed", "void", "refunded", "pending"})


def stable_finding_id(*parts: Any) -> str:
    payload = "|".join("" if p is None else str(p) for p in parts)
    return "find_" + hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16]


def stable_alert_id(finding_id: str) -> str:
    digest = hashlib.sha1(f"alert|{finding_id}".encode("utf-8")).hexdigest()[:16]
    return f"alert_{digest}"


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _as_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return ensure_utc(value)
    try:
        return parse_datetime(str(value))
    except ValueError:
        return None


def extract_checkout_visits(
    tracks: Sequence[Any],
    zone_events: Sequence[Any],
    checkout_zone_ids: Iterable[str],
) -> list[dict[str, Any]]:
    """Build checkout-zone intervals per track from zone_enter/zone_exit events."""
    checkout_ids = set(checkout_zone_ids)
    if not checkout_ids:
        return []
    track_bounds: dict[int, tuple[datetime | None, datetime | None]] = {}
    for track in tracks:
        track_id = _get(track, "track_id")
        if track_id is None:
            continue
        started = _as_datetime(_get(track, "started_at"))
        ended = _as_datetime(_get(track, "ended_at")) or _as_datetime(_get(track, "last_seen_at")) or started
        track_bounds[int(track_id)] = (started, ended)

    events = sorted(
        (e for e in zone_events if _get(e, "zone_id") in checkout_ids),
        key=lambda e: _as_datetime(_get(e, "timestamp")) or utcnow(),
    )
    open_visits: dict[tuple[int, str], datetime] = {}
    visits: list[dict[str, Any]] = []
    for event in events:
        event_type = _get(event, "event_type")
        track_id = _get(event, "track_id")
        zone_id = _get(event, "zone_id")
        if track_id is None or zone_id is None:
            continue
        ts = _as_datetime(_get(event, "timestamp"))
        if ts is None:
            continue
        key = (int(track_id), str(zone_id))
        if event_type == "zone_enter":
            if key in open_visits:
                # duplicate enter without exit: close the previous interval at this timestamp
                pass
            open_visits[key] = ts
        elif event_type == "zone_exit":
            entered = open_visits.pop(key, None)
            if entered is not None:
                visits.append(
                    {
                        "track_id": int(track_id),
                        "zone_id": str(zone_id),
                        "entered_at": entered,
                        "exited_at": max(entered, ts),
                    }
                )
    for (track_id, zone_id), entered in open_visits.items():
        _, ended = track_bounds.get(track_id, (None, None))
        exit_ts = ended if ended is not None and ended >= entered else entered
        visits.append(
            {
                "track_id": track_id,
                "zone_id": zone_id,
                "entered_at": entered,
                "exited_at": exit_ts,
            }
        )
    visits.sort(key=lambda v: (v["entered_at"], v["track_id"], v["zone_id"]))
    return visits


class PosAuditor:
    """Applies deterministic audit rules to POS transactions and video evidence."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        correlation_window_seconds: float | None = None,
        discount_warn: float | None = None,
        discount_high: float | None = None,
        total_tolerance: float | None = None,
    ) -> None:
        self.settings = settings or Settings()
        self.correlation_window_seconds = float(
            correlation_window_seconds
            if correlation_window_seconds is not None
            else self.settings.pos_correlation_window_seconds
        )
        self.discount_warn = float(
            discount_warn if discount_warn is not None else self.settings.pos_discount_ratio_warn
        )
        self.discount_high = float(
            discount_high if discount_high is not None else self.settings.pos_discount_ratio_high
        )
        self.total_tolerance = float(
            total_tolerance if total_tolerance is not None else self.settings.pos_total_tolerance
        )

    # ------------------------------------------------------------ transaction rules
    def audit_transactions(
        self,
        transactions: Sequence[PosTransaction],
        *,
        store_id: str,
        duplicates: Iterable[str] = (),
        run_id: str | None = None,
        detected_at: datetime | None = None,
    ) -> list[AuditFinding]:
        now = detected_at or utcnow()
        findings: list[AuditFinding] = []
        tol = self.total_tolerance

        seen_dups: set[str] = set()
        for dup in duplicates:
            if not dup or dup in seen_dups:
                continue
            seen_dups.add(dup)
            findings.append(
                AuditFinding(
                    finding_id=stable_finding_id(store_id, "duplicate_transaction", dup),
                    store_id=store_id,
                    rule="duplicate_transaction",
                    severity="high",
                    message=f"Duplicate transaction ID in POS import: {dup}",
                    transaction_id=dup,
                    run_id=run_id,
                    detected_at=now,
                    metadata={"duplicate_transaction_id": dup},
                )
            )

        for tx in transactions:
            tx_store = tx.store_id or store_id
            if tx_store != store_id:
                continue

            items_total = tx.items_total
            subtotal = float(tx.subtotal)
            discount = float(tx.discount)
            tax = float(tx.tax)
            total = float(tx.total)
            expected_total = subtotal - discount + tax
            subtotal_mismatch = bool(tx.items) and abs(subtotal - items_total) > tol
            total_mismatch = abs(expected_total - total) > tol
            if subtotal_mismatch or total_mismatch:
                findings.append(
                    AuditFinding(
                        finding_id=stable_finding_id(store_id, "receipt_total_mismatch", tx.transaction_id),
                        store_id=store_id,
                        rule="receipt_total_mismatch",
                        severity="high",
                        message=(
                            f"Receipt {tx.transaction_id} totals do not add up "
                            f"(items={items_total:.2f}, subtotal={subtotal:.2f}, "
                            f"discount={discount:.2f}, tax={tax:.2f}, total={total:.2f}, "
                            f"expected_total={expected_total:.2f})"
                        ),
                        transaction_id=tx.transaction_id,
                        run_id=run_id,
                        detected_at=now,
                        metadata={
                            "items_total": round(items_total, 4),
                            "subtotal": round(subtotal, 4),
                            "discount": round(discount, 4),
                            "tax": round(tax, 4),
                            "total": round(total, 4),
                            "expected_total": round(expected_total, 4),
                            "tolerance": tol,
                            "subtotal_mismatch": subtotal_mismatch,
                            "total_mismatch": total_mismatch,
                        },
                    )
                )

            if tx.status in NON_SALE_STATUSES:
                findings.append(
                    AuditFinding(
                        finding_id=stable_finding_id(store_id, "void_or_refund", tx.transaction_id),
                        store_id=store_id,
                        rule="void_or_refund",
                        severity="medium",
                        message=f"Transaction {tx.transaction_id} has status '{tx.status}' (amount {total:.2f})",
                        transaction_id=tx.transaction_id,
                        run_id=run_id,
                        detected_at=now,
                        metadata={"status": tx.status, "total": total},
                    )
                )

            if tx.status not in NON_SALE_STATUSES and total <= 0 and (tx.items or subtotal > 0):
                findings.append(
                    AuditFinding(
                        finding_id=stable_finding_id(store_id, "zero_or_negative_total", tx.transaction_id),
                        store_id=store_id,
                        rule="zero_or_negative_total",
                        severity="high",
                        message=f"Transaction {tx.transaction_id} has non-positive total {total:.2f}",
                        transaction_id=tx.transaction_id,
                        run_id=run_id,
                        detected_at=now,
                        metadata={"total": total, "status": tx.status},
                    )
                )

            if subtotal > 0 and discount > 0:
                ratio = discount / subtotal
                if ratio > self.discount_warn:
                    severity = "high" if ratio > self.discount_high else "medium"
                    findings.append(
                        AuditFinding(
                            finding_id=stable_finding_id(store_id, "excessive_discount", tx.transaction_id),
                            store_id=store_id,
                            rule="excessive_discount",
                            severity=severity,
                            message=(
                                f"Transaction {tx.transaction_id} discount ratio {ratio:.1%} exceeds "
                                f"threshold {self.discount_warn:.0%}"
                            ),
                            transaction_id=tx.transaction_id,
                            run_id=run_id,
                            detected_at=now,
                            metadata={
                                "discount": discount,
                                "subtotal": subtotal,
                                "ratio": round(ratio, 4),
                                "warn_threshold": self.discount_warn,
                                "high_threshold": self.discount_high,
                            },
                        )
                    )

            for index, item in enumerate(tx.items):
                if item.quantity <= 0 or item.unit_price < 0 or item.line_total < 0:
                    severity = "high"
                    reason = "non-positive quantity or negative price/line total"
                elif abs(item.quantity * item.unit_price - item.line_total) > tol:
                    severity = "medium"
                    reason = "line total differs from quantity * unit_price"
                else:
                    continue
                findings.append(
                    AuditFinding(
                        finding_id=stable_finding_id(
                            store_id, "invalid_line_item", tx.transaction_id, index, item.sku
                        ),
                        store_id=store_id,
                        rule="invalid_line_item",
                        severity=severity,
                        message=f"Transaction {tx.transaction_id} item #{index} ({item.sku or item.name}): {reason}",
                        transaction_id=tx.transaction_id,
                        run_id=run_id,
                        detected_at=now,
                        metadata={
                            "item_index": index,
                            "sku": item.sku,
                            "name": item.name,
                            "quantity": item.quantity,
                            "unit_price": item.unit_price,
                            "line_total": item.line_total,
                            "expected_line_total": round(item.quantity * item.unit_price, 4),
                            "reason": reason,
                        },
                    )
                )

            if not (tx.payment_method or "").strip():
                findings.append(
                    AuditFinding(
                        finding_id=stable_finding_id(store_id, "missing_payment_method", tx.transaction_id),
                        store_id=store_id,
                        rule="missing_payment_method",
                        severity="low",
                        message=f"Transaction {tx.transaction_id} is missing payment method",
                        transaction_id=tx.transaction_id,
                        run_id=run_id,
                        detected_at=now,
                        metadata={"status": tx.status},
                    )
                )

            if tx.status and tx.status not in KNOWN_STATUSES:
                findings.append(
                    AuditFinding(
                        finding_id=stable_finding_id(store_id, "unknown_transaction_status", tx.transaction_id),
                        store_id=store_id,
                        rule="unknown_transaction_status",
                        severity="low",
                        message=f"Transaction {tx.transaction_id} has unknown status '{tx.status}'",
                        transaction_id=tx.transaction_id,
                        run_id=run_id,
                        detected_at=now,
                        metadata={"status": tx.status},
                    )
                )
        return findings

    # -------------------------------------------------------- video correlation rules
    def audit_video_correlation(
        self,
        transactions: Sequence[PosTransaction],
        tracks: Sequence[Any],
        zone_events: Sequence[Any],
        checkout_zone_ids: Iterable[str],
        *,
        store_id: str,
        run_id: str | None = None,
        camera_id: str | None = None,
        window_seconds: float | None = None,
        evidence_by_track: Mapping[int, str] | None = None,
        detected_at: datetime | None = None,
    ) -> list[AuditFinding]:
        checkout_ids = set(checkout_zone_ids)
        if not checkout_ids:
            return []
        window = timedelta(seconds=float(window_seconds if window_seconds is not None else self.correlation_window_seconds))
        now = detected_at or utcnow()
        evidence_map = dict(evidence_by_track or {})
        findings: list[AuditFinding] = []

        store_txs = [tx for tx in transactions if (tx.store_id or store_id) == store_id]
        sale_txs = [tx for tx in store_txs if tx.status in SALE_STATUSES]
        visits = extract_checkout_visits(tracks, zone_events, checkout_ids)

        matched_transaction_ids: set[str] = set()
        for visit in visits:
            enter = visit["entered_at"]
            exit_ts = visit["exited_at"]
            begin = enter - window
            end = exit_ts + window
            matching = [tx for tx in sale_txs if begin <= tx.timestamp <= end]
            for tx in matching:
                matched_transaction_ids.add(tx.transaction_id)
            if matching:
                continue
            track_id = int(visit["track_id"])
            zone_id = str(visit["zone_id"])
            dwell = max(0.0, (exit_ts - enter).total_seconds())
            findings.append(
                AuditFinding(
                    finding_id=stable_finding_id(
                        store_id,
                        run_id or "",
                        camera_id or "",
                        "checkout_without_transaction",
                        track_id,
                        zone_id,
                        enter.isoformat(),
                    ),
                    store_id=store_id,
                    rule="checkout_without_transaction",
                    severity="high",
                    message=(
                        f"Track {track_id} waited in checkout zone {zone_id} "
                        f"({dwell:.1f}s) with no matching completed POS transaction"
                    ),
                    run_id=run_id,
                    camera_id=camera_id,
                    track_id=track_id,
                    evidence_id=evidence_map.get(track_id),
                    detected_at=now,
                    metadata={
                        "zone_id": zone_id,
                        "entered_at": enter.isoformat(),
                        "exited_at": exit_ts.isoformat(),
                        "dwell_seconds": round(dwell, 3),
                        "window_seconds": window.total_seconds(),
                    },
                )
            )

        for tx in sale_txs:
            if tx.transaction_id in matched_transaction_ids:
                continue
            findings.append(
                AuditFinding(
                    finding_id=stable_finding_id(
                        store_id, run_id or "", "transaction_without_customer", tx.transaction_id
                    ),
                    store_id=store_id,
                    rule="transaction_without_customer",
                    severity="low",
                    message=f"POS transaction {tx.transaction_id} has no matching customer in checkout zones",
                    transaction_id=tx.transaction_id,
                    run_id=run_id,
                    camera_id=camera_id,
                    detected_at=now,
                    metadata={
                        "transaction_timestamp": tx.timestamp.isoformat(),
                        "total": tx.total,
                        "window_seconds": window.total_seconds(),
                    },
                )
            )
        return findings
