#!/usr/bin/env python3
"""A trivial PINNED analysis script (the toy stand-in for a domain analysis).

Reads eligible run rows as JSONL on stdin (one canonical record per line, as
verdict_gen feeds them), aggregates a per-item correctness list by arm, and
emits ALL derived statistics as one JSON document on stdout. verdict_gen pins
this file by sha256 and re-verifies it before every run, so the numbers a
verdict is computed from are exactly the numbers this frozen code produces.

This is where — and the ONLY place where — derived statistics live. The raw log
carries only per-item 0/1 correctness; the delta and the accuracies are computed
here. Stdlib only, deterministic.

Output shape (the frozen record's metric pointers index into this):
  {"n": {"<arm>": int, ...},
   "acc": {"<arm>": float, ...},
   "delta": float}          # acc[treatment] - acc[control]
"""

import json
import sys


def main():
    correct = {}
    total = {}
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        rec = json.loads(line)
        if rec.get("event") != "run":
            continue
        arm = (rec.get("config") or {}).get("arm")
        items = (rec.get("metrics") or {}).get("item_correct")
        if arm is None or not isinstance(items, list):
            continue
        correct[arm] = correct.get(arm, 0) + sum(1 for x in items if x)
        total[arm] = total.get(arm, 0) + len(items)

    acc = {arm: (correct[arm] / total[arm]) for arm in total if total[arm]}
    delta = None
    if "treatment" in acc and "control" in acc:
        delta = round(acc["treatment"] - acc["control"], 6)

    out = {
        "n": {arm: total[arm] for arm in sorted(total)},
        "acc": {arm: round(acc[arm], 6) for arm in sorted(acc)},
        "delta": delta,
    }
    sys.stdout.write(json.dumps(out, sort_keys=True))


if __name__ == "__main__":
    main()
