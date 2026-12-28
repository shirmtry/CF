"""POS webhook authentication, payload validation, idempotency and reconciliation."""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from store_assistant.config import Settings
from store_assistant.domain import (
    PosItem,
    PosTransaction,
    iso,
    pos_transaction_hash,
    utcnow,
)
from store_assistant.logging_setup import get_logger, sanitize_text
from store_assistant.pos.audit import PosAuditor
from store_assistant.pos.parser import normalize_status, parse_timestamp
from store_assistant.storage.database import Database

logger = get_logger("pos.webhook")

STORE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
TRANSACTION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
MAX_TRANSACTIONS = 1000
MAX_ITEMS = 200
MAX_TEXT = 128
MAX_BODY = 2 * 1024 * 1024


class PosWebhookError(RuntimeError):
    """Base class for POS webhook processing errors."""


class PosWebhookNotConfigured(PosWebhookError):
    pass


class PosWebhookPayloadTooLarge(PosWebhookError):
    pass


class PosWebhookAuthError(PosWebhookError):
    pass


class PosWebhookConflict(PosWebhookError):
    pass


class PosWebhookPayloadError(PosWebhookError):
    def __init__(self, message: str, errors: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.errors = list(errors or [])


def sign_pos_payload(secret: str, body: bytes) -> str:
    """Return the X-POS-Signature header value for a raw body."""
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_pos_signature(secret: str, body: bytes, header_value: str | None) -> bool:
    if not secret or not header_value:
        return False
    provided = header_value.strip()
    if not provided.lower().startswith("sha256="):
        return False
    expected = sign_pos_payload(secret, body)
    return hmac.compare_digest(provided.lower(), expected)


@dataclass(slots=True)
class ParsedPosWebhook:
    store_id: str
    transactions: list[PosTransaction] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[dict[str, Any]] = field(default_factory=list)
    received_count: int = 0


def _problem(index: int, transaction_id: str | None, code: str, message: str) -> dict[str, Any]:
    return {"index": index, "transaction_id": transaction_id, "code": code, "message": message}


def _clean_text(
    raw: Any,
    field_name: str,
    errors: list[dict[str, Any]],
    index: int,
    tx_id: str | None,
    *,
    required: bool = False,
    default: str = "",
    max_length: int = MAX_TEXT,
) -> str:
    if raw is None:
        value = default
    elif isinstance(raw, str):
        value = raw.strip()
    else:
        errors.append(_problem(index, tx_id, "invalid_field", f"{field_name} must be a string"))
        return default
    if not value and required:
        errors.append(_problem(index, tx_id, "missing_field", f"{field_name} is required"))
        return default
    if len(value) > max_length:
        errors.append(
            _problem(index, tx_id, "invalid_field", f"{field_name} exceeds {max_length} characters")
        )
        return default
    if any(ord(ch) < 32 and ch not in "\t" for ch in value) or "\x7f" in value:
        errors.append(_problem(index, tx_id, "invalid_field", f"{field_name} contains control characters"))
        return default
    return value


def _number(
    raw: Any,
    field_name: str,
    errors: list[dict[str, Any]],
    index: int,
    tx_id: str | None,
    *,
    required: bool = False,
    default: float | None = 0.0,
) -> float | None:
    if raw is None:
        if required:
            errors.append(_problem(index, tx_id, "missing_field", f"{field_name} is required"))
        return default
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        errors.append(_problem(index, tx_id, "invalid_field", f"{field_name} must be a JSON number"))
        return default
    value = float(raw)
    if not math.isfinite(value):
        errors.append(_problem(index, tx_id, "invalid_field", f"{field_name} must be finite"))
        return default
    return value


def _parse_timestamp(
    raw: Any,
    errors: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
    index: int,
    tx_id: str | None,
    *,
    now: datetime,
    clock_tolerance_seconds: float,
) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        errors.append(_problem(index, tx_id, "missing_field", "timestamp must be a non-empty string"))
        return None
    text = raw.strip()
    naive = False
    parsed: datetime | None = None
    try:
        iso_text = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
        parsed = datetime.fromisoformat(iso_text)
        if parsed.tzinfo is None:
            naive = True
            parsed = parsed.replace(tzinfo=timezone.utc)
        else:
            parsed = parsed.astimezone(timezone.utc)
    except ValueError:
        try:
            parsed = parse_timestamp(text).astimezone(timezone.utc)
            naive = True
        except ValueError as exc:
            errors.append(_problem(index, tx_id, "invalid_timestamp", str(exc)))
            return None
    if naive:
        warnings.append(
            _problem(
                index,
                tx_id,
                "naive_timestamp_assumed_utc",
                "timestamp has no UTC offset; treated as UTC",
            )
        )
    skew = (parsed - now).total_seconds()
    if skew > float(clock_tolerance_seconds):
        warnings.append(
            {
                **_problem(
                    index,
                    tx_id,
                    "future_timestamp",
                    f"timestamp is {skew:.1f}s ahead of server time",
                ),
                "skew_seconds": round(skew, 3),
            }
        )
    return parsed


def parse_pos_webhook_payload(
    payload: Any,
    *,
    default_store_id: str | None = None,
    now: datetime | None = None,
    clock_tolerance_seconds: float = 300.0,
    allow_empty_transactions: bool = False,
) -> ParsedPosWebhook:
    """Validate a POS webhook JSON payload into normalized PosTransaction objects."""
    current = now or utcnow()
    top_errors: list[dict[str, Any]] = []
    if not isinstance(payload, dict):
        raise PosWebhookPayloadError("Payload must be a JSON object", top_errors)
    store_id = payload.get("store_id") or default_store_id
    if not isinstance(store_id, str) or not STORE_ID_RE.match(store_id.strip()):
        raise PosWebhookPayloadError(
            "store_id is required and must be 1-64 chars of letters, digits, '.', '_' or '-'"
        )
    store_id = store_id.strip()

    raw_transactions = payload.get("transactions")
    if raw_transactions is None and isinstance(payload.get("transaction"), dict):
        raw_transactions = [payload["transaction"]]
    if not isinstance(raw_transactions, list):
        raise PosWebhookPayloadError("transactions must be a list of transaction objects")
    if len(raw_transactions) > MAX_TRANSACTIONS:
        raise PosWebhookPayloadError(f"transactions exceeds the maximum of {MAX_TRANSACTIONS} per request")
    if not raw_transactions and not allow_empty_transactions:
        raise PosWebhookPayloadError("transactions must contain at least one transaction")

    parsed = ParsedPosWebhook(store_id=store_id, received_count=len(raw_transactions))
    seen: set[str] = set()

    for index, raw in enumerate(raw_transactions):
        if not isinstance(raw, dict):
            parsed.errors.append(_problem(index, None, "invalid_transaction", "transaction must be an object"))
            continue
        raw_id = raw.get("transaction_id")
        if not isinstance(raw_id, str) or not raw_id.strip():
            parsed.errors.append(
                _problem(index, None, "missing_field", "transaction_id must be a non-empty string")
            )
            continue
        tx_id = raw_id.strip()
        if not TRANSACTION_ID_RE.match(tx_id):
            parsed.errors.append(
                _problem(
                    index,
                    tx_id,
                    "invalid_field",
                    "transaction_id must be 1-128 chars of letters, digits, '.', '_', ':' or '-'",
                )
            )
            continue
        if tx_id in seen:
            parsed.duplicates.append(tx_id)
            parsed.warnings.append(
                _problem(
                    index,
                    tx_id,
                    "duplicate_transaction_id",
                    "duplicate transaction_id in payload ignored (first occurrence kept)",
                )
            )
            continue

        local_errors: list[dict[str, Any]] = []
        timestamp = _parse_timestamp(
            raw.get("timestamp"),
            local_errors,
            parsed.warnings,
            index,
            tx_id,
            now=current,
            clock_tolerance_seconds=clock_tolerance_seconds,
        )
        total = _number(raw.get("total"), "total", local_errors, index, tx_id, required=True)
        subtotal = _number(raw.get("subtotal"), "subtotal", local_errors, index, tx_id, default=None)
        discount = _number(raw.get("discount"), "discount", local_errors, index, tx_id, default=0.0) or 0.0
        tax = _number(raw.get("tax"), "tax", local_errors, index, tx_id, default=0.0) or 0.0
        cashier = _clean_text(raw.get("cashier"), "cashier", local_errors, index, tx_id)
        register = _clean_text(raw.get("register"), "register", local_errors, index, tx_id)
        payment_method = _clean_text(
            raw.get("payment_method"), "payment_method", local_errors, index, tx_id
        )
        status = normalize_status(raw.get("status"))
        if len(status) > 32:
            local_errors.append(
                _problem(index, tx_id, "invalid_field", "status exceeds 32 characters")
            )
        currency_raw = raw.get("currency")
        if currency_raw is None:
            currency = "VND"
        elif isinstance(currency_raw, str) and CURRENCY_RE.match(currency_raw.strip().upper()):
            currency = currency_raw.strip().upper()
        else:
            local_errors.append(
                _problem(index, tx_id, "invalid_field", "currency must be a 3-letter code such as VND")
            )
            currency = "VND"

        items: list[PosItem] = []
        raw_items = raw.get("items")
        if raw_items is not None and not isinstance(raw_items, list):
            local_errors.append(_problem(index, tx_id, "invalid_field", "items must be a list"))
            raw_items = []
        raw_items = raw_items or []
        if len(raw_items) > MAX_ITEMS:
            local_errors.append(
                _problem(index, tx_id, "invalid_field", f"items exceeds the maximum of {MAX_ITEMS}")
            )
            raw_items = raw_items[:MAX_ITEMS]
        for item_index, raw_item in enumerate(raw_items):
            item_errors_start = len(local_errors)
            if not isinstance(raw_item, dict):
                local_errors.append(
                    _problem(index, tx_id, "invalid_item", f"items[{item_index}] must be an object")
                )
                continue
            sku = _clean_text(raw_item.get("sku"), f"items[{item_index}].sku", local_errors, index, tx_id)
            name = _clean_text(raw_item.get("name"), f"items[{item_index}].name", local_errors, index, tx_id)
            quantity = _number(
                raw_item.get("quantity"),
                f"items[{item_index}].quantity",
                local_errors,
                index,
                tx_id,
                default=1.0,
            )
            unit_price = _number(
                raw_item.get("unit_price"),
                f"items[{item_index}].unit_price",
                local_errors,
                index,
                tx_id,
                default=0.0,
            )
            line_total = _number(
                raw_item.get("line_total"),
                f"items[{item_index}].line_total",
                local_errors,
                index,
                tx_id,
                default=None,
            )
            if len(local_errors) > item_errors_start:
                continue
            qty_value = float(quantity if quantity is not None else 1.0)
            price_value = float(unit_price if unit_price is not None else 0.0)
            line_value = (
                float(line_total) if line_total is not None else round(qty_value * price_value, 6)
            )
            items.append(
                PosItem(
                    sku=sku,
                    name=name,
                    quantity=qty_value,
                    unit_price=price_value,
                    line_total=line_value,
                )
            )

        if local_errors:
            parsed.errors.extend(local_errors)
            continue
        if timestamp is None or total is None:
            continue
        if subtotal is None:
            if items:
                subtotal_value = round(sum(item.line_total for item in items), 6)
            else:
                subtotal_value = round(float(total) + discount - tax, 6)
        else:
            subtotal_value = float(subtotal)
        tx = PosTransaction(
            transaction_id=tx_id,
            store_id=store_id,
            timestamp=timestamp,
            subtotal=subtotal_value,
            discount=float(discount),
            tax=float(tax),
            total=float(total),
            cashier=cashier,
            register=register,
            payment_method=payment_method,
            status=status,
            currency=currency,
            items=items,
        )
        tx.raw_hash = pos_transaction_hash(tx)
        seen.add(tx_id)
        parsed.transactions.append(tx)

    if not parsed.transactions and parsed.errors:
        raise PosWebhookPayloadError("No valid transactions in payload", parsed.errors)
    return parsed


class PosWebhookService:
    """Authenticates, validates, imports and reconciles POS webhook deliveries."""

    def __init__(self, db: Database, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.auditor = PosAuditor(settings)

    def process(
        self,
        body: bytes,
        *,
        signature: str | None,
        idempotency_key: str | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        secret = self.settings.pos_webhook_secret or ""
        if not secret:
            raise PosWebhookNotConfigured(
                "POS webhook is not configured (set STORE_ASSISTANT_POS_WEBHOOK_SECRET)"
            )
        max_bytes = min(int(self.settings.pos_webhook_max_bytes), MAX_BODY)
        if len(body) > max_bytes:
            raise PosWebhookPayloadTooLarge(f"POS webhook payload exceeds {max_bytes} bytes")
        if not verify_pos_signature(secret, body, signature):
            raise PosWebhookAuthError("Invalid or missing POS webhook signature")

        key = (idempotency_key or "").strip() or None
        if key is not None and (len(key) > 200 or any(ord(ch) < 32 or ord(ch) == 127 for ch in key)):
            raise PosWebhookPayloadError("Idempotency-Key must be 1-200 printable characters")

        body_hash = hashlib.sha256(body).hexdigest()
        if key is not None:
            existing = self.db.get_pos_webhook_receipt(key)
            if existing is not None:
                if existing["body_sha256"] != body_hash:
                    raise PosWebhookConflict(
                        "Idempotency-Key was already used with a different payload"
                    )
                response = dict(existing["response"])
                response["idempotent_replay"] = True
                return response

        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise PosWebhookPayloadError("Invalid JSON body") from exc

        current = now or utcnow()
        parsed = parse_pos_webhook_payload(
            payload,
            now=current,
            clock_tolerance_seconds=self.settings.pos_clock_tolerance_seconds,
        )
        store_id = parsed.store_id
        self.db.ensure_store(store_id)

        existing_hashes = self.db.pos_raw_hashes(
            store_id, [tx.transaction_id for tx in parsed.transactions]
        )
        inserted = updated = unchanged = 0
        to_write: list[PosTransaction] = []
        for tx in parsed.transactions:
            old_hash = existing_hashes.get(tx.transaction_id)
            if old_hash is None:
                inserted += 1
                to_write.append(tx)
            elif old_hash == tx.raw_hash:
                unchanged += 1
            else:
                updated += 1
                to_write.append(tx)
        written = self.db.upsert_pos_transactions(to_write) if to_write else 0

        findings = self.auditor.audit_transactions(
            parsed.transactions, store_id=store_id, duplicates=parsed.duplicates
        )
        findings_created = self.db.insert_findings(findings) if findings else 0

        response: dict[str, Any] = {
            "ok": True,
            "store_id": store_id,
            "transactions_received": parsed.received_count,
            "transactions_valid": len(parsed.transactions),
            "transactions_imported": written,
            "inserted": inserted,
            "updated": updated,
            "unchanged": unchanged,
            "duplicates": parsed.duplicates,
            "errors": parsed.errors,
            "warnings": parsed.warnings,
            "findings_created": findings_created,
            "received_at": iso(current),
            "idempotent_replay": False,
        }
        if key is not None:
            stored = self.db.save_pos_webhook_receipt(
                key, body_hash, store_id, response, received_at=iso(current)
            )
            if stored["body_sha256"] != body_hash:
                raise PosWebhookConflict(
                    "Idempotency-Key was concurrently used with a different payload"
                )
            if stored["response"] != response:
                response = dict(stored["response"])
                response["idempotent_replay"] = True
        retention_days = int(self.settings.pos_webhook_receipt_retention_days)
        if retention_days > 0:
            try:
                self.db.prune_pos_webhook_receipts(current - timedelta(days=retention_days))
            except Exception as exc:
                logger.warning(
                    "POS webhook receipt pruning failed: %s",
                    sanitize_text(f"{type(exc).__name__}: {exc}"),
                )
        return response
