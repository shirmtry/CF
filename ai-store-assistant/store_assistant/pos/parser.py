"""CSV POS import parser with flexible headers and line-item grouping."""

from __future__ import annotations

import csv
import io
import re
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from store_assistant.domain import PosItem, PosTransaction, parse_datetime, utcnow

COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "transaction_id": (
        "transaction_id",
        "transactionid",
        "receipt_id",
        "receipt",
        "order_id",
        "order",
        "invoice_id",
        "invoice",
        "bill_id",
        "bill",
        "ma_hd",
        "ma_giao_dich",
    ),
    "timestamp": (
        "timestamp",
        "datetime",
        "created_at",
        "transaction_time",
        "ngay_gio",
        "thoi_gian",
        "purchased_at",
    ),
    "date": ("date", "ngay", "transaction_date"),
    "time": ("time", "gio", "transaction_hour"),
    "store_id": ("store_id", "store", "shop_id", "branch_id", "ma_cua_hang"),
    "sku": ("sku", "product_id", "item_code", "product_code", "ma_hang", "ma_sp"),
    "item_name": ("item_name", "product_name", "name", "item", "product", "ten_hang", "ten_sp"),
    "quantity": ("quantity", "qty", "so_luong", "sl"),
    "unit_price": ("unit_price", "price", "don_gia", "gia"),
    "line_total": ("line_total", "item_total", "amount", "thanh_tien"),
    "subtotal": ("subtotal", "sub_total", "tam_tinh"),
    "discount": ("discount", "discount_amount", "giam_gia", "chiet_khau"),
    "tax": ("tax", "vat", "thue"),
    "total": ("total", "total_amount", "grand_total", "tong_tien", "thanh_toan"),
    "cashier": ("cashier", "cashier_name", "staff", "employee", "thu_ngan", "nhan_vien"),
    "register": ("register", "register_id", "pos_id", "terminal", "terminal_id", "quay", "may_pos"),
    "payment_method": ("payment_method", "payment", "payment_type", "phuong_thuc", "hinh_thuc_tt"),
    "status": ("status", "state", "trang_thai"),
    "currency": ("currency", "tien_te"),
}

_STATUS_MAP = {
    "completed": "completed",
    "complete": "completed",
    "paid": "completed",
    "success": "completed",
    "successful": "completed",
    "ok": "completed",
    "done": "completed",
    "void": "void",
    "voided": "void",
    "cancelled": "void",
    "canceled": "void",
    "cancel": "void",
    "refund": "refunded",
    "refunded": "refunded",
    "return": "refunded",
    "returned": "refunded",
    "pending": "pending",
}

_NUMBER_RE = re.compile(r"[^0-9,.\-+]")


@dataclass(slots=True)
class PosParseIssue:
    row: int | None
    message: str
    severity: str = "error"

    def to_dict(self) -> dict[str, Any]:
        return {"row": self.row, "message": self.message, "severity": self.severity}


@dataclass(slots=True)
class PosParseResult:
    transactions: list[PosTransaction] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    errors: list[PosParseIssue] = field(default_factory=list)
    warnings: list[PosParseIssue] = field(default_factory=list)
    row_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "transactions": [tx.to_dict() for tx in self.transactions],
            "duplicates": list(self.duplicates),
            "errors": [e.to_dict() for e in self.errors],
            "warnings": [w.to_dict() for w in self.warnings],
            "row_count": self.row_count,
        }


def _normalize_header(value: str) -> str:
    cleaned = value.strip().lower().lstrip("\ufeff")
    cleaned = re.sub(r"[\s\-.]+", "_", cleaned)
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return cleaned


