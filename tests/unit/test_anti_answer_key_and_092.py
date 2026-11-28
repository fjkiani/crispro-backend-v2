"""Anti-answer-key ablation gates + measured 0.92 DDR validator."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_validate_092_exposes_measured_metrics_without_fake_floor():
    from scripts.validation.validate_092_mechanism_fit_claim import compute_ddr_separation_metrics

    src = (ROOT / "scripts" / "validation" / "validate_092_mechanism_fit_claim.py").read_text(
        encoding="utf-8"
    )
    assert "min_mean_ddr = 0.92" not in src
    assert "0.92" not in src or "fabricated" in src.lower() or "measured" in src.lower()

    metrics = compute_ddr_separation_metrics()
    assert metrics["kind"] == "measured_mechanism_separation"
    assert "mean_ddr" in metrics and "mean_non" in metrics and "delta" in metrics
    assert metrics["gates"]["mean_ddr_gt_mean_non"] is True
    assert metrics["gates"]["delta_ge_0_50"] is True
    assert metrics["gates"]["mean_non_le_0_25"] is True
    assert metrics["ok"] is True


def test_validate_092_cli_exits_zero():
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "validation" / "validate_092_mechanism_fit_claim.py")],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        env={**dict(**{k: v for k, v in __import__("os").environ.items()}), "PYTHONPATH": str(ROOT)},
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "measured_mechanism_separation" in proc.stdout or "measured" in proc.stdout.lower()


def test_anti_answer_key_ablation_script_all_gates():
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "ranker_anti_answer_key_ablation.py")],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        env={**dict(**{k: v for k, v in __import__("os").environ.items()}), "PYTHONPATH": str(ROOT)},
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    receipt_path = ROOT / "docs" / "proofs" / "anti_answer_key_and_vector_ablation_v2_receipt.json"
    assert receipt_path.is_file()
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["ok"] is True
    for g in ("A", "B", "C", "D"):
        assert receipt["gates"][g]["ok"] is True, receipt["gates"][g]
    assert receipt["gates"]["A"]["NCT03564340"]["match_score"] == 0.0
    assert receipt["gates"]["B"]["n_trials"] == 609
    assert receipt["gates"]["D"]["external_published_contrast"]["kind"] == "external_published_contrast"
    assert receipt["gates"]["D"]["external_published_contrast"]["used_loto_score_fields"] is False
    assert receipt["gates"]["D"]["replay_lock"]["kind"] == "replay_lock"
    assert len(receipt["gates"]["D"]["replay_lock"]["archetypes"]) == 6
