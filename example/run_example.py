#!/usr/bin/env python3
"""run_example — the freeze-first lifecycle, end to end, on a neutral toy domain.

    python3 example/run_example.py

A tiny coin-bias A/B: does a candidate coin-minting process ("treatment") land
heads at a higher rate than the current process ("control")? We drive the whole
lifecycle on the STAGED grading tools (nothing domain-specific in the engine):

  1. PRE-REGISTER  write a DRAFT grade-reg/1 record: hypothesis, two arms
     (treatment + a matched control), a pinned analysis script + declared output
     pointers, one primary endpoint, closed boolean verdict rules, and the
     verbatim kill criterion + scope envelope.
  2. FREEZE        content-hash the record and register id -> frozen_sha256.
                   From here any drift in its meaningful bytes is detected.
  3. RUN RECORD    append four hash-chained final-phase run rows (2 arms x 2
                   seeds) carrying only RAW per-flip 0/1 outcomes.
  4. GRADE         the grader recomputes the frozen hash, re-verifies the pinned
                   analysis by sha256, runs it over the eligible rows, evaluates
                   the frozen rules, and emits the official verdict. A PASS is
                   held to PASS-PENDING-AUDIT.
  5. INTEGRITY     the append-only chain verifies; the frozen hash matches the
                   index; and a deliberate one-byte tamper of the frozen record
                   is caught fail-closed (then reverted).
  6. AUDIT -> PASS an independent (non-runner) CONFIRMED audit flips the verdict
                   from PASS-PENDING-AUDIT to PASS.

The run records this script authors use fixed timestamps; the grader stamps a
live UTC timestamp on its own internal `unblind` log line, so the full log is
not byte-identical across runs. The lifecycle and the final verdict are
reproducible. Exit code 0 == the whole lifecycle ran green.
"""

import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(HERE)
GRADING = os.path.join(KIT, "grading")
# Drive the STAGED grading tools directly (the framework's engine).
sys.path.insert(0, GRADING)

import grading_common as gc  # noqa: E402
import freeze  # noqa: E402
import log_append  # noqa: E402
import verdict_gen  # noqa: E402
import report_gen  # noqa: E402

WORK = os.path.join(HERE, "work")
EXP = "coinbias"


def banner(msg):
    print("\n" + "=" * 72 + "\n== %s\n" % msg + "=" * 72)


def build_draft(analysis_sha):
    # A neutral placeholder digest for the (out-of-band) prereg prose document.
    doc = gc.sha256_hex(b"coin-bias A/B prereg doc v1")
    return {
        "schema_version": "grade-reg/1",
        "id": EXP,
        "title": "Coin-bias A/B: candidate mint vs current mint",
        "hypotheses": [
            "H1: coins from the treatment (candidate) process land heads at a higher "
            "rate than coins from the control (current) process."
        ],
        "prereg_doc": {"path": "prereg/coinbias.md", "sha256": doc},
        "design": {
            "independent_vars": [{"name": "arm", "levels": ["treatment", "control"]}],
            "dependent_vars": [
                {"name": "heads_rate", "unit": "proportion", "better": "higher",
                 "definition": "fraction of flips that land heads, per arm"}
            ],
            "arms_mandatory_baselines": ["control"],
            "seeds": [1, 2],
            "n_planned": {"per_arm_per_seed_flips": 20},
        },
        "pins": {
            "named_pins": {"flip_protocol": gc.sha256_hex(b"flip protocol v1: 20 flips/seed, fair table")},
            "analysis_script": {
                "path": "analysis.py",
                "sha256": analysis_sha,
                "output_fields": ["/delta", "/rate/treatment", "/rate/control",
                                  "/n/treatment", "/n/control"],
            },
        },
        "analysis_plan_ref": {"path": "prereg/coinbias.md", "anchor": "#analysis", "sha256": doc},
        "endpoints": [
            {"id": "delta", "role": "primary", "metric": "/delta",
             "test": "delta = heads_rate(treatment) - heads_rate(control); PASS if delta >= 0.05",
             "smallest_effect_of_interest": {"type": "absolute_rate_difference", "value": 0.05}},
            {"id": "rate_treatment", "role": "secondary", "metric": "/rate/treatment",
             "test": "treatment heads-rate (descriptive)"},
            {"id": "rate_control", "role": "secondary", "metric": "/rate/control",
             "test": "control heads-rate (descriptive)"},
        ],
        # Closed boolean rules, evaluated top-down; first match wins. The last
        # rule is a trivially-true catch-all so a verdict is never left undefined.
        "verdict_rules": [
            {"verdict": "FAIL", "when": {"op": "lt", "a": {"metric": "/delta"}, "b": {"const": 0.0}}},
            {"verdict": "PASS", "when": {"op": "gte", "a": {"metric": "/delta"}, "b": {"const": 0.05}}},
            {"verdict": "NULL", "when": {"op": "gte", "a": {"metric": "/delta"}, "b": {"const": -1.0}}},
        ],
        "kill_criterion_verbatim":
            "If the treatment process does not raise the heads-rate over control by at "
            "least 0.05, the candidate process is not worth adopting.",
        "scope_envelope_verbatim":
            "This result is bounded to the toy coin-bias dataset and the two arms measured; "
            "it extrapolates to no other process, population, or measurement condition.",
        "budget": {"usd_cap": 0},
        "status": "DRAFT",
    }


def append_run(arm, seed, flips, ts):
    body = {
        "event": "run",
        "phase": "final",
        "prereg_hash": _frozen_sha(),
        "config": {"arm": arm, "seed": seed},
        "metrics": {"flips": flips},   # RAW per-flip outcomes only (no rates/deltas)
        "exit": "ok",
    }
    log_append.append_record(WORK, EXP, "runner-1", body, ts=ts)


