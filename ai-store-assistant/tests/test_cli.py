from __future__ import annotations

import json

from store_assistant.cli import main


def test_cli_init_db_and_demo(tmp_path, capsys):
    data_dir = tmp_path / "cli-data"
    assert main(["--data-dir", str(data_dir), "init-db"]) == 0
    init_out = json.loads(capsys.readouterr().out)
    assert init_out["stats"]["events"] == 0
    assert str(data_dir) in init_out["db_path"]

    assert main(["--data-dir", str(data_dir), "demo", "--store-id", "cli-store", "--frames", "25", "--fps", "10"]) == 0
    demo_out = json.loads(capsys.readouterr().out)
    assert demo_out["simulation"] is True
    assert demo_out["run"]["status"] == "completed"
    assert demo_out["summary"]["unique_visitors"] == 1
    assert "receipt_total_mismatch" in {f["rule"] for f in demo_out["findings"]}


def test_cli_import_audit_cleanup(tmp_path, capsys):
    data_dir = tmp_path / "cli-data"
    csv_path = tmp_path / "pos.csv"
    csv_path.write_text(
        "transaction_id,timestamp,total,payment_method,status\n"
        "T1,2026-12-27 06:00:00,100,cash,completed\n"
        "T2,2026-12-27 06:00:05,50,,completed\n",
        encoding="utf-8",
    )
    assert main(["--data-dir", str(data_dir), "import-pos", "--file", str(csv_path), "--store-id", "cli-store"]) == 0
    imported = json.loads(capsys.readouterr().out)
    assert imported["transactions_imported"] == 2
    assert imported["findings_created"] >= 1

    assert main(["--data-dir", str(data_dir), "audit-pos", "--store-id", "cli-store", "--no-dispatch"]) == 0
    audited = json.loads(capsys.readouterr().out)
    assert audited["count"] >= 1
    assert "missing_payment_method" in {f["rule"] for f in audited["findings"]}

    assert main(["--data-dir", str(data_dir), "cleanup-evidence", "--retention-days", "30"]) == 0
    cleaned = json.loads(capsys.readouterr().out)
    assert cleaned["removed"] == 0
