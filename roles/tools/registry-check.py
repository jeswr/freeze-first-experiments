#!/usr/bin/env python3
"""registry-check: lint registry consistency.

Checks that every verdict traces to a frozen record, that PASS state and audit state agree
(a computed PASS is PASS-PENDING-AUDIT until audit_state == "confirmed"), and that the
assumptions register is well formed (EXTRAPOLATION entries are non-load-bearing and carry a
resolution_path). A verdict with no frozen-record trace cannot ship.

Expected layout (override with flags):
    <registry>/experiments/<id>.json   frozen pre-registration records
    <registry>/verdicts/<id>.json      verdict objects
    <registry>/assumptions.jsonl       append-only assumptions register

Stdlib only. Usage:
    python3 registry-check.py --registry ./registry
Exit code 0 = clean, 1 = violations.
"""
import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _lib import record_sha  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--registry", default="./registry")
    args = ap.parse_args()
    root = pathlib.Path(args.registry)
    v = []

    exp_dir = root / "experiments"
    ver_dir = root / "verdicts"

    # verdicts trace to a frozen record; PASS/audit states agree
    for vf in sorted(ver_dir.glob("*.json")) if ver_dir.exists() else []:
        verdict = json.loads(vf.read_text())
        rec_path = exp_dir / f"{verdict.get('id')}.json"
        if not rec_path.exists():
            v.append(f"{vf.name}: no frozen record for id '{verdict.get('id')}'")
            continue
        rec = json.loads(rec_path.read_text())
        if not rec.get("frozen"):
            v.append(f"{vf.name}: referenced record is not frozen")
        if rec.get("frozen_sha") != verdict.get("frozen_sha"):
            v.append(f"{vf.name}: frozen_sha does not match the record")
        if record_sha(rec) != rec.get("frozen_sha"):
            v.append(f"{rec_path.name}: record content does not match its own frozen_sha")
        verd = verdict.get("verdict")
        audit = verdict.get("audit_state")
        if verd == "PASS" and audit != "confirmed":
            v.append(f"{vf.name}: verdict PASS but audit_state != confirmed "
                     f"(a computed PASS stays PASS-PENDING-AUDIT)")
        if verd == "PASS-PENDING-AUDIT" and audit not in (None, "pending"):
            v.append(f"{vf.name}: PASS-PENDING-AUDIT with unexpected audit_state '{audit}'")

    # assumptions register
    reg = root / "assumptions.jsonl"
    if reg.exists():
        current = {}
        for n, line in enumerate(reg.read_text().splitlines(), 1):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as e:
                v.append(f"assumptions.jsonl:{n}: invalid JSON ({e})")
                continue
            if "id" not in obj:
                v.append(f"assumptions.jsonl:{n}: missing id")
                continue
            current[obj["id"]] = obj  # last line for an id wins
        for aid, obj in current.items():
            if obj.get("tag") == "EXTRAPOLATION":
                if obj.get("load_bearing") is not False:
                    v.append(f"{aid}: EXTRAPOLATION must have load_bearing:false")
                if not obj.get("resolution_path"):
                    v.append(f"{aid}: EXTRAPOLATION must carry a resolution_path")

    for msg in v:
        print(msg, file=sys.stderr)
    if v:
        print(f"registry-check: {len(v)} violation(s)", file=sys.stderr)
        return 1
    print("registry-check: clean")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
