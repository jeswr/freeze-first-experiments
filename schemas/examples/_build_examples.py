#!/usr/bin/env python3
"""Generate the bundled example records with internally-consistent hashes.

Run from anywhere:  python3 _build_examples.py
It (re)writes reg-1-example.json, reg-2-example.json, amend-1-example.json,
rows-example.jsonl and log-example.jsonl next to itself, wiring real sha256
pins, freeze hash and the append-only chain so `expreg.py selfcheck` passes.

Domain is a neutral cache-policy A/B (fifo baseline vs. lru) — no host-programme
content. Stdlib only; reuses the hashing helpers from expreg.py.
"""

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import expreg  # noqa: E402


def h(label):
    """A real 64-hex digest derived from a label — used as an example pin."""
    return expreg.sha256_bytes(("example:" + label).encode("utf-8"))


def line_bytes(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")


def write(name, obj):
    (HERE / name).write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- #
# 1. rows sidecar (per-item externalized rows for the fifo run)
# --------------------------------------------------------------------------- #
rows = [
    {"item": i, "hit": (i % 3 != 0), "latency_us": 40 + (i % 5)}
    for i in range(12)
]
rows_bytes = b"".join(line_bytes(r) for r in rows)
(HERE / "rows-example.jsonl").write_bytes(rows_bytes)
rows_sha = expreg.sha256_bytes(rows_bytes)

# --------------------------------------------------------------------------- #
# 2. exp-reg/1 example (minimal)
# --------------------------------------------------------------------------- #
reg1 = {
    "schema_version": "exp-reg/1",
    "id": "cache-hitrate-1",
    "title": "Does an LRU eviction policy beat FIFO on hit rate for the pinned request trace?",
    "hypotheses": ["H1: LRU achieves a higher hit rate than FIFO on the pinned trace at equal cache size."],
    "prereg_doc": {"path": "prereg/cache-hitrate-1.md", "anchors": ["design", "analysis"], "sha256": h("prereg-doc")},
    "design": {
        "independent_vars": [{"name": "policy", "levels": ["fifo", "lru"]}],
        "dependent_vars": [
            {"name": "hit_rate", "unit": "fraction", "better": "higher", "definition": "cache hits / total lookups over the pinned trace"}
        ],
        "arms_mandatory_baselines": ["fifo (mandatory baseline)", "lru"],
        "seeds": [0, 1, 2],
        "n_planned": {"fifo": 10000, "lru": 10000},
    },
    "pins": {
        "primary_model_hash": h("cache-impl-v0"),
        "corpus_hashes": {"request-trace": h("request-trace")},
        "analysis_script": {"path": "analysis/hitrate.py", "sha256": h("analysis-script"), "output_fields": ["/hit_rate", "/n"]},
    },
    "analysis_plan_ref": {"path": "prereg/cache-hitrate-1.md", "anchor": "analysis", "sha256": h("prereg-doc")},
    "endpoints": [
        {
            "id": "E1",
            "role": "primary",
            "metric": "/hit_rate",
            "test": "paired bootstrap on per-item hits, 10000 resamples, two-sided",
            "smallest_effect_of_interest": {"type": "absolute-difference", "value": 0.02},
            "wilson_gate": {"threshold": 0.5, "n_planned": 10000, "expected_rate": 0.6},
        }
    ],
    "verdict_rules": [
        {"verdict": "PASS", "when": {"E1": "lower_ci > 0.02"}},
        {"verdict": "NULL", "when": {"E1": "ci contains 0"}},
        {"verdict": "FAIL", "when": {"E1": "upper_ci < 0"}},
    ],
    "kill_criterion_verbatim": "Halt and record INSTRUMENT-INVALID if the trace replay drops >1% of pinned requests on any seed.",
    "extrapolation_envelope_verbatim": "Result speaks only to this trace at this cache size; no claim is made about other workloads or sizes.",
    "budget": {"usd_cap": 5, "wall_clock_cap_hours": 2, "maintainer_signoff": {"by": "reviewer-1", "date": "2020-01-01T00:00:00Z"}},
    "status": "DRAFT",
}
reg1_core_hash = expreg.freeze_hash(reg1)
reg1["status"] = "FROZEN"
reg1["frozen_sha256"] = reg1_core_hash
reg1["frozen_at"] = "2020-01-02T00:00:00Z"
reg1["frozen_by"] = "reviewer-1"
write("reg-1-example.json", reg1)

# --------------------------------------------------------------------------- #
# 3. exp-reg/2 example (adds artifact_hashes, blocking_pilot, reused_from)
# --------------------------------------------------------------------------- #
reg2 = {
    "schema_version": "exp-reg/2",
    "id": "cache-hitrate-2",
    "title": "LRU vs. FIFO hit rate, reusing the fifo baseline rows from cache-hitrate-1.",
    "hypotheses": ["H1: LRU beats FIFO on hit rate at equal cache size, evaluated against reused baseline rows."],
    "prereg_doc": {"path": "prereg/cache-hitrate-2.md", "sha256": h("prereg-doc-2")},
    "design": {
        "independent_vars": [{"name": "policy", "levels": ["fifo", "lru"]}],
        "dependent_vars": [
            {"name": "hit_rate", "unit": "fraction", "better": "higher", "definition": "cache hits / total lookups over the pinned trace"}
        ],
        "arms_mandatory_baselines": ["fifo (mandatory baseline)", "lru"],
        "seeds": [0, 1, 2],
        "n_planned": {"fifo": 10000, "lru": 10000},
    },
    "pins": {
        "primary_model_hash": h("cache-impl-v0"),
        "corpus_hashes": {"request-trace": h("request-trace")},
        "artifact_hashes": {"trace-generator": h("trace-generator")},
        "analysis_script": {"path": "analysis/hitrate.py", "sha256": h("analysis-script"), "output_fields": ["/hit_rate", "/n"]},
        "blocking_pilot": {
            "artifact": "pilots/cache-hitrate-2-pilot.json",
            "sha256": h("pilot"),
            "verdict": "instrument-ok",
            "role": "Confirms the trace replay is deterministic before freeze; pilot numbers are instrument-validity only.",
        },
    },
    "reused_from": [
        {
            "producer": "cache-hitrate-1",
            "producer_frozen_sha256": reg1_core_hash,
            "producer_log_path": "examples/log-example.jsonl",
            "role": "comparator",
            "cells": [{"policy": "fifo"}],
            "selection_rule": "all-final-rows-matching-declared-cells",
            "per_item_fields": ["hit", "latency_us"],
            "producer_unblinded": False,
            "comparator_selection": {
                "basis": "mandatory-baseline-law",
                "ref": {"path": "prereg/cache-hitrate-2.md", "anchor": "baseline", "sha256": h("prereg-doc-2")},
                "rule_verbatim": "The fifo arm is the pre-declared mandatory baseline and is reused verbatim.",
            },
            "outcome_selected_arms": False,
            "revalidation": {
                "kind": "overlap-rerun",
                "n_items": 12,
                "agreement_metric_pointer": "/agreement",
                "agreement_bound": 0.99,
            },
        }
    ],
    "analysis_plan_ref": {"path": "prereg/cache-hitrate-2.md", "anchor": "analysis", "sha256": h("prereg-doc-2")},
    "endpoints": [
        {
            "id": "E1",
            "role": "primary",
            "metric": "/hit_rate",
            "test": "paired bootstrap on per-item hits, 10000 resamples, two-sided",
            "smallest_effect_of_interest": {"type": "absolute-difference", "value": 0.02},
        }
    ],
    "verdict_rules": [
        {"verdict": "PASS", "when": {"E1": "lower_ci > 0.02"}},
        {"verdict": "NULL", "when": {"E1": "ci contains 0"}},
    ],
    "kill_criterion_verbatim": "Halt and record INSTRUMENT-INVALID if the reused baseline row hashes fail re-verification.",
    "budget": {"usd_cap": 3, "maintainer_signoff": {"by": "reviewer-1", "date": "2020-01-03T00:00:00Z"}},
    "status": "DRAFT",
}
reg2_core_hash = expreg.freeze_hash(reg2)
reg2["status"] = "FROZEN"
reg2["frozen_sha256"] = reg2_core_hash
reg2["frozen_at"] = "2020-01-03T00:00:00Z"
reg2["frozen_by"] = "reviewer-1"
write("reg-2-example.json", reg2)

# --------------------------------------------------------------------------- #
# 4. exp-amend/1 example (ops amendment)
# --------------------------------------------------------------------------- #
amend = {
    "schema_version": "exp-amend/1",
    "experiment": "cache-hitrate-1",
    "seq": 1,
    "date": "2020-01-04T00:00:00Z",
    "author": "reviewer-1",
    "kind": "ops",
    "rationale": "Raise the wall-clock cap; the trace replay is slower on the shared runner than the pilot suggested. No design change.",
    "patch": [{"op": "replace", "path": "/budget/wall_clock_cap_hours", "value": 4}],
    "unblinding_state_at_write": "pre",
}
write("amend-1-example.json", amend)

# --------------------------------------------------------------------------- #
# 5. exp-log/1 example log (append-only, hash-chained)
# --------------------------------------------------------------------------- #
prereg_hash = reg1_core_hash
row_hash_by_seq = {}
lines = []
prev = expreg.GENESIS


def append(obj):
    global prev
    obj["prev_sha256"] = prev
    obj["seq"] = len(lines)
    raw = line_bytes(obj)
    row_hash_by_seq[obj["seq"]] = expreg.sha256_bytes(raw)
    lines.append(raw)
    prev = expreg.sha256_bytes(raw)


append({
    "schema_version": "exp-log/1", "ts": "2020-01-05T00:00:00Z", "experiment": "cache-hitrate-1",
    "event": "status", "runner": "runner-1", "prereg_hash": prereg_hash,
    "from": "FROZEN", "to": "RUNNING", "note": "starting final runs",
})
append({
    "schema_version": "exp-log/1", "ts": "2020-01-05T00:10:00Z", "experiment": "cache-hitrate-1",
    "event": "run", "phase": "final", "runner": "runner-1", "prereg_hash": prereg_hash,
    "config": {"policy": "fifo", "cache_size": 256, "seed": 0}, "config_sha256": h("cfg-fifo"),
    "metrics": {"hit_rate": 0.61, "n": 12}, "cost": {"usd": 0.01, "cumulative_usd": 0.01},
    "artifacts": [{"path": "rows-example.jsonl", "sha256": rows_sha, "role": "rows"}],
    "exit": "ok",
})
append({
    "schema_version": "exp-log/1", "ts": "2020-01-05T00:20:00Z", "experiment": "cache-hitrate-1",
    "event": "run", "phase": "final", "runner": "runner-1", "prereg_hash": prereg_hash,
    "config": {"policy": "lru", "cache_size": 256, "seed": 0}, "config_sha256": h("cfg-lru"),
    "metrics": {"hit_rate": 0.66, "n": 12}, "cost": {"usd": 0.01, "cumulative_usd": 0.02},
    "exit": "ok",
})
# retry supersession: replace the successful lru run above with a corrected re-run
append({
    "schema_version": "exp-log/1", "ts": "2020-01-05T00:30:00Z", "experiment": "cache-hitrate-1",
    "event": "run", "phase": "final", "runner": "runner-1", "prereg_hash": prereg_hash,
    "config": {"policy": "lru", "cache_size": 256, "seed": 0}, "config_sha256": h("cfg-lru"),
    "metrics": {"hit_rate": 0.67, "n": 12}, "cost": {"usd": 0.01, "cumulative_usd": 0.03},
    "exit": "ok",
    "supersedes": [row_hash_by_seq[2]],
    "reason": "seq2 used an unpinned warm-up; re-run with the pinned cold cache per prereg.",
})
append({
    "schema_version": "exp-log/1", "ts": "2020-01-05T00:40:00Z", "experiment": "cache-hitrate-1",
    "event": "unblind", "runner": "auditor-1", "prereg_hash": prereg_hash,
    "note": "arms unblinded for readout",
})
append({
    "schema_version": "exp-log/1", "ts": "2020-01-05T00:50:00Z", "experiment": "cache-hitrate-1",
    "event": "status", "runner": "runner-1", "prereg_hash": prereg_hash,
    "from": "RUNNING", "to": "READOUT",
})

(HERE / "log-example.jsonl").write_bytes(b"".join(lines))

print("wrote:")
for n in ("reg-1-example.json", "reg-2-example.json", "amend-1-example.json", "rows-example.jsonl", "log-example.jsonl"):
    print("  " + n)
