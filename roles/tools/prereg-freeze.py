#!/usr/bin/env python3
"""freeze-before-run: freeze a pre-registration record before any final run.

Reads a DRAFT record (JSON), validates that the fields a mechanical verdict needs are
present, stamps a content hash (`frozen_sha`) + UTC timestamp, and writes the frozen copy
to <registry>/experiments/<id>.json. A run is only lawful against a frozen record; the
runner and verdict generator refuse anything whose `frozen_sha` does not match.

Stdlib only. Usage:
    python3 prereg-freeze.py --record draft.json --registry ./registry
"""
import argparse
import datetime
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _lib import canonical, record_sha  # noqa: E402

REQUIRED = ["id", "claim", "primary_endpoint", "arms", "kill_criteria",
            "extrapolation_envelope", "power", "required_final_keys"]
PRIMARY_REQUIRED = ["metric_key", "aggregate", "comparator", "threshold"]


def validate(rec: dict) -> list:
    errs = []
    for k in REQUIRED:
        if k not in rec:
            errs.append(f"ERR_MISSING_FIELD: {k}")
    pe = rec.get("primary_endpoint", {})
    for k in PRIMARY_REQUIRED:
        if k not in pe:
            errs.append(f"ERR_MISSING_PRIMARY_FIELD: {k}")
    if isinstance(rec.get("arms"), list) and len(rec["arms"]) < 2:
        errs.append("ERR_NO_CONTROL: need a baseline/matched-control arm, not treatment-alone")
    if not str(rec.get("kill_criteria", "")).strip():
        errs.append("ERR_EMPTY_KILL_CRITERIA")
    return errs


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--record", required=True)
    ap.add_argument("--registry", default="./registry")
    args = ap.parse_args()

    rec = json.loads(pathlib.Path(args.record).read_text())
    errs = validate(rec)
    if errs:
        for e in errs:
            print(e, file=sys.stderr)
        return 2
    if rec.get("frozen"):
        print("ERR_ALREADY_FROZEN: mint a new id instead of re-freezing", file=sys.stderr)
        return 2

    rec["frozen"] = True
    rec["frozen_sha"] = record_sha(rec)
    rec["frozen_at_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()

    outdir = pathlib.Path(args.registry) / "experiments"
    outdir.mkdir(parents=True, exist_ok=True)
    out = outdir / f"{rec['id']}.json"
    out.write_text(canonical(rec) + "\n")
    print(f"frozen {rec['id']} -> {out}")
    print(f"frozen_sha {rec['frozen_sha']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