def _frozen_sha():
    import json
    with open(os.path.join(WORK, "registry", "frozen-index.json"), encoding="utf-8") as f:
        return json.load(f)[EXP]


def main():
    if os.path.isdir(WORK):
        shutil.rmtree(WORK)
    os.makedirs(os.path.join(WORK, "registry", "experiments"))

    # The pinned analysis lives inside the working root (the grader runs it with
    # cwd=root and resolves its path relative to root).
    shutil.copyfile(os.path.join(HERE, "coin_analysis.py"), os.path.join(WORK, "analysis.py"))
    analysis_sha = gc.file_sha256(os.path.join(WORK, "analysis.py"))

    banner("1) PRE-REGISTER + 2) FREEZE")
    record = build_draft(analysis_sha)
    rec_path = os.path.join(WORK, "registry", "experiments", "%s.json" % EXP)
    gc.write_canonical_json(rec_path, record)
    digest = freeze.freeze(WORK, EXP, "coordinator-1", frozen_at="2026-01-02T09:00:00Z")
    print("frozen content hash: %s" % digest)

    banner("3) RUN RECORD — four hash-chained final-phase rows (2 arms x 2 seeds)")
    # treatment lands heads more often than control (a clear, non-degenerate contrast).
    append_run("treatment", 1, [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0], "2026-01-02T10:00:00Z")
    append_run("treatment", 2, [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0], "2026-01-02T10:05:00Z")
    append_run("control",   1, [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0], "2026-01-02T10:10:00Z")
    append_run("control",   2, [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0], "2026-01-02T10:15:00Z")
    records, _ = gc.read_log(os.path.join(WORK, "results-log", "%s.jsonl" % EXP))
    print("results-log has %d lines (chain verified on every read)" % len(records))

    banner("4) GRADE — PASS is held to PASS-PENDING-AUDIT until an independent audit confirms")
    verdict_gen.run(WORK, EXP, "coordinator-1", computed_at="2026-01-02T11:00:00Z")

    banner("5) INTEGRITY CHECKS")
    _integrity_checks(digest)

    banner("6) render the fixed-template report")
    report_gen.render(WORK, EXP)
    report_path = os.path.join(WORK, "reports", "auto", EXP, "verdict-%s.md" % EXP)
    with open(report_path, encoding="utf-8") as f:
        print(f.read())

    banner("7) file a CONFIRMED audit by a non-runner identity, then re-grade -> PASS")
    audit_dir = os.path.join(WORK, "registry", "audits", EXP)
    os.makedirs(audit_dir)
    gc.write_canonical_json(os.path.join(audit_dir, "1-confirm.json"), {
        "schema_version": "grade-audit/1",
        "experiment": EXP,
        "auditor": "auditor-1",
        "outcome": "CONFIRMED",
        "date": "2026-01-02T12:00:00Z",
        "note": "independently re-derived the verdict from the frozen record and chained log",
    })
    verdict_gen.run(WORK, EXP, "coordinator-1", computed_at="2026-01-02T12:30:00Z")

    final = _read_verdict()
    if final != "PASS":
        print("\nEXAMPLE FAILED: expected final verdict PASS, got %r" % final, file=sys.stderr)
        return 1
    print("\nEXAMPLE OK: lifecycle ran green; final verdict = PASS")
    print("All artifacts are under: %s" % WORK)
    return 0


def _read_verdict():
    import json
    with open(os.path.join(WORK, "registry", "verdicts", "%s.json" % EXP), encoding="utf-8") as f:
        return json.load(f)["verdict"]


def _integrity_checks(expected_digest):
    import json
    # (a) append-only chain verifies (read_log raises on any break).
    log_path = os.path.join(WORK, "results-log", "%s.jsonl" % EXP)
    records, _ = gc.read_log(log_path)
    print("  [ok] append-only hash chain verifies (%d lines)" % len(records))

    # (b) the frozen record still hashes to the registered index entry.
    rec_path = os.path.join(WORK, "registry", "experiments", "%s.json" % EXP)
    with open(rec_path, "r", encoding="utf-8") as f:
        record = json.load(f)
    with open(os.path.join(WORK, "registry", "frozen-index.json"), encoding="utf-8") as f:
        index = json.load(f)
    assert gc.frozen_hash(record) == index[EXP] == expected_digest, "frozen hash drifted"
    print("  [ok] frozen record hash == registered index == %s" % expected_digest[:16] + "...")

    # (c) TAMPER TEST: mutate one byte of the frozen record and confirm the grader
    #     refuses fail-closed (*_FROZEN_DRIFT). Then revert to the exact bytes.
    with open(rec_path, "rb") as f:
        original = f.read()
    tampered = record.copy()
    tampered["title"] = record["title"] + " (tampered)"
    gc.write_canonical_json(rec_path, tampered)
    try:
        verdict_gen.run(WORK, EXP, "coordinator-1", computed_at="2026-01-02T11:30:00Z")
    except gc.GradeError as e:
        assert "FROZEN_DRIFT" in e.code, "expected FROZEN_DRIFT, got %s" % e.code
        print("  [ok] one-byte tamper of the frozen record was caught fail-closed: %s" % e.code)
    else:
        raise AssertionError("tamper was NOT detected — integrity guarantee broken")
    finally:
        with open(rec_path, "wb") as f:
            f.write(original)   # revert to byte-identical frozen state
    # Confirm the revert restored the frozen hash.
    with open(rec_path, "r", encoding="utf-8") as f:
        assert gc.frozen_hash(json.load(f)) == expected_digest, "revert did not restore frozen bytes"
    print("  [ok] frozen record reverted to its original bytes")


if __name__ == "__main__":
    raise SystemExit(main())
