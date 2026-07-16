#!/usr/bin/env python3
"""run_demo — the whole freeze -> append -> grade -> report -> audit loop on a
trivial A/B accuracy toy, with no domain assets.

    python3 demo/run_demo.py

Builds a fresh working root under demo/work/, then:
  1. writes a DRAFT experiment record that pins a toy analysis script,
  2. freezes it (content hash registered in registry/frozen-index.json),
  3. appends four hash-chained final-phase run rows (2 arms x 2 seeds),
  4. grades it -> PASS-PENDING-AUDIT (a PASS is never citable un-audited),
  5. renders the fixed-template markdown report,
  6. writes a CONFIRMED audit by a non-runner identity and re-grades -> PASS,
  7. prints the governance ledger.

Everything is deterministic (fixed timestamps), so re-running reproduces byte
-identical records.
"""

import json
import os
import shutil
import subprocess
import sys

DEMO_DIR = os.path.dirname(os.path.abspath(__file__))
KIT_DIR = os.path.dirname(DEMO_DIR)
sys.path.insert(0, KIT_DIR)

import grading_common as gc  # noqa: E402
import freeze  # noqa: E402
import log_append  # noqa: E402
import verdict_gen  # noqa: E402
import report_gen  # noqa: E402

WORK = os.path.join(DEMO_DIR, "work")
EXP = "abtoy"


def banner(msg):
    print("\n" + "=" * 72 + "\n== %s\n" % msg + "=" * 72)


def build_draft(analysis_sha):
    dummy = gc.sha256_hex(b"toy prereg doc")
    return {
        "schema_version": "grade-reg/1",
        "id": EXP,
        "title": "Toy A/B accuracy demo",
        "hypotheses": ["H1: the treatment arm answers more items correctly than the control arm"],
        "prereg_doc": {"path": "prereg/abtoy.md", "sha256": dummy},
        "design": {
            "independent_vars": [{"name": "arm", "levels": ["treatment", "control"]}],
            "dependent_vars": [{"name": "accuracy", "unit": "proportion", "better": "higher",
                                "definition": "fraction of items answered correctly"}],
            "arms_mandatory_baselines": ["control"],
            "seeds": [1, 2],
            "n_planned": {"per_arm_per_seed": 10},
        },
        "pins": {
            "named_pins": {"dataset": gc.sha256_hex(b"toy A/B dataset v1")},
            "analysis_script": {
                "path": "analysis.py",
                "sha256": analysis_sha,
                "output_fields": ["/delta", "/acc/treatment", "/acc/control",
                                  "/n/treatment", "/n/control"],
            },
        },
        "analysis_plan_ref": {"path": "prereg/abtoy.md", "anchor": "#analysis", "sha256": dummy},
        "endpoints": [
            {"id": "delta", "role": "primary", "metric": "/delta",
             "test": "delta = acc(treatment) - acc(control); PASS if delta >= 0.05"},
            {"id": "acc_treatment", "role": "secondary", "metric": "/acc/treatment",
             "test": "treatment accuracy (descriptive)"},
            {"id": "acc_control", "role": "secondary", "metric": "/acc/control",
             "test": "control accuracy (descriptive)"},
        ],
        "verdict_rules": [
            {"verdict": "FAIL", "when": {"op": "lt", "a": {"metric": "/delta"}, "b": {"const": 0.0}}},
            {"verdict": "PASS", "when": {"op": "gte", "a": {"metric": "/delta"}, "b": {"const": 0.05}}},
            {"verdict": "NULL", "when": {"op": "gte", "a": {"metric": "/delta"}, "b": {"const": -1.0}}},
        ],
        "kill_criterion_verbatim":
            "If the treatment arm does not beat control by at least 0.05 accuracy, the effect is "
            "not worth pursuing.",
        "scope_envelope_verbatim":
            "This result is bounded to the toy A/B dataset and the two arms measured; it "
            "extrapolates to no other population, task, or system.",
        "budget": {"usd_cap": 0},
        "status": "DRAFT",
    }


