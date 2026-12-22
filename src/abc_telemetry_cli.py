"""A-B-C Telemetry Gate CLI.

Validates JSONL task telemetry for multi-agent workflows, quarantines malformed
records, audits Layer C cultural/regional override registries, and enforces
CI/CD quality and token-efficiency gates.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean
from typing import Any

REQUIRED_TOP_KEYS = {
    "run_id",
    "task_id",
    "mode",
    "timestamp",
    "status",
    "tokens",
    "retries",
    "layers",
    "latency_ms",
}
VALID_MODES = {"baseline_nl", "abc_hybrid"}
VALID_STATUSES = {"PASS", "ESCALATE_HUMAN", "FAIL_BUDGET"}
VALID_REASONS = {
    "SCHEMA_ERR",
    "OUT_OF_RANGE",
    "STALE_STATE_VER",
    "AMBIGUOUS_INTENT",
    "CULTURAL_OVERRIDE_MISS",
}


def validate_telemetry_records(
    records_with_lines: list[tuple[int, dict[str, Any]]],
) -> list[str]:
    """Validate telemetry rows against the A-B-C task telemetry contract."""
    errors: list[str] = []

    for line_no, rec in records_with_lines:
        if not isinstance(rec, dict):
            errors.append(f"L{line_no}: record must be a JSON object")
            continue

        missing = sorted(REQUIRED_TOP_KEYS - set(rec.keys()))
        if missing:
            errors.append(f"L{line_no}: missing required keys -> {', '.join(missing)}")
            continue

        if rec["mode"] not in VALID_MODES:
            errors.append(f"L{line_no}: invalid mode -> {rec['mode']}")
        if rec["status"] not in VALID_STATUSES:
            errors.append(f"L{line_no}: invalid status -> {rec['status']}")

        tokens = rec.get("tokens")
        if not isinstance(tokens, dict):
            errors.append(f"L{line_no}: tokens must be an object")
        else:
            for key in ("initial_input", "initial_output", "retry_total", "task_total"):
                val = tokens.get(key)
                if isinstance(val, bool) or not isinstance(val, int) or val < 0:
                    errors.append(f"L{line_no}: tokens.{key} must be a non-negative integer")

        retries = rec.get("retries")
        if not isinstance(retries, dict):
            errors.append(f"L{line_no}: retries must be an object")
        else:
            rcount = retries.get("count")
            if isinstance(rcount, bool) or not isinstance(rcount, int) or rcount < 0:
                errors.append(f"L{line_no}: retries.count must be a non-negative integer")
            reasons = retries.get("reasons")
            if not isinstance(reasons, list):
                errors.append(f"L{line_no}: retries.reasons must be a list")
            else:
                bad_reasons = [r for r in reasons if r not in VALID_REASONS]
                if bad_reasons:
                    errors.append(
                        f"L{line_no}: unknown retry reasons -> {', '.join(map(str, bad_reasons))}"
                    )

        layers = rec.get("layers")
        if not isinstance(layers, dict):
            errors.append(f"L{line_no}: layers must be an object")
        else:
            for key in ("layer_a_hits", "layer_b_refs"):
                val = layers.get(key)
                if isinstance(val, bool) or not isinstance(val, int) or val < 0:
                    errors.append(f"L{line_no}: layers.{key} must be a non-negative integer")
            if not isinstance(layers.get("layer_c_triggered"), bool):
                errors.append(f"L{line_no}: layers.layer_c_triggered must be a boolean")

        latency = rec.get("latency_ms")
        if not isinstance(latency, dict):
            errors.append(f"L{line_no}: latency_ms must be an object")
        else:
            for key in ("total", "verifier_ms"):
                val = latency.get(key)
                if isinstance(val, bool) or not isinstance(val, int) or val < 0:
                    errors.append(f"L{line_no}: latency_ms.{key} must be a non-negative integer")

    return errors


def partition_and_validate_jsonl(
    path: str,
    quarantine_path: str | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Read JSONL file, separate valid rows from malformed/invalid rows."""
    valid_records: list[dict[str, Any]] = []
    quarantined: list[dict[str, Any]] = []

    with open(path, "r", encoding="utf-8") as handle:
        for line_no, raw in enumerate(handle, start=1):
            line = raw.strip()
            if not line:
                continue

            try:
                rec = json.loads(line)
            except json.JSONDecodeError as exc:
                quarantined.append(
                    {
                        "quarantined_at": datetime.now(timezone.utc).isoformat(),
                        "line_no": line_no,
                        "error_type": "JSON_DECODE_ERROR",
                        "reasons": [exc.msg],
                        "raw_line": line,
                    }
                )
                continue

            row_errors = validate_telemetry_records([(line_no, rec)])
            if row_errors:
                quarantined.append(
                    {
                        "quarantined_at": datetime.now(timezone.utc).isoformat(),
                        "line_no": line_no,
                        "error_type": "SCHEMA_VALIDATION_ERROR",
                        "reasons": row_errors,
                        "raw_line": line,
                    }
                )
                continue

            valid_records.append(rec)

    if quarantine_path and quarantined:
        q_out = Path(quarantine_path)
        q_out.parent.mkdir(parents=True, exist_ok=True)
        with open(q_out, "w", encoding="utf-8") as qf:
            for item in quarantined:
                qf.write(json.dumps(item, ensure_ascii=False) + "\n")

    return valid_records, quarantined


