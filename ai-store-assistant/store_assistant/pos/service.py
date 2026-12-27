"""POS import + audit service orchestration."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from store_assistant.alerts.notifier import AlertDispatcher
from store_assistant.config import Settings
from store_assistant.domain import Alert, AuditFinding, iso, parse_datetime, utcnow
from store_assistant.pos.audit import PosAuditor, stable_alert_id
from store_assistant.pos.parser import parse_pos_csv
from store_assistant.storage.database import Database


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
        window = float(window_seconds if window_seconds is not None else self.settings.pos_correlation_window_seconds)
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

        findings = self.auditor.audit_transactions(
            transactions, store_id=store_id, duplicates=(), run_id=run_id
        )
        findings.extend(
            self.auditor.audit_video_correlation(
                transactions,
                tracks,
                events,
                checkout_ids,
                store_id=store_id,
                run_id=run_id,
                camera_id=camera_id,
                window_seconds=window,
                evidence_by_track=evidence_by_track,
            )
        )

        # Re-auditing reconciles previous findings/alerts for the same scope so
        # stale findings (e.g. before POS import) do not linger, while keeping
        # alerts for findings that are unchanged (no notification spam).
        transaction_rules = (
            "receipt_total_mismatch",
            "void_or_refund",
            "zero_or_negative_total",
            "excessive_discount",
            "invalid_line_item",
            "missing_payment_method",
            "unknown_transaction_status",
        )
        correlation_rules = ("checkout_without_transaction", "transaction_without_customer")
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
