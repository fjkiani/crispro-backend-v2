from scripts.validation.retire_zeta_delivery_report import retire, validate


def test_report_is_tombstoned_and_digest_locked(tmp_path):
    stale=tmp_path/"DELIVERY_REPORT.md"; current=tmp_path/"CURRENT.md"; receipt=tmp_path/"receipt.json"
    stale.write_text("# old\n"); current.write_text("# current\n"); receipt.write_text("{}\n")
    assert retire(stale,current,receipt)["verdict"]=="PASS"
    assert validate(stale,current,receipt)["verdict"]=="PASS"
    receipt.write_text('{"changed":true}\n')
    assert validate(stale,current,receipt)["errors"]==["stale_receipt_digest"]


def test_missing_tombstone_fails(tmp_path):
    stale=tmp_path/"DELIVERY_REPORT.md"; current=tmp_path/"CURRENT.md"; receipt=tmp_path/"receipt.json"
    stale.write_text("# old\n"); current.write_text("# current\n"); receipt.write_text("{}")
    assert "missing_tombstone" in validate(stale,current,receipt)["errors"]