def compute_metrics(
    records: list[dict[str, Any]],
    quarantined_count: int = 0,
) -> dict[str, Any]:
    """Compute core efficiency, reliability, and quarantine metrics."""
    hybrid = [r for r in records if r["mode"] == "abc_hybrid"]
    baseline = [r for r in records if r["mode"] == "baseline_nl"]

    by_task: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for rec in records:
        by_task[rec["task_id"]][rec["mode"]] = rec

    paired_savings = [
        (p["baseline_nl"]["tokens"]["task_total"] - p["abc_hybrid"]["tokens"]["task_total"])
        / p["baseline_nl"]["tokens"]["task_total"]
        * 100.0
        for p in by_task.values()
        if "baseline_nl" in p
        and "abc_hybrid" in p
        and p["baseline_nl"]["tokens"]["task_total"] > 0
    ]

    total_lines = len(records) + quarantined_count
    quarantine_rate_pct = (quarantined_count / total_lines * 100.0) if total_lines > 0 else 100.0

    n_hyb = len(hybrid)
    pass_rate_pct = (
        sum(1 for r in hybrid if r["status"] == "PASS") / n_hyb * 100.0 if n_hyb else 0.0
    )
    layer_c_rate_pct = (
        sum(1 for r in hybrid if r["layers"]["layer_c_triggered"]) / n_hyb * 100.0 if n_hyb else 0.0
    )
    fallback_nl_rate_pct = (
        sum(
            1
            for r in hybrid
            if (r["layers"].get("layer_c_meta") or {}).get("fallback_nl_used")
        )
        / n_hyb
        * 100.0
        if n_hyb
        else 0.0
    )

    return {
        "baseline_tasks": len(baseline),
        "hybrid_tasks": n_hyb,
        "paired_tasks": len(paired_savings),
        "avg_baseline_tokens": round(mean(r["tokens"]["task_total"] for r in baseline), 2)
        if baseline
        else None,
        "avg_hybrid_tokens": round(mean(r["tokens"]["task_total"] for r in hybrid), 2)
        if hybrid
        else None,
        "pass_rate_pct": round(pass_rate_pct, 2),
        "layer_c_rate_pct": round(layer_c_rate_pct, 2),
        "fallback_nl_rate_pct": round(fallback_nl_rate_pct, 2),
        "paired_savings_pct": round(mean(paired_savings), 2) if paired_savings else None,
        "quarantined_lines": quarantined_count,
        "quarantine_rate_pct": round(quarantine_rate_pct, 2),
    }


def evaluate_quarantine_gate(
    valid_count: int,
    quarantined_count: int,
    max_quarantine_pct: float = 5.0,
) -> tuple[bool, float, str | None]:
    """Fail the gate if quarantined rows exceed max_quarantine_pct of input lines."""
    total_lines = valid_count + quarantined_count
    if total_lines == 0:
        return False, 100.0, "quarantine_gate: no telemetry lines found"

    quarantine_pct = (quarantined_count / total_lines) * 100.0
    if quarantine_pct > max_quarantine_pct:
        return (
            False,
            quarantine_pct,
            f"quarantine_rate {quarantine_pct:.1f}% > {max_quarantine_pct:.1f}% "
            f"({quarantined_count}/{total_lines})",
        )

    return True, quarantine_pct, None


def evaluate_ci_gate(
    records: list[dict[str, Any]],
    min_pass_rate: float = 90.0,
    min_paired_savings_pct: float = 0.0,
    max_fallback_rate: float = 60.0,
    min_samples: int = 10,
) -> tuple[bool, list[str], list[str]]:
    """Evaluate reliability and token-savings thresholds for CI/CD gating."""
    violations: list[str] = []
    warnings: list[str] = []

    metrics = compute_metrics(records)
    n = metrics["hybrid_tasks"]
    if n == 0:
        return False, ["No abc_hybrid records found"], []

    if n < min_samples:
        warnings.append(
            f"LOW_SAMPLE_SIZE: n={n} < min_samples={min_samples} "
            "(threshold checks downgraded to advisory warnings)"
        )

    pass_rate = metrics["pass_rate_pct"]
    fallback_rate = metrics["fallback_nl_rate_pct"]
    avg_savings = metrics["paired_savings_pct"]

    if pass_rate < min_pass_rate:
        violations.append(f"pass_rate {pass_rate:.1f}% < {min_pass_rate:.1f}%")
    if fallback_rate > max_fallback_rate:
        violations.append(f"fallback_nl {fallback_rate:.1f}% > {max_fallback_rate:.1f}%")
    if avg_savings is not None and avg_savings < min_paired_savings_pct:
        violations.append(f"paired_savings {avg_savings:.1f}% < {min_paired_savings_pct:.1f}%")

    if n < min_samples and violations:
        for item in violations:
            warnings.append(f"ADVISORY_ONLY: {item}")
        return True, [], warnings

    return len(violations) == 0, violations, warnings


