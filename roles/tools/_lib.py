"""Shared helpers for the honesty-tooling reference implementations.

Stdlib only (json, hashlib). This module is part of the kit, not project code — the
tools import it for canonical hashing and the append-only log chain. Everything here is
a pure function.
"""
import hashlib
import json

GENESIS = "GENESIS"


def canonical(obj) -> str:
    """Deterministic JSON encoding used for every hash in the kit."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_str(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def record_sha(record: dict) -> str:
    """Content hash of a pre-registration record, ignoring freeze bookkeeping."""
    stripped = {k: v for k, v in record.items()
                if k not in ("frozen_sha", "frozen_at_utc", "frozen")}
    return sha256_str(canonical(stripped))


def entry_hash(prev_hash: str, payload: dict) -> str:
    """Hash-chain link: depends on the previous link and this entry's payload."""
    body = {k: v for k, v in payload.items() if k != "entry_hash"}
    return sha256_str(prev_hash + "\n" + canonical(body))


def load_jsonl(path) -> list:
    out = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def verify_chain(entries: list) -> tuple:
    """Return (ok, message). Walks the append-only log and re-derives every hash."""
    prev = GENESIS
    for i, e in enumerate(entries):
        if e.get("seq") != i:
            return False, f"seq mismatch at index {i}: got {e.get('seq')}"
        if e.get("prev_hash") != prev:
            return False, f"prev_hash break at seq {i}"
        expect = entry_hash(prev, e)
        if e.get("entry_hash") != expect:
            return False, f"entry_hash mismatch at seq {i}"
        prev = e["entry_hash"]
    return True, "chain verified"


def aggregate(values: list, how: str):
    """Pure aggregation used by the verdict generator. No discretion lives here."""
    nums = [v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
    if how == "count":
        return len(values)
    if not nums:
        return None
    if how == "mean":
        return sum(nums) / len(nums)
    if how == "sum":
        return sum(nums)
    if how == "last":
        return nums[-1]
    if how == "min":
        return min(nums)
    if how == "max":
        return max(nums)
    raise ValueError(f"unknown aggregate '{how}'")


def compare(value, comparator: str, threshold, margin=0.0) -> bool:
    if value is None:
        return False
    if comparator == ">=":
        return value >= threshold
    if comparator == "<=":
        return value <= threshold
    if comparator == "noninferiority":
        # value is not worse than threshold by more than margin (higher-is-better)
        return value >= threshold - margin
    raise ValueError(f"unknown comparator '{comparator}'")
