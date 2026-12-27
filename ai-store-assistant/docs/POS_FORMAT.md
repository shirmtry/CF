# POS CSV format and audit rules

## 1. Supported layouts

### A. One row per line item (transaction fields repeated)

```csv
transaction_id,timestamp,store_id,sku,item_name,quantity,unit_price,line_total,subtotal,discount,tax,total,cashier,register,payment_method,status,currency
POS-1001,2026-12-27 06:00:08,store-1,SKU-001,Milk 1L,2,25000,50000,65000,5000,0,60000,An,cash-01,cash,completed,VND
POS-1001,2026-12-27 06:00:08,store-1,SKU-002,Bread,1,15000,15000,65000,5000,0,60000,An,cash-01,cash,completed,VND
```

Rows sharing `(store_id, transaction_id)` are grouped into one transaction. If `line_total` is blank it is computed as `quantity * unit_price`. If `subtotal` is blank it is computed from items; if `total` is blank it is computed as `subtotal - discount + tax`.

### B. One row per transaction

```csv
transaction_id,timestamp,total,payment_method,status
T1,2026-12-27 06:00:00,100,cash,completed
```

Without line items, a blank `subtotal` is derived as `total + discount - tax` so the transaction is arithmetically consistent; item-level checks cannot be performed. A repeated row with the same transaction ID and no item values is treated as a duplicate.

Sample file: [`config/pos_sample.csv`](../config/pos_sample.csv).

## 2. Column aliases

Header matching is case-insensitive and normalizes spaces/hyphens/dots to underscores.

| Canonical | Accepted aliases (examples) |
|---|---|
| `transaction_id` | `transaction_id`, `transactionid`, `receipt_id`, `receipt`, `order_id`, `order`, `invoice_id`, `invoice`, `bill_id`, `bill`, `ma_hd`, `ma_giao_dich` |
| `timestamp` | `timestamp`, `datetime`, `created_at`, `transaction_time`, `ngay_gio`, `thoi_gian`, `purchased_at` |
| `date` + `time` | split `date`/`time` columns (`ngay`, `gio`) when no single timestamp column exists |
| `store_id` | `store_id`, `store`, `shop_id`, `branch_id`, `ma_cua_hang` |
| `sku` | `sku`, `product_id`, `item_code`, `product_code`, `ma_hang`, `ma_sp` |
| `item_name` | `item_name`, `product_name`, `name`, `item`, `product`, `ten_hang`, `ten_sp` |
| `quantity` | `quantity`, `qty`, `so_luong`, `sl` |
| `unit_price` | `unit_price`, `price`, `don_gia`, `gia` |
| `line_total` | `line_total`, `item_total`, `amount`, `thanh_tien` |
| `subtotal` | `subtotal`, `sub_total`, `tam_tinh` |
| `discount` | `discount`, `discount_amount`, `giam_gia`, `chiet_khau` |
| `tax` | `tax`, `vat`, `thue` |
| `total` | `total`, `total_amount`, `grand_total`, `tong_tien`, `thanh_toan` |
| `cashier` | `cashier`, `cashier_name`, `staff`, `employee`, `thu_ngan`, `nhan_vien` |
| `register` | `register`, `register_id`, `pos_id`, `terminal`, `terminal_id`, `quay`, `may_pos` |
| `payment_method` | `payment_method`, `payment`, `payment_type`, `phuong_thuc`, `hinh_thuc_tt` |
| `status` | `status`, `state`, `trang_thai` |
| `currency` | `currency`, `tien_te` |

Required: `transaction_id` and `timestamp` (or `date`).

## 3. Value parsing

- **Delimiter**: auto-detected among `, ; \t |`.
- **Encoding**: UTF-8 BOM, UTF-8, CP1258, Latin-1 fallback.
- **Numbers**: currency symbols/letters/spaces stripped; `25,000` → 25000; `1,234.56` → 1234.56; `1.234,56` → 1234.56; `25.5` → 25.5; `(10,000)` → -10000.
- **Timestamps**: ISO-8601 (with `Z` or offset), `YYYY-MM-DD HH:MM[:SS]`, `YYYY-MM-DD`, `DD/MM/YYYY HH:MM[:SS]`, `DD/MM/YYYY`, `YYYY/MM/DD HH:MM[:SS]`, `DD-MM-YYYY HH:MM[:SS]`, `YYYYMMDDHHMMSS`, and `date` + `time` columns. Naive timestamps are treated as UTC.
- **Status mapping**: `completed/complete/paid/success/successful/ok/done` → `completed`; `void/voided/cancelled/canceled/cancel` → `void`; `refund/refunded/return/returned` → `refunded`; `pending` → `pending`; other values are preserved (and flagged).

## 4. Duplicate handling

- Duplicate **transaction-level** row (same transaction ID, no item values) → later rows ignored, ID recorded in `duplicates`.
- Exact duplicate line item within a transaction (`sku, name, qty, unit_price, line_total`) → ignored, transaction ID recorded in `duplicates`.
- Additional item rows with different values are kept as separate line items.
- Conflicting timestamp/total on continuation rows → warning; first row wins.

## 5. Audit rules

Configured thresholds: `STORE_ASSISTANT_POS_DISCOUNT_WARN` (default 0.3), `STORE_ASSISTANT_POS_DISCOUNT_HIGH` (default 0.5), tolerance 0.05, correlation window 120s.

| Rule | Severity | Condition |
|---|---|---|
| `duplicate_transaction` | high | Duplicate transaction ID reported by the importer |
| `receipt_total_mismatch` | high | Items total ≠ subtotal (when items exist) OR `subtotal - discount + tax ≠ total` |
| `void_or_refund` | medium | Transaction status is `void` or `refunded` |
| `zero_or_negative_total` | high | Non-void/refund transaction with total ≤ 0 and items or subtotal |
| `excessive_discount` | medium / high | `discount / subtotal > 0.3` (medium) or `> 0.5` (high) |
| `invalid_line_item` | high / medium | Quantity ≤ 0 or negative price/line total (high); `qty * unit_price ≠ line_total` (medium) |
| `missing_payment_method` | low | Blank payment method |
| `unknown_transaction_status` | low | Status not in `completed, void, refunded, pending` |
| `checkout_without_transaction` | high | A track's checkout-zone interval has no `completed` POS transaction within `±window_seconds` |
| `transaction_without_customer` | low | A `completed` POS transaction has no matching checkout-zone track interval within `±window_seconds` |

### Video correlation semantics

- Checkout zones are zones with `zone_type == "checkout"` (configurable via `Settings.checkout_zone_type`).
- Track intervals come from `zone_enter`/`zone_exit` events for those zones. Missing exits fall back to the session end. A visit interval matches a transaction if `entered_at - window <= tx.timestamp <= exited_at + window`.
- Only `completed` transactions count as sales; `void`/`refunded` transactions are ignored for matching and are separately flagged by `void_or_refund`.
- If no checkout zone exists, correlation rules are skipped (transaction rules still run).
- Evidence: if an evidence snapshot exists for the track, `checkout_without_transaction.evidence_id` links to it.

## 6. Reconciliation and alerts

- Findings have deterministic IDs based on store/rule/transaction/track/interval, so repeated audits are idempotent.
- `PosService.audit_store(store_id, run_id=..., camera_id=...)` deletes previous findings for that run (and replaces imported transaction findings for the same transactions), removes alerts tied to removed findings, keeps alerts for unchanged findings, and inserts/dispatches alerts only for new high/critical findings.
- High and critical findings create alerts with deterministic IDs (`alert_<hash>`) and are delivered to configured Telegram/webhook channels with bounded 429/503 retries.
