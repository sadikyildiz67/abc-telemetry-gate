# A-B-C Telemetry Gate

[![ABC Telemetry Gate](https://github.com/sadikyildiz67/abc-telemetry-gate/actions/workflows/abc-gate.yml/badge.svg)](https://github.com/sadikyildiz67/abc-telemetry-gate/actions/workflows/abc-gate.yml)
[![Release](https://img.shields.io/github/v/release/sadikyildiz67/abc-telemetry-gate)](https://github.com/sadikyildiz67/abc-telemetry-gate/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)

Lightweight, zero-dependency Python CLI and CI/CD quality gate for multi-agent communication protocols.

**A-B-C Telemetry Gate** compares raw natural-language agent pipelines (`baseline_nl`) against structured hybrid protocols (`abc_hybrid`), validates JSONL task telemetry, isolates corrupted rows into a quarantine log, audits regional/cultural override rules (Layer C), and emits machine-readable CI/CD gate reports.

## Architecture: The A-B-C Data Model

Rather than forcing all human language into a brittle universal dictionary, the A-B-C model separates agent-to-agent payloads into three distinct layers:

| Layer | Role | Examples | Policy |
| :--- | :--- | :--- | :--- |
| **Layer A (Hard Canonical)** | Objective, language-agnostic core | Entity IDs (`canonical_id`), commands, units, state versions (`state_ver`) | Strict schema; zero ambiguity |
| **Layer B (Soft Context)** | Cross-cultural pragmatic cues | Sarcasm/tone flags, visual-verbal mismatch, intent summary, `ref_id` | Preserved without destructive compression |
| **Layer C (Regional / Cultural Override)** | Locale-specific exceptions on top of Layer B | `locale_tag`, politeness boundaries, local metaphors, `ttl_days` | Empty by default; opened only when error thresholds trigger |

## Quick Start

Requires Python 3.10+ (standard library only for CLI execution).

```bash
python src/abc_telemetry_cli.py examples/telemetry.jsonl \
  --registry examples/layer_c_registry.json \
  --quarantine artifacts/quarantine.jsonl \
  --report-json artifacts/gate_report.json \
  --top 5 \
  --min-pass 90.0 \
  --min-savings 0.0 \
  --max-fallback 60.0 \
  --max-quarantine 5.0
```

Run tests:

```bash
pip install pytest
pytest -v
```

## Exit Codes

- `0`: Validation passed and all CI/CD gate thresholds satisfied (or advisory-only below `--min-samples`).
- `1`: Schema violation (without `--quarantine`) or CI/CD gate failure (`pass_rate`, `paired_savings`, `fallback_nl`, or `quarantine_rate`).
- `2`: File I/O error, JSON parse error (without `--quarantine`), or zero valid telemetry rows.

## Repository Structure

```text
abc-telemetry-gate/
├── README.md
├── LICENSE
├── pyproject.toml
├── src/
│   └── abc_telemetry_cli.py
├── schemas/
│   ├── task_telemetry.schema.json
│   └── layer_c_registry.schema.json
├── examples/
│   ├── telemetry.jsonl
│   └── layer_c_registry.json
├── tests/
│   └── test_gate.py
├── docs/
│   └── PILOT_AUDIT_PROPOSAL.md
└── .github/
    └── workflows/
        └── abc-gate.yml
```

## Editions: Open-Core (Free) vs. Pro / Team Tier

The core CLI, JSON schemas, and GitHub Actions workflow are open-source under the MIT License. Teams managing high-volume multi-agent production pipelines can upgrade to the extended commercial tier:

| Capability | Open-Core (Free) | Pro / Team Tier |
| :--- | :---: | :---: |
| JSONL schema validation & `quarantine.jsonl` isolation | Included | Included |
| Paired token savings summary & CI/CD exit gate | Included | Included |
| Layer C TTL, fallback & promotion audit | Included | Included |
| Historical drift tracking across releases & prompts | — | Included |
| Automated Layer C candidate mining & conflict detection | — | Included |
| Enterprise policy profiles, signed audit packs & SLA | — | Included |

### Pilot Audit & Custom Integration

If your multi-agent workflows suffer from rising token overhead, silent retry loops, or multilingual intent drift, I offer a **fixed-scope 5–7 business day Pilot Audit** (see `docs/PILOT_AUDIT_PROPOSAL.md`):

- Paired token, latency, and retry root-cause baseline on your anonymized logs
- Custom Layer A–B–C schema and `fallback_nl` protocol design
- Production CI/CD telemetry gate setup and team handover

Contact: [07sadikyildiz@gmail.com](mailto:07sadikyildiz@gmail.com) | [LinkedIn](https://www.linkedin.com/in/sadikyildiz67/)

### Support the Project

If this toolkit reduces your agent token bill or prevents regressions in CI:

- **Star & Share:** Starring the repository helps other engineering teams discover the tool.
- **Feedback & Issues:** Open a GitHub Issue for bug reports, schema proposals, or feature requests.
- **Commercial licensing, pilot audits & sponsorships:** [07sadikyildiz@gmail.com](mailto:07sadikyildiz@gmail.com) | [LinkedIn](https://www.linkedin.com/in/sadikyildiz67/)
