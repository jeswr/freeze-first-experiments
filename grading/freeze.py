#!/usr/bin/env python3
"""freeze — pin a DRAFT experiment record and register its content hash.

    python3 freeze.py --experiment <id> --agent-id coordinator-1 \
        [--root <root>] [--frozen-at 2026-07-15T09:00:00Z]

A DELIBERATELY MINIMAL freeze step, sufficient to drive the grading loop: it
schema-validates registry/experiments/<id>.json, identity/PII-lints it, computes
the content hash (frozen_hash — status + frozen_sha256 excluded), stamps
{status:"FROZEN", frozen_sha256, frozen_at, frozen_by}, rewrites the record as
canonical JSON, and records id -> frozen_sha256 in registry/frozen-index.json.

Once frozen, any drift in the record's meaningful bytes is detected by every
downstream tool (log_append refuses a prereg_hash mismatch; verdict_gen and
report_gen refuse on *_FROZEN_DRIFT). A real deployment's freeze would add the
richer pre-registration checks (powered gates, pin recomputation, catch-all
verdict-rule lint, ...); those are out of scope for this grading kit.

Fail-closed refusals:
  *_FREEZE_INPUT   record missing/unreadable
  *_FREEZE_SCHEMA  record does not validate against the registry schema
  *_FREEZE_STATE   record is already FROZEN (re-freeze would move the pin)
"""

import argparse
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config
import grading_common as gc


def _p(root, parts):
    return os.path.join(root, *parts)


def _schema_path(name):
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), config.SCHEMA_DIR, name)


def _utc_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fail(code, msg):
    print("%s: %s" % (code, msg), file=sys.stderr)
    sys.exit(1)


def freeze(root, exp_id, agent_id, frozen_at=None):
    gc.require_pseudonym(agent_id, "--agent-id")
    rec_path = _p(root, config.EXPERIMENTS_DIR + ("%s.json" % exp_id,))
    if not os.path.isfile(rec_path):
        raise gc.GradeError(gc.errc("FREEZE_INPUT"), "%s does not exist" % rec_path)
    with open(rec_path, "r", encoding="utf-8") as f:
        record = json.load(f)

    if record.get("status") not in (None, "DRAFT"):
        raise gc.GradeError(gc.errc("FREEZE_STATE"),
                            "%s status is %r — only a DRAFT record may be frozen" % (exp_id, record.get("status")))
    if record.get("id") != exp_id:
        raise gc.GradeError(gc.errc("FREEZE_SCHEMA"),
                            "record id %r != --experiment %r" % (record.get("id"), exp_id))

    sv = record.get("schema_version")
    if sv not in config.REG_SCHEMA_FILES:
        raise gc.GradeError(gc.errc("FREEZE_SCHEMA"),
                            "schema_version %r is not one of %s" % (sv, sorted(config.REG_SCHEMA_FILES)))
    with open(_schema_path(config.REG_SCHEMA_FILES[sv]), "r", encoding="utf-8") as f:
        schema = json.load(f)
    errs = gc.validate_schema(record, schema)
    if errs:
        raise gc.GradeError(gc.errc("FREEZE_SCHEMA"), "; ".join(errs[:10]))

    gc.check_identity_fields(record)
    gc.require_no_account_strings(gc.canonical_bytes({k: v for k, v in record.items()
                                                      if k not in ("status", "frozen_sha256")}),
                                  "frozen record")

    # Stamp the freeze bookkeeping FIRST, then hash: frozen_hash excludes only
    # status + frozen_sha256, so frozen_at / frozen_by are part of the pinned
    # bytes and must be present before the digest is taken (otherwise a reader's
    # recomputation would drift). frozen_sha256 is the one field that cannot be
    # inside its own preimage, so it is set last.
    record["status"] = "FROZEN"
    record["frozen_at"] = frozen_at or _utc_now()
    record["frozen_by"] = agent_id
    digest = gc.frozen_hash(record)
    record["frozen_sha256"] = digest
    gc.write_canonical_json(rec_path, record)

    index_path = _p(root, config.FROZEN_INDEX)
    os.makedirs(os.path.dirname(index_path), exist_ok=True)
    index = {}
    if os.path.isfile(index_path):
        with open(index_path, "r", encoding="utf-8") as f:
            index = json.load(f)
    index[exp_id] = digest
    gc.write_canonical_json(index_path, index)
    return digest


def main():
    ap = argparse.ArgumentParser(description="Freeze a DRAFT experiment record and register its content hash.")
    ap.add_argument("--experiment", required=True)
    ap.add_argument("--agent-id", required=True, help="pseudonym stamped as frozen_by")
    ap.add_argument("--root", default=None)
    ap.add_argument("--frozen-at", default=None, help="UTC timestamp override (tests/determinism)")
    args = ap.parse_args()
    root = args.root or os.getcwd()
    try:
        digest = freeze(root, args.experiment, args.agent_id, args.frozen_at)
        print("%s frozen: %s" % (args.experiment, digest))
    except gc.GradeError as e:
        fail(e.code, str(e).split(": ", 1)[1])


if __name__ == "__main__":
    main()