def _decode(content: str | bytes) -> str:
    if isinstance(content, str):
        return content.lstrip("\ufeff")
    for encoding in ("utf-8-sig", "utf-8", "cp1258", "latin-1"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return content.decode("utf-8", errors="replace")


def _detect_delimiter(text: str) -> str:
    first_line = next((line for line in text.splitlines() if line.strip()), "")
    if not first_line:
        return ","
    counts = {delim: first_line.count(delim) for delim in (",", ";", "\t", "|")}
    best = max(counts, key=counts.get)
    return best if counts[best] > 0 else ","


def _resolve_headers(headers: list[str]) -> dict[str, int]:
    normalized = [_normalize_header(h) for h in headers]
    mapping: dict[str, int] = {}
    for canonical, aliases in COLUMN_ALIASES.items():
        for alias in aliases:
            if alias in normalized:
                mapping[canonical] = normalized.index(alias)
                break
    return mapping


def parse_number(value: Any) -> float | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    negative = text.startswith("(") and text.endswith(")")
    cleaned = _NUMBER_RE.sub("", text)
    if cleaned in {"", "-", "+", ".", ","}:
        raise ValueError(f"Invalid number: {value!r}")
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        if re.fullmatch(r"[+-]?\d{1,3}(,\d{3})+", cleaned):
            cleaned = cleaned.replace(",", "")
        else:
            cleaned = cleaned.replace(",", ".")
    try:
        number = float(cleaned)
    except ValueError as exc:
        raise ValueError(f"Invalid number: {value!r}") from exc
    if negative:
        number = -abs(number)
    return number


def parse_timestamp(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value or "").strip()
    if not text:
        raise ValueError("Missing timestamp")
    try:
        return parse_datetime(text) or utcnow()
    except ValueError:
        pass
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y %H:%M",
        "%d/%m/%Y",
        "%Y/%m/%d %H:%M:%S",
        "%Y/%m/%d %H:%M",
        "%Y/%m/%d",
        "%d-%m-%Y %H:%M:%S",
        "%d-%m-%Y %H:%M",
        "%d-%m-%Y",
        "%Y%m%d%H%M%S",
    ):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    raise ValueError(f"Unsupported timestamp: {value!r}")


def normalize_status(value: Any) -> str:
    text = str(value or "").strip().lower().replace(" ", "_")
    if not text:
        return "completed"
    return _STATUS_MAP.get(text, text)


def _cell(row: list[str], mapping: dict[str, int], key: str) -> str:
    idx = mapping.get(key)
    if idx is None or idx >= len(row):
        return ""
    return (row[idx] or "").strip()


