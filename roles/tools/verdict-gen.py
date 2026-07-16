#!/usr/bin/env python3
"""pure-function verdict generator.

The verdict is a PURE FUNCTION of (frozen record) + (hash-chained log). It exercises no
discretion: it verifies the chain, checks eligibility + completeness, evaluates the
pre-declared instrument gates and the single primary endpoint, and emits a verdict object.
A computed PASS is written as PASS-PENDING-AUDIT — an independent auditor must confirm it
before it becomes PASS.

Order: chain-verify -> eligibility (record frozen + final entries pin the frozen_sha) ->
completeness (required final keys present) -> instrument gates -> primary endpoint.

Stdlib only. Usage:
    python3 verdict-gen.py --record registry/experiments/exp-001.json \\
        --log run.jsonl --out registry/verdicts/exp-001.json
"""
import argparse
import datetime
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _lib import (aggregate, canonical, compare, load_jsonl,  # noqa: E402
                  record_sha, verify_chain)


def collect(final_entries, key):
    return [e["data"][key] for e in final_entries if key in e.get("data", {})]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--record", required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    rec = json.loads(pathlib.Path(args.record).read_text())
    entries = load_jsonl(args.log)

    # 1. chain-verify
    ok, msg = verify_chain(entries)
    if not ok:
        return emit(args, verdict_obj(rec, "INSTRUMENT-INVALID", reason=f"chain: {msg}"))

    # 2. eligibility
    if not rec.get("frozen"):
        return emit(args, verdict_obj(rec, "INELIGIBLE", reason="record not frozen"))
    if record_sha(rec) != rec.get("frozen_sha"):
        return emit(args, verdict_obj(rec, "INELIGIBLE", reason="frozen_sha mismatch"))
    finals = [e for e in entries if e.get("phase") == "final"]
    if not finals:
        return emit(args, verdict_obj(rec, "INCOMPLETE", reason="no final entries"))
    if any(e.get("frozen_sha") != rec["frozen_sha"] for e in finals):
        return emit(args, verdict_obj(rec, "INELIGIBLE", reason="final entry pins wrong frozen_sha"))

    # 3. completeness
    missing = [k for k in rec["required_final_keys"] if not collect(finals, k)]
    if missing:
        return emit(args, verdict_obj(rec, "INCOMPLETE", reason=f"missing keys {missing}"))

    # 4. instrument gates (a failed gate means the instrument cannot grade)
    gate_results = []
    gate_ok = True
    for g in rec.get("instrument_gates", []):
        val = aggregate(collect(finals, g["metric_key"]), g.get("aggregate", "mean"))
        passed = compare(val, g["comparator"], g["bound"])
        gate_ok = gate_ok and passed
        gate_results.append({"name": g["name"], "metric_key": g["metric_key"],
                             "computed_value": val, "comparator": g["comparator"],
                             "bound": g["bound"], "passed": passed})
    if not gate_ok:
        v = verdict_obj(rec, "INSTRUMENT-INVALID", reason="instrument gate failed")
        v["instrument_gates"] = gate_results
        return emit(args, v)

    # 5. primary endpoint
    pe = rec["primary_endpoint"]
    val = aggregate(collect(finals, pe["metric_key"]), pe["aggregate"])
    passed = compare(val, pe["comparator"], pe["threshold"], pe.get("margin", 0.0))
    verdict = "PASS-PENDING-AUDIT" if passed else "FAIL"

    v = verdict_obj(rec, verdict)
    v["primary"] = {"metric_key": pe["metric_key"], "aggregate": pe["aggregate"],
                    "computed_value": val, "comparator": pe["comparator"],
                    "threshold": pe["threshold"], "margin": pe.get("margin", 0.0),
                    "passed": passed}
    v["instrument_gates"] = gate_results
    v["n_final_entries"] = len(finals)
    return emit(args, v)


def verdict_obj(rec, verdict, reason=None):
    v = {
        "schema": "verdict/1",
        "id": rec.get("id"),
        "verdict": verdict,
        "frozen_sha": rec.get("frozen_sha"),
        "kill_criteria": rec.get("kill_criteria"),
        "extrapolation_envelope": rec.get("extrapolation_envelope"),
        "audit_state": "pending",
        "generated_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    if reason:
        v["reason"] = reason
    return v


def emit(args, v) -> int:
    text = canonical(v)
    if args.out:
        p = pathlib.Path(args.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text + "\n")
    print(text)
    return 0 if v["verdict"] in ("PASS-PENDING-AUDIT", "FAIL") else 4


if __name__ == "__main__":
    raise SystemExit(main())
