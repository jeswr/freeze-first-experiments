#!/usr/bin/env python3
"""append-only hash-chained log.

Every result body is appended as one JSON line and chained to the previous line, so the
log cannot be edited after the fact without breaking the chain. A `phase:"final"` entry
is only accepted against a frozen record whose `frozen_sha` matches; exploratory entries
carry no such requirement and can never flip a verdict.

Stdlib only. Usage:
    python3 log-append.py append --log run.jsonl --record exp-001 --phase final \\
        --frozen-sha <sha> --data '{"accuracy":0.83,"coverage":0.61}'
    python3 log-append.py verify --log run.jsonl
"""
import argparse
import datetime
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _lib import GENESIS, canonical, entry_hash, load_jsonl, verify_chain  # noqa: E402


def do_append(args) -> int:
    log = pathlib.Path(args.log)
    entries = load_jsonl(log) if log.exists() else []
    ok, msg = verify_chain(entries)
    if not ok:
        print(f"ERR_CHAIN_BROKEN before append: {msg}", file=sys.stderr)
        return 3
    if args.phase == "final" and not args.frozen_sha:
        print("ERR_FINAL_NEEDS_FROZEN_SHA: a final entry must pin a frozen record",
              file=sys.stderr)
        return 3

    prev = entries[-1]["entry_hash"] if entries else GENESIS
    payload = {
        "seq": len(entries),
        "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "record": args.record,
        "phase": args.phase,
        "frozen_sha": args.frozen_sha,
        "data": json.loads(args.data),
        "prev_hash": prev,
    }
    payload["entry_hash"] = entry_hash(prev, payload)
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(canonical(payload) + "\n")
    print(f"appended seq={payload['seq']} phase={args.phase} entry_hash={payload['entry_hash'][:12]}")
    return 0


def do_verify(args) -> int:
    entries = load_jsonl(args.log)
    ok, msg = verify_chain(entries)
    print(msg + f" ({len(entries)} entries)")
    return 0 if ok else 3


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("append")
    a.add_argument("--log", required=True)
    a.add_argument("--record", required=True)
    a.add_argument("--phase", choices=["final", "exploratory", "mock"], required=True)
    a.add_argument("--frozen-sha", default=None)
    a.add_argument("--data", required=True, help="JSON object of metric keys -> values")
    a.set_defaults(fn=do_append)
    v = sub.add_parser("verify")
    v.add_argument("--log", required=True)
    v.set_defaults(fn=do_verify)
    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