def parse_pos_csv(
    content: str | bytes,
    store_id: str,
    *,
    default_currency: str = "VND",
) -> PosParseResult:
    """Parse a POS CSV export.

    Supports one row per item (transaction fields repeated) and one row per
    transaction. Returns transactions plus duplicate IDs and row-level errors.
    """
    result = PosParseResult()
    if not store_id or not store_id.strip():
        result.errors.append(PosParseIssue(None, "store_id is required"))
        return result
    default_store = store_id.strip()
    text = _decode(content)
    if not text.strip():
        result.errors.append(PosParseIssue(None, "CSV content is empty"))
        return result

    reader = csv.reader(io.StringIO(text), delimiter=_detect_delimiter(text))
    rows = list(reader)
    if not rows:
        result.errors.append(PosParseIssue(None, "CSV content is empty"))
        return result
    header = rows[0]
    mapping = _resolve_headers(header)
    if "transaction_id" not in mapping:
        result.errors.append(PosParseIssue(1, "Missing required column: transaction_id"))
        return result
    has_timestamp = "timestamp" in mapping or "date" in mapping
    if not has_timestamp:
        result.errors.append(PosParseIssue(1, "Missing required column: timestamp (or date)"))
        return result
    item_columns_present = any(
        key in mapping for key in ("sku", "item_name", "quantity", "unit_price", "line_total")
    )

    groups: "OrderedDict[tuple[str, str], dict[str, Any]]" = OrderedDict()
    duplicate_ids: list[str] = []
    duplicate_set: set[str] = set()

    def flag_duplicate(tx_id: str, row_num: int, message: str) -> None:
        if tx_id not in duplicate_set:
            duplicate_set.add(tx_id)
            duplicate_ids.append(tx_id)
        result.warnings.append(PosParseIssue(row_num, message, severity="warning"))

    for row_num, row in enumerate(rows[1:], start=2):
        if not any((cell or "").strip() for cell in row):
            continue
        result.row_count += 1
        tx_id = _cell(row, mapping, "transaction_id")
        if not tx_id:
            result.errors.append(PosParseIssue(row_num, "Missing transaction_id"))
            continue
        row_store = _cell(row, mapping, "store_id") or default_store
        key = (row_store, tx_id)

        raw_ts = _cell(row, mapping, "timestamp")
        if not raw_ts:
            date_part = _cell(row, mapping, "date")
            time_part = _cell(row, mapping, "time")
            raw_ts = f"{date_part} {time_part}".strip() if date_part else ""
        try:
            timestamp = parse_timestamp(raw_ts)
        except ValueError as exc:
            result.errors.append(PosParseIssue(row_num, f"{tx_id}: {exc}"))
            continue

        has_item_values = item_columns_present and any(
            _cell(row, mapping, field_name)
            for field_name in ("sku", "item_name", "quantity", "unit_price", "line_total")
        )

        group = groups.get(key)
        if group is None:
            try:
                subtotal = parse_number(_cell(row, mapping, "subtotal"))
                discount = parse_number(_cell(row, mapping, "discount")) or 0.0
                tax = parse_number(_cell(row, mapping, "tax")) or 0.0
                total = parse_number(_cell(row, mapping, "total"))
            except ValueError as exc:
                result.errors.append(PosParseIssue(row_num, f"{tx_id}: {exc}"))
                continue
            group = {
                "transaction_id": tx_id,
                "store_id": row_store,
                "timestamp": timestamp,
                "cashier": _cell(row, mapping, "cashier"),
                "register": _cell(row, mapping, "register"),
                "payment_method": _cell(row, mapping, "payment_method"),
                "status": normalize_status(_cell(row, mapping, "status")),
                "currency": _cell(row, mapping, "currency") or default_currency,
                "subtotal": subtotal,
                "discount": discount,
                "tax": tax,
                "total": total,
                "items": [],
                "item_keys": set(),
            }
            groups[key] = group
            if not has_item_values and any(
                key_name in mapping for key_name in ("sku", "item_name", "quantity", "unit_price", "line_total")
            ):
                # transaction-level duplicate detection is handled when group exists
                pass
        else:
            if not has_item_values:
                flag_duplicate(tx_id, row_num, f"Duplicate transaction row ignored: {tx_id}")
                continue
            existing_ts = group["timestamp"]
            if abs((timestamp - existing_ts).total_seconds()) > 1e-6:
                result.warnings.append(
                    PosParseIssue(row_num, f"{tx_id}: conflicting timestamp on continuation row; keeping first")
                )
            row_total = None
            try:
                row_total = parse_number(_cell(row, mapping, "total"))
            except ValueError:
                pass
            if row_total is not None and group["total"] is not None and abs(row_total - group["total"]) > 1e-6:
                result.warnings.append(
                    PosParseIssue(row_num, f"{tx_id}: conflicting total on continuation row; keeping first")
                )

        if has_item_values:
            try:
                sku = _cell(row, mapping, "sku")
                name = _cell(row, mapping, "item_name")
                quantity = parse_number(_cell(row, mapping, "quantity"))
                unit_price = parse_number(_cell(row, mapping, "unit_price"))
                line_total = parse_number(_cell(row, mapping, "line_total"))
            except ValueError as exc:
                result.errors.append(PosParseIssue(row_num, f"{tx_id}: {exc}"))
                continue
            quantity = 1.0 if quantity is None else quantity
            unit_price = 0.0 if unit_price is None else unit_price
            if line_total is None:
                line_total = quantity * unit_price
            item_key = (sku, name, round(quantity, 6), round(unit_price, 6), round(line_total, 6))
            if item_key in group["item_keys"]:
                flag_duplicate(tx_id, row_num, f"Duplicate line item ignored for {tx_id}")
                continue
            group["item_keys"].add(item_key)
            group["items"].append(
                PosItem(sku=sku, name=name, quantity=quantity, unit_price=unit_price, line_total=line_total)
            )

    for group in groups.values():
        items: list[PosItem] = group["items"]
        items_total = round(sum(item.line_total for item in items), 6)
        subtotal = group["subtotal"]
        discount = float(group["discount"] or 0.0)
        tax = float(group["tax"] or 0.0)
        total = group["total"]
        if subtotal is None:
            if items:
                subtotal = items_total
            elif total is not None:
                # Transaction-level export without line items: derive subtotal
                # from the declared total so it is arithmetically consistent.
                subtotal = float(total) + discount - tax
            else:
                subtotal = 0.0
        if total is None:
            total = round(subtotal - discount + tax, 6)
        tx_id = group["transaction_id"]
        if not items and group["subtotal"] is None and group["total"] is None:
            result.errors.append(PosParseIssue(None, f"{tx_id}: no items and no totals provided"))
            continue
        result.transactions.append(
            PosTransaction(
                transaction_id=tx_id,
                store_id=group["store_id"],
                timestamp=group["timestamp"],
                items=items,
                subtotal=float(subtotal),
                discount=discount,
                tax=tax,
                total=float(total),
                cashier=group["cashier"],
                register=group["register"],
                payment_method=group["payment_method"],
                status=group["status"],
                currency=group["currency"],
            )
        )
    result.duplicates = duplicate_ids
    return result