def append_run(arm, seed, item_correct, ts):
    body = {
        "event": "run",
        "phase": "final",
        "prereg_hash": None,  # filled below from the frozen index
        "config": {"arm": arm, "seed": seed},
        "metrics": {"item_correct": item_correct},
        "exit": "ok",
    }
    with open(os.path.join(WORK, "registry", "frozen-index.json"), encoding="utf-8") as f:
        body["prereg_hash"] = json.load(f)[EXP]
    log_append.append_record(WORK, EXP, "runner-1", body, ts=ts)


def main():
    if os.path.isdir(WORK):
        shutil.rmtree(WORK)
    os.makedirs(os.path.join(WORK, "registry", "experiments"))

    # A pinned analysis script lives inside the working root (verdict_gen runs it
    # with cwd=root and resolves its path relative to root).
    shutil.copyfile(os.path.join(DEMO_DIR, "analysis_toy.py"), os.path.join(WORK, "analysis.py"))
    analysis_sha = gc.file_sha256(os.path.join(WORK, "analysis.py"))

    banner("1) write + freeze the pre-registration")
    record = build_draft(analysis_sha)
    gc.write_canonical_json(os.path.join(WORK, "registry", "experiments", "%s.json" % EXP), record)
    digest = freeze.freeze(WORK, EXP, "coordinator-1", frozen_at="2026-07-15T09:00:00Z")
    print("frozen content hash: %s" % digest)

    banner("2) append four hash-chained final-phase run rows")
    append_run("treatment", 1, [1, 1, 1, 1, 1, 1, 1, 1, 1, 0], "2026-07-15T10:00:00Z")
    append_run("treatment", 2, [1, 1, 1, 1, 1, 1, 1, 1, 1, 0], "2026-07-15T10:05:00Z")
    append_run("control", 1, [1, 1, 1, 1, 1, 1, 0, 0, 0, 0], "2026-07-15T10:10:00Z")
    append_run("control", 2, [1, 1, 1, 1, 1, 1, 0, 0, 0, 0], "2026-07-15T10:15:00Z")
    with open(os.path.join(WORK, "results-log", "%s.jsonl" % EXP), encoding="utf-8") as f:
        print("results-log has %d lines (chain-verified on every read)" % len(f.readlines()))

    banner("3) grade — PASS is held to PASS-PENDING-AUDIT until an independent audit confirms")
    verdict_gen.run(WORK, EXP, "coordinator-1", computed_at="2026-07-15T11:00:00Z")

    banner("4) render the fixed-template report")
    report_gen.render(WORK, EXP)
    report_path = os.path.join(WORK, "reports", "auto", EXP, "verdict-%s.md" % EXP)
    with open(report_path, encoding="utf-8") as f:
        print(f.read())

    banner("5) file a CONFIRMED audit by a non-runner identity, then re-grade -> PASS")
    audit_dir = os.path.join(WORK, "registry", "audits", EXP)
    os.makedirs(audit_dir)
    gc.write_canonical_json(os.path.join(audit_dir, "1-confirm.json"), {
        "schema_version": "grade-audit/1",
        "experiment": EXP,
        "auditor": "auditor-1",
        "outcome": "CONFIRMED",
        "date": "2026-07-15T12:00:00Z",
        "note": "independently re-derived the verdict from the frozen record and chained log",
    })
    verdict_gen.run(WORK, EXP, "coordinator-1", computed_at="2026-07-15T12:30:00Z")

    banner("6) governance ledger (audit_status CLI)")
    ledger = os.path.join(WORK, "registry", "audit-status.jsonl")
    with open(ledger, "w", encoding="utf-8") as f:
        f.write(gc.canonical_dumps({
            "experiment_id": EXP,
            "executed_by": "runner-1",
            "executor": "toy-harness",
            "independently_audited": "yes",
            "interpretive_assessed": "pending",
            "run_log_path": "results-log/%s.jsonl" % EXP,
            "run_script_path": "analysis.py",
            "verdict_path": "registry/verdicts/%s.json" % EXP,
            "note": "toy demo",
        }) + "\n")
    sys.stdout.flush()  # keep the subprocess's output in order under redirection
    subprocess.run([sys.executable, os.path.join(KIT_DIR, "audit_status.py"), "--root", WORK])

    print("\nAll artifacts are under: %s" % WORK)


if __name__ == "__main__":
    main()