def audit_layer_c_registry(
    registry: dict[str, Any],
    now: datetime | None = None,
) -> list[dict[str, str]]:
    """Audit Layer C cultural/regional override rules for expiry, drift, and promotion."""
    now_utc = now or datetime.now(timezone.utc)
    findings: list[dict[str, str]] = []

    for rule in registry.get("rules", []):
        override_id = rule["override_id"]
        metrics = rule.get("metrics", {})
        fallback_rate = float(metrics.get("fallback_nl_rate", 0.0))
        locales_count = int(metrics.get("distinct_locales_matched", 1))
        status = rule.get("status", "CANDIDATE")

        expires_raw = rule.get("expires_at")
        is_expired = False
        if expires_raw:
            expires_dt = datetime.fromisoformat(expires_raw.replace("Z", "+00:00"))
            is_expired = expires_dt <= now_utc

        actions: list[str] = []
        if is_expired and status != "DEPRECATED":
            actions.append("TTL_EXPIRED -> DEPRECATE")
        if fallback_rate > 0.60:
            actions.append(f"HIGH_FALLBACK({fallback_rate:.2f}) -> REMOVE_OR_RELAX_RULE")
        if locales_count >= 3 and status != "PROMOTED_TO_B":
            actions.append(f"MULTI_LOCALE({locales_count}) -> PROMOTE_TO_LAYER_B")

        if actions:
            findings.append(
                {
                    "override_id": override_id,
                    "locale_tag": rule.get("locale_tag", "unknown"),
                    "actions": " | ".join(actions),
                }
            )

    return findings


def print_summary(records: list[dict[str, Any]]) -> None:
    by_mode: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in records:
        by_mode[rec["mode"]].append(rec)

    print("=== MODE SUMMARY ===")
    for mode, items in sorted(by_mode.items()):
        n = len(items)
        avg_tok = mean(r["tokens"]["task_total"] for r in items)
        avg_ret = mean(r["retries"]["count"] for r in items)
        pass_pct = sum(1 for r in items if r["status"] == "PASS") / n * 100.0
        c_pct = sum(1 for r in items if r["layers"]["layer_c_triggered"]) / n * 100.0
        fb_pct = (
            sum(
                1
                for r in items
                if (r["layers"].get("layer_c_meta") or {}).get("fallback_nl_used")
            )
            / n
            * 100.0
        )
        print(
            f"[{mode}] n={n} | avg_tokens={avg_tok:.1f} | avg_retries={avg_ret:.2f} | "
            f"pass={pass_pct:.1f}% | layer_c={c_pct:.1f}% | fallback_nl={fb_pct:.1f}%"
        )

    metrics = compute_metrics(records)
    if metrics["paired_savings_pct"] is not None:
        print(
            f"Paired Token Savings (n={metrics['paired_tasks']}): "
            f"{metrics['paired_savings_pct']:.1f}%"
        )


def print_hotspots(records: list[dict[str, Any]], top_n: int) -> None:
    reasons_by_mode: dict[str, Counter[str]] = defaultdict(Counter)
    retries_by_task: Counter[str] = Counter()
    non_pass_by_task: Counter[str] = Counter()

    for rec in records:
        mode = rec["mode"]
        task_id = rec["task_id"]
        retries_by_task[task_id] += rec["retries"]["count"]
        if rec["status"] != "PASS":
            non_pass_by_task[task_id] += 1
        for reason in rec["retries"].get("reasons", []):
            reasons_by_mode[mode][reason] += 1

    print("\n=== RETRY REASONS ===")
    if not reasons_by_mode:
        print("None")
    else:
        for mode, cnt in sorted(reasons_by_mode.items()):
            txt = ", ".join(f"{k}={v}" for k, v in cnt.most_common()) or "none"
            print(f"[{mode}] {txt}")

    print(f"\n=== TOP {top_n} RETRY HOTSPOTS ===")
    for task_id, total in sorted(retries_by_task.items(), key=lambda x: (-x[1], x[0]))[:top_n]:
        print(f"{task_id}: retries={total} | non_pass_runs={non_pass_by_task[task_id]}")


