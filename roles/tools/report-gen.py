#!/usr/bin/env python3
"""render-only reporter.

Renders a verdict object (+ its frozen record) into a Markdown readout. It computes
NOTHING — every number is copied from the verdict. Nulls and negatives are shown at equal
prominence; the kill criterion and extrapolation envelope are reproduced verbatim; a
PASS-PENDING-AUDIT verdict is banner-flagged MEASURED-UNAUDITED.

Stdlib only. Usage:
    python3 report-gen.py --verdict registry/verdicts/exp-001.json \\
        [--record registry/experiments/exp-001.json] [--out report.md]
"""
import argparse
import json
import pathlib


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--verdict", required=True)
    ap.add_argument("--record", default=None)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    v = json.loads(pathlib.Path(args.verdict).read_text())
    rec = json.loads(pathlib.Path(args.record).read_text()) if args.record else {}

    L = []
    L.append(f"# Verdict: {v.get('id')} — {v['verdict']}")
    L.append("")
    if v["verdict"] == "PASS-PENDING-AUDIT":
        L.append("> **MEASURED-UNAUDITED (PASS-PENDING-AUDIT).** This PASS is not confirmed "
                 "until an INDEPENDENT auditor (different implementation/model/vendor) "
                 "reproduces it. Do not cite it as an established result yet.")
        L.append("")
    if v.get("reason"):
        L.append(f"Reason: {v['reason']}")
        L.append("")
    if rec.get("claim"):
        L.append(f"**Claim:** {rec['claim']}")
        L.append("")

    p = v.get("primary")
    if p:
        L.append("## Primary endpoint")
        L.append(f"- metric: `{p['metric_key']}` ({p['aggregate']})")
        L.append(f"- computed value: **{p['computed_value']}**")
        L.append(f"- rule: value {p['comparator']} {p['threshold']}"
                 + (f" (margin {p['margin']})" if p.get('margin') else ""))
        L.append(f"- passed: **{p['passed']}**")
        L.append("")

    if v.get("instrument_gates"):
        L.append("## Instrument gates (validated-instrument condition)")
        for g in v["instrument_gates"]:
            L.append(f"- `{g['name']}`: {g['computed_value']} {g['comparator']} {g['bound']} "
                     f"-> {'ok' if g['passed'] else 'FAILED'}")
        L.append("")

    if "n_final_entries" in v:
        L.append(f"Final log entries graded: {v['n_final_entries']}")
        L.append("")

    L.append("## Kill criterion (verbatim)")
    L.append(f"> {v.get('kill_criteria', '(none recorded)')}")
    L.append("")
    L.append("## Extrapolation envelope (verbatim, binding)")
    L.append(f"> {v.get('extrapolation_envelope', '(none recorded)')}")
    L.append("")
    L.append(f"Audit state: **{v.get('audit_state', 'pending')}**  |  "
             f"frozen_sha `{str(v.get('frozen_sha'))[:12]}`  |  "
             f"generated {v.get('generated_at_utc')}")

    text = "\n".join(L) + "\n"
    if args.out:
        pathlib.Path(args.out).write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
