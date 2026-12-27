"""POS import + audit service orchestration."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from store_assistant.alerts.notifier import AlertDispatcher
from store_assistant.config import Settings
from store_assistant.domain import Alert, AuditFinding, iso, parse_datetime, utcnow
from store_assistant.pos.audit import SALE_STATUSES, PosAuditor, extract_checkout_visits, stable_alert_id
from store_assistant.pos.parser import parse_pos_csv
from store_assistant.storage.database import Database

CORRELATION_RULES = ("checkout_without_transaction", "transaction_without_customer")
TRANSACTION_RULES = (
    "receipt_total_mismatch",
    "void_or_refund",
    "zero_or_negative_total",
    "excessive_discount",
    "invalid_line_item",
    "missing_payment_method",
    "unknown_transaction_status",
)
VERIFIABILITY_NOTE = (
    "Observational data only; findings require human review and do not establish fraud or criminal conduct."
)


@dataclass(slots=True)
class PosImportResult:
    row_count: int
    transactions_imported: int
    duplicates: list[str] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[dict[str, Any]] = field(default_factory=list)
    findings_created: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "row_count": self.row_count,
            "transactions_imported": self.transactions_imported,
            "duplicates": list(self.duplicates),
            "errors": list(self.errors),
            "warnings": list(self.warnings),
            "findings_created": self.findings_created,
        }


class PosService:
    def __init__(
        self,
        db: Database,
        settings: Settings | None = None,
        *,
        auditor: PosAuditor | None = None,
    ) -> None:
        self.db = db
        self.settings = settings or Settings()
        self.auditor = auditor or PosAuditor(self.settings)

    def import_csv(
        self,
        content: str | bytes,
        store_id: str,
        *,
        default_currency: str = "VND",
    ) -> PosImportResult:
        parsed = parse_pos_csv(content, store_id, default_currency=default_currency)
        self.db.ensure_store(store_id)
        imported = self.db.upsert_pos_transactions(parsed.transactions)
        findings = self.auditor.audit_transactions(
            parsed.transactions,
            store_id=store_id,
            duplicates=parsed.duplicates,
        )
        created = self.db.insert_findings(findings)
        return PosImportResult(
            row_count=parsed.row_count,
            transactions_imported=imported,
            duplicates=parsed.duplicates,
            errors=[e.to_dict() for e in parsed.errors],
            warnings=[w.to_dict() for w in parsed.warnings],
            findings_created=created,
        )

    def _collect_context(
        self,
        store_id: str,
        *,
        run_id: str | None = None,
        camera_id: str | None = None,
        window_seconds: float | None = None,
    ) -> dict[str, Any]:
        window = float(
            window_seconds if window_seconds is not None else self.settings.pos_correlation_window_seconds
        )
        run = self.db.get_run(run_id) if run_id else None
        tracks = self.db.list_tracks(store_id=store_id, camera_id=camera_id, run_id=run_id, limit=5000)
        zones = self.db.list_zones(store_id=store_id, camera_id=camera_id)
        if not zones and camera_id:
            zones = [z for z in self.db.list_zones(store_id=store_id) if z.camera_id == camera_id]
        checkout_ids = {z.zone_id for z in zones if z.zone_type == self.settings.checkout_zone_type}

        start = None
        end = None
        if tracks:
            starts = [parse_datetime(t["started_at"]) for t in tracks]
            ends = [parse_datetime(t["ended_at"]) or parse_datetime(t["started_at"]) for t in tracks]
            starts = [s for s in starts if s is not None]
            ends = [e for e in ends if e is not None]
            if starts and ends:
                start = min(starts) - timedelta(seconds=window * 2)
                end = max(ends) + timedelta(seconds=window * 2)
        if run and start is None:
            run_started = parse_datetime(run["started_at"])
            run_finished = parse_datetime(run["finished_at"]) or run_started
            if run_started:
                start = run_started - timedelta(seconds=window * 2)
                end = (run_finished or run_started) + timedelta(seconds=window * 2)

        transactions = self.db.list_pos_transactions(store_id=store_id, start=start, end=end, limit=10000)
        all_pos_count = self.db.count_pos_transactions(store_id)
        events = self.db.list_events(
            store_id=store_id,
            camera_id=camera_id,
            run_id=run_id,
            limit=5000,
            ascending=True,
        )

        evidence_by_track: dict[int, str] = {}
        evidence_records = self.db.list_evidence(
            store_id=store_id, camera_id=camera_id, run_id=run_id, limit=2000
        )
        for rec in sorted(evidence_records, key=lambda r: r.timestamp):
            if rec.track_id is None:
                continue
            if rec.event_type == "zone_enter" or rec.track_id not in evidence_by_track:
                evidence_by_track[int(rec.track_id)] = rec.evidence_id

        visits = extract_checkout_visits(tracks, events, checkout_ids)
        sale_txs = [
            tx
            for tx in transactions
            if (tx.store_id or store_id) == store_id and tx.status in SALE_STATUSES
        ]
        window_delta = timedelta(seconds=window)
        matched_tx: set[str] = set()
        visits_without_transaction: list[dict[str, Any]] = []
        for visit in visits:
            begin = visit["entered_at"] - window_delta
            end_ts = visit["exited_at"] + window_delta
            matching = [tx for tx in sale_txs if begin <= tx.timestamp <= end_ts]
            for tx in matching:
                matched_tx.add(tx.transaction_id)
            if not matching:
                visits_without_transaction.append(visit)
        unmatched_tx = [tx for tx in sale_txs if tx.transaction_id not in matched_tx]
        return {
            "window": window,
            "run": run,
            "tracks": tracks,
            "zones": zones,
            "checkout_ids": checkout_ids,
            "transactions": transactions,
            "all_pos_count": all_pos_count,
            "events": events,
            "evidence_by_track": evidence_by_track,
            "visits": visits,
            "sale_txs": sale_txs,
            "matched_tx": matched_tx,
            "visits_without_transaction": visits_without_transaction,
            "unmatched_tx": unmatched_tx,
        }

    @staticmethod
    def _verifiability_from_context(
        ctx: dict[str, Any],
        store_id: str,
        *,
        run_id: str | None,
        camera_id: str | None,
    ) -> dict[str, Any]:
        reasons: list[str] = []
        if int(ctx["all_pos_count"]) == 0:
            reasons.append("no_pos_data")
        if not ctx["checkout_ids"]:
            reasons.append("no_checkout_zone")
        if not ctx["tracks"]:
            reasons.append("no_camera_tracks")
        if not ctx["events"]:
            reasons.append("no_events")
        run = ctx.get("run")
        run_status = run.get("status") if isinstance(run, dict) else None
        if run is not None and run_status != "completed":
            reasons.append("run_incomplete")
        status = "VERIFIABLE" if not reasons else "NOT_VERIFIABLE"
        return {
            "store_id": store_id,
            "run_id": run_id,
            "camera_id": camera_id,
            "window_seconds": ctx["window"],
            "status": status,
            "reasons": reasons,
            "pos_data_available": int(ctx["all_pos_count"]) > 0,
            "pos_transactions_total_for_store": int(ctx["all_pos_count"]),
            "pos_transactions_in_window": len(ctx["transactions"]),
            "completed_transactions_in_window": len(ctx["sale_txs"]),
            "camera_tracks": len(ctx["tracks"]),
            "events": len(ctx["events"]),
            "checkout_zones": len(ctx["checkout_ids"]),
            "checkout_visits": len(ctx["visits"]),
            "matched_transactions": len(ctx["matched_tx"]),
            "checkout_visits_without_transaction": len(ctx["visits_without_transaction"]),
            "transactions_without_customer": len(ctx["unmatched_tx"]),
            "note": VERIFIABILITY_NOTE,
        }

    def assess_verifiability(
        self,
        store_id: str,
        *,
        run_id: str | None = None,
        camera_id: str | None = None,
        window_seconds: float | None = None,
    ) -> dict[str, Any]:
        """Report whether POS/video reconciliation is actually possible for this scope."""
        ctx = self._collect_context(
            store_id,
            run_id=run_id,
            camera_id=camera_id,
            window_seconds=window_seconds,
        )
        return self._verifiability_from_context(ctx, store_id, run_id=run_id, camera_id=camera_id)

    def audit_store(
        self,
        store_id: str,
        *,
        run_id: str | None = None,
        camera_id: str | None = None,
        window_seconds: float | None = None,
        dispatcher: AlertDispatcher | None = None,
        dispatch_alerts: bool = True,
    ) -> list[AuditFinding]:
        ctx = self._collect_context(
            store_id,
            run_id=run_id,
            camera_id=camera_id,
            window_seconds=window_seconds,
        )
        window = ctx["window"]
        verifiability = self._verifiability_from_context(
            ctx, store_id, run_id=run_id, camera_id=camera_id
        )
        findings = self.auditor.audit_transactions(
            ctx["transactions"], store_id=store_id, duplicates=(), run_id=run_id
        )
        correlation = self.auditor.audit_video_correlation(
            ctx["transactions"],
            ctx["tracks"],
            ctx["events"],
            ctx["checkout_ids"],
            store_id=store_id,
            run_id=run_id,
            camera_id=camera_id,
            window_seconds=window,
            evidence_by_track=ctx["evidence_by_track"],
        )
        for finding in correlation:
            finding.metadata["verifiability"] = verifiability["status"]
            if verifiability["reasons"]:
                finding.metadata["verifiability_reasons"] = list(verifiability["reasons"])
        findings.extend(correlation)

        # Re-auditing reconciles previous findings/alerts for the same scope so
        # stale findings (e.g. before POS import) do not linger, while keeping
        # alerts for findings that are unchanged (no notification spam).
        transaction_rules = TRANSACTION_RULES
        correlation_rules = CORRELATION_RULES
        stale_ids: list[str] = []
        if run_id:
            stale_ids.extend(self.db.delete_findings(store_id, run_id=run_id))
            tx_ids = {f.transaction_id for f in findings if f.transaction_id}
            if tx_ids:
                stale_ids.extend(
                    self.db.delete_findings(
                        store_id,
                        only_null_run=True,
                        rules=transaction_rules,
                        transaction_ids=tx_ids,
                    )
                )
        else:
            stale_ids.extend(
                self.db.delete_findings(
                    store_id,
                    only_null_run=True,
                    rules=(*transaction_rules, *correlation_rules),
                )
            )
        new_ids = {f.finding_id for f in findings}
        stale_only = set(stale_ids) - new_ids
        if stale_only:
            for alert in self.db.list_alerts(store_id=store_id, limit=5000):
                metadata = alert.get("metadata") or {}
                if metadata.get("finding_id") in stale_only:
                    self.db.delete_alert(alert["alert_id"])

        self.db.insert_findings(findings)
        if dispatch_alerts:
            self._dispatch_findings(findings, dispatcher, camera_id=camera_id, run_id=run_id)
        return findings

    def _dispatch_findings(
        self,
        findings: list[AuditFinding],
        dispatcher: AlertDispatcher | None,
        *,
        camera_id: str | None,
        run_id: str | None,
    ) -> None:
        for finding in findings:
            if finding.severity not in {"high", "critical"}:
                continue
            alert = Alert(
                alert_id=stable_alert_id(finding.finding_id),
                store_id=finding.store_id,
                camera_id=finding.camera_id or camera_id,
                run_id=finding.run_id or run_id,
                rule=finding.rule,
                severity=finding.severity,
                message=finding.message,
                metadata={
                    "finding_id": finding.finding_id,
                    "transaction_id": finding.transaction_id,
                    "track_id": finding.track_id,
                    "evidence_id": finding.evidence_id,
                },
            )
            existing = self.db.get_alert(alert.alert_id)
            self.db.insert_alert(alert)
            if existing is None and dispatcher is not None:
                dispatcher.dispatch(alert)