def print_registry_audit(registry_path: str) -> list[dict[str, str]]:
    with open(registry_path, "r", encoding="utf-8") as handle:
        registry = json.load(handle)

    findings = audit_layer_c_registry(registry)
    print("\n=== LAYER C REGISTRY AUDIT ===")
    if not findings:
        print("No action required.")
    else:
        for item in findings:
            print(f"{item['override_id']} [{item['locale_tag']}]: {item['actions']}")
    return findings


def write_gate_report(
    report_path: str,
    telemetry_path: str,
    passed: bool,
    exit_code: int,
    violations: list[str],
    warnings: list[str],
    metrics: dict[str, Any],
    registry_findings: list[dict[str, str]] | None = None,
) -> None:
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "telemetry_source": telemetry_path,
        "gate_passed": passed,
        "exit_code": exit_code,
        "metrics": metrics,
        "warnings": warnings,
        "violations": violations,
        "registry_findings": registry_findings or [],
    }
    out = Path(report_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="abc-gate",
        description="A-B-C Protocol Telemetry Validator, Registry Auditor, and CI/CD Gate",
    )
    parser.add_argument("telemetry", help="Path to telemetry.jsonl file")
    parser.add_argument("--registry", help="Optional path to Layer C registry JSON file")
    parser.add_argument(
        "--quarantine",
        help="Optional path to write malformed/invalid rows instead of aborting on first error",
    )
    parser.add_argument(
        "--report-json",
        help="Optional path to export machine-readable gate_report.json",
    )
    parser.add_argument("--top", type=int, default=5, help="Number of retry hotspots to display")
    parser.add_argument("--min-pass", type=float, default=90.0, help="Minimum pass rate (%)")
    parser.add_argument(
        "--min-savings",
        type=float,
        default=0.0,
        help="Minimum paired token savings (%)",
    )
    parser.add_argument(
        "--max-fallback",
        type=float,
        default=60.0,
        help="Maximum fallback_nl rate (%)",
    )
    parser.add_argument(
        "--max-quarantine",
        type=float,
        default=5.0,
        help="Maximum quarantined row percentage (%)",
    )
    parser.add_argument(
        "--min-samples",
        type=int,
        default=10,
        help="Minimum hybrid task count before blocking on statistical thresholds",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        valid_records, quarantined = partition_and_validate_jsonl(
            args.telemetry,
            quarantine_path=args.quarantine,
        )
    except OSError as exc:
        print(f"File read error: {exc}", file=sys.stderr)
        return 2

    # Strict mode when --quarantine is not provided
    if quarantined and not args.quarantine:
        has_parse_error = any(item["error_type"] == "JSON_DECODE_ERROR" for item in quarantined)
        for item in quarantined:
            for reason in item["reasons"]:
                print(f"L{item['line_no']} [{item['error_type']}]: {reason}", file=sys.stderr)
        return 2 if has_parse_error else 1

    if not valid_records:
        print("No valid telemetry records found.", file=sys.stderr)
        return 2

    print_summary(valid_records)
    print_hotspots(valid_records, args.top)

    registry_findings: list[dict[str, str]] = []
    if args.registry:
        try:
            registry_findings = print_registry_audit(args.registry)
        except (OSError, json.JSONDecodeError) as exc:
            print(f"Registry read error: {exc}", file=sys.stderr)
            return 2

    metrics = compute_metrics(valid_records, quarantined_count=len(quarantined))
    q_ok, _, q_violation = evaluate_quarantine_gate(
        valid_count=len(valid_records),
        quarantined_count=len(quarantined),
        max_quarantine_pct=args.max_quarantine,
    )

    gate_ok, violations, warnings = evaluate_ci_gate(
        valid_records,
        min_pass_rate=args.min_pass,
        min_paired_savings_pct=args.min_savings,
        max_fallback_rate=args.max_fallback,
        min_samples=args.min_samples,
    )

    if not q_ok and q_violation:
        violations.insert(0, q_violation)
        gate_ok = False

    exit_code = 0 if gate_ok else 1

    if args.report_json:
        write_gate_report(
            report_path=args.report_json,
            telemetry_path=args.telemetry,
            passed=gate_ok,
            exit_code=exit_code,
            violations=violations,
            warnings=warnings,
            metrics=metrics,
            registry_findings=registry_findings,
        )

    if warnings:
        print("\n=== WARNINGS ===")
        for warn in warnings:
            print(f"- {warn}")

    if not gate_ok:
        print("\n=== CI/CD GATE VIOLATIONS ===", file=sys.stderr)
        for viol in violations:
            print(f"- {viol}", file=sys.stderr)
        return 1

    print("\nCI/CD GATE: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
