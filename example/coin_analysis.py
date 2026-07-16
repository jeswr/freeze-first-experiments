#!/usr/bin/env python3
"""coin_analysis — the PINNED analysis script for the coin-bias A/B example.

This is the toy domain's stand-in for a real analysis. It reads the eligible
run rows as JSONL on stdin (one canonical record per line, exactly as the grader
feeds them), tallies heads per arm, and emits ALL derived statistics as one JSON
document on stdout.

It is pinned by sha256 in the frozen pre-registration and re-verified before
every grade, so the numbers a verdict is computed from are exactly the numbers
this frozen code produces. This is the ONLY place derived statistics live: the
raw log carries only per-flip 0/1 outcomes; the rates and the delta are computed
here.

Output shape (the frozen record's metric pointers index into this):
  {"n":    {"<arm>": int,   ...},   # flips observed per arm
   "rate": {"<arm>": float, ...},   # heads-rate per arm
   "delta": float}                  # rate[treatment] - rate[control]

Stdlib only, deterministic.
"""

import json
import sys


def main():
    heads = {}
    total = {}
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        rec = json.loads(line)
        if rec.get("event") != "run":
            continue
        arm = (rec.get("config") or {}).get("arm")
        flips = (rec.get("metrics") or {}).get("flips")
        if arm is None or not isinstance(flips, list):
            continue
        heads[arm] = heads.get(arm, 0) + sum(1 for x in flips if x)
        total[arm] = total.get(arm, 0) + len(flips)

    rate = {arm: (heads[arm] / total[arm]) for arm in total if total[arm]}
    delta = None
    if "treatment" in rate and "control" in rate:
        delta = round(rate["treatment"] - rate["control"], 6)

    out = {
        "n": {arm: total[arm] for arm in sorted(total)},
        "rate": {arm: round(rate[arm], 6) for arm in sorted(rate)},
        "delta": delta,
    }
    sys.stdout.write(json.dumps(out, sort_keys=True))


if __name__ == "__main__":
    main()
