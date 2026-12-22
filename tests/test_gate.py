from datetime import datetime, timezone
import json
from pathlib import Path
import pytest

from abc_telemetry_cli import (
    audit_layer_c_registry,
    evaluate_ci_gate,
    evaluate_quarantine_gate,
    main,
    partition_and_validate_jsonl,
    validate_telemetry_records,
)


def _valid_record(
    task_id: str = "cue_801",
    mode: str = "abc_hybrid",
    status: str = "PASS",
    task_total: int = 335,
    fallback_nl: bool = False,
) -> dict:
    return {
        "run_id": "r1",
        "task_id": task_id,
        "mode": mode,
        "timestamp": "2026-12-22T08:10:05Z",
        "status": status,
        "tokens": {
            "initial_input": 240,
            "initial_output": 95,
            "retry_total": 0,
            "task_total": task_total,
        },
        "retries": {"count": 0, "reasons": []},
        "layers": {
            "layer_a_hits": 5,
            "layer_b_refs": 1,
            "layer_c_triggered": fallback_nl,
            "layer_c_meta": (
                {
                    "locale_tag": "tr-TR",
                    "override_id": "sarcasm_cue_02",
                    "fallback_nl_used": True,
                }
                if fallback_nl
                else None
            ),
        },
        "latency_ms": {"total": 410, "verifier_ms": 12},
    }


def test_validate_telemetry_records_accepts_valid_row():
    assert validate_telemetry_records([(1, _valid_record())]) == []


def test_validate_telemetry_records_rejects_bad_enum():
    bad = _valid_record()
    bad["mode"] = "unknown_mode"
    errors = validate_telemetry_records([(2, bad)])
    assert len(errors) == 1
    assert "mode" in errors[0]


def test_evaluate_quarantine_gate_thresholds():
    ok, pct, msg = evaluate_quarantine_gate(valid_count=96, quarantined_count=4, max_quarantine_pct=5.0)
    assert ok is True
    assert pct == pytest.approx(4.0)
    assert msg is None

    fail, pct2, msg2 = evaluate_quarantine_gate(valid_count=90, quarantined_count=10, max_quarantine_pct=5.0)
    assert fail is False
    assert pct2 == pytest.approx(10.0)
    assert "quarantine_rate" in (msg2 or "")


def test_audit_layer_c_registry_flags_expired_fallback_and_promotion():
    registry = {
        "rules": [
            {
                "override_id": "sarcasm_cue_02",
                "locale_tag": "tr-TR",
                "status": "CANDIDATE",
                "expires_at": "2026-01-01T00:00:00Z",
                "metrics": {"fallback_nl_rate": 0.85, "distinct_locales_matched": 3},
            }
        ]
    }
    now = datetime(2026, 12, 22, tzinfo=timezone.utc)
    findings = audit_layer_c_registry(registry, now=now)
    assert len(findings) == 1
    assert "TTL_EXPIRED" in findings[0]["actions"]
    assert "HIGH_FALLBACK" in findings[0]["actions"]
    assert "MULTI_LOCALE" in findings[0]["actions"]


def test_evaluate_ci_gate_advisory_below_min_samples():
    records = [_valid_record(task_id="t1", fallback_nl=True)]
    passed, violations, warnings = evaluate_ci_gate(
        records,
        min_pass_rate=95.0,
        max_fallback_rate=25.0,
        min_samples=10,
    )
    assert passed is True
    assert violations == []
    assert any("LOW_SAMPLE_SIZE" in w for w in warnings)
    assert any("ADVISORY_ONLY" in w for w in warnings)


def test_evaluate_ci_gate_blocks_when_sample_threshold_met():
    records = [_valid_record(task_id=f"t{i}", fallback_nl=True) for i in range(10)]
    passed, violations, _ = evaluate_ci_gate(
        records,
        min_pass_rate=95.0,
        max_fallback_rate=25.0,
        min_samples=10,
    )
    assert passed is False
    assert any("fallback_nl" in v for v in violations)


def test_partition_and_cli_end_to_end(tmp_path: Path):
    telemetry_file = tmp_path / "telemetry.jsonl"
    quarantine_file = tmp_path / "quarantine.jsonl"
    report_file = tmp_path / "gate_report.json"

    lines = [
        json.dumps(_valid_record(task_id="t1", mode="baseline_nl", task_total=1200)),
        json.dumps(_valid_record(task_id="t1", mode="abc_hybrid", task_total=300)),
        "{not valid json",
    ]
    telemetry_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    valid, quarantined = partition_and_validate_jsonl(str(telemetry_file), str(quarantine_file))
    assert len(valid) == 2
    assert len(quarantined) == 1
    assert quarantine_file.exists()

    code = main(
        [
            str(telemetry_file),
            "--quarantine",
            str(quarantine_file),
            "--report-json",
            str(report_file),
            "--max-quarantine",
            "50.0",
            "--min-samples",
            "1",
        ]
    )
    assert code == 0
    report = json.loads(report_file.read_text(encoding="utf-8"))
    assert report["gate_passed"] is True
    assert report["metrics"]["paired_savings_pct"] == pytest.approx(75.0)
