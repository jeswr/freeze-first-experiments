#!/usr/bin/env python3
"""log_append — the ONLY writer to results-log/<id>.jsonl.

    python3 log_append.py --experiment <id> --agent-id runner-1 \
        --record <partial.json | -> [--root <root>] [--ts 2026-07-11T09:14:12Z]

The caller supplies the record BODY (event, phase, config, metrics, cost,
artifacts, exit, error, prereg_hash, ...). The tool stamps what the caller may
never set: `seq` (strictly increasing from 0), `prev_sha256` (sha256 of the
previous line's exact bytes, incl. its newline; genesis = 64 zeros), `ts`
(UTC, unless overridden for tests), `runner` (from --agent-id), and
`schema_version`. It then chain-verifies the whole existing file, validates
the stamped record, and appends one canonical-JSON line.

Fail-closed refusals (codes carry the configured prefix, e.g. ERR_GRADE_*):
  *_CHAIN            existing log fails chain verification — nothing is appended
  *_SCHEMA          record does not validate, or an event-conditional
                    requirement is missing
  *_NOT_FROZEN      experiment absent from the frozen index
  *_PREREG_HASH     record's prereg_hash != frozen_sha256 in the index
  *_DERIVED_STAT    metrics contain derived / verdict-adjacent statistics
                    (p-values, effect sizes, CIs, TOST/Holm outputs, ...)
  *_STAMPED_FIELD   caller tried to supply seq/prev_sha256/ts/runner
  *_SUPERSEDE_OK    supersede targets a successful run (exit=="ok") — you
                    cannot re-roll results you don't like
  *_SUPERSEDE_RUN   a run row's `supersedes` retry channel is malformed
                    (present on a non-run event, missing a non-empty reason,
                    duplicate targets, a target hash matching no existing log
                    line, or a target that is not an exit=="ok" run row of the
                    SAME config.arm and phase, or is already superseded). Row
                    identity = sha256 of the replaced line's exact bytes incl.
                    newline. Self/forward/cyclic references are structurally
                    impossible (a target must already be a chain line, so a row
                    would need its own SHA-256 fixed point to reference itself).
                    This channel is the ONLY lawful replacement of a successful
                    row — the replacement lands in the SAME append that retires
                    the old one, in-chain and auditor-visible.
  *_ACCOUNT_IN_RECORD  account-identifying material in the line bytes

Minimal-spine note: a full status machine (refuse phase:"final" unless status
is RUNNING) is reduced to "the experiment is FROZEN and the prereg hash
matches". Defence in depth is unchanged: verdict_gen re-filters eligibility.
"""

import argparse
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config
import grading_common as gc

STAMPED = ("seq", "prev_sha256", "ts", "runner", "schema_version")
RUN_REQUIRED = ("phase", "config", "metrics", "exit")


def _p(root, parts):
    return os.path.join(root, *parts)


def _schema_path(name):
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), config.SCHEMA_DIR, name)


def _utc_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fail(code, msg):
    print("%s: %s" % (code, msg), file=sys.stderr)
    sys.exit(1)


def append_record(root, experiment, agent_id, body, ts=None):
    """Core append path (importable — verdict_gen uses it for the unblind line).

    Returns the stamped record. Raises gc.GradeError on any refusal.
    """
    gc.require_pseudonym(agent_id, "--agent-id")
    for k in STAMPED:
        if k in body:
            raise gc.GradeError(gc.errc("STAMPED_FIELD"),
                                "%r is tooling-stamped and may not be supplied" % k)

    index_path = _p(root, config.FROZEN_INDEX)
    if not os.path.isfile(index_path):
        raise gc.GradeError(gc.errc("NOT_FROZEN"), "%s does not exist" % os.path.join(*config.FROZEN_INDEX))
    with open(index_path, "r", encoding="utf-8") as f:
        index = json.load(f)
    if experiment not in index:
        raise gc.GradeError(gc.errc("NOT_FROZEN"), "%s is not FROZEN (absent from the frozen index); "
                            "nothing run pre-freeze can feed a verdict" % experiment)
    if body.get("prereg_hash") != index[experiment]:
        raise gc.GradeError(gc.errc("PREREG_HASH"), "record prereg_hash %r != frozen_sha256 %s"
                            % (body.get("prereg_hash"), index[experiment]))

    log_path = _p(root, config.RESULTS_LOG_DIR + ("%s.jsonl" % experiment,))
    records, raw_lines = gc.read_log(log_path)  # raises *_CHAIN on tamper

    record = dict(body)
    record["schema_version"] = config.LOG_SCHEMA_VERSION
    record["experiment"] = experiment
    record["seq"] = len(records)
    record["prev_sha256"] = gc.sha256_hex(raw_lines[-1]) if raw_lines else gc.GENESIS
    record["ts"] = ts or _utc_now()
    record["runner"] = agent_id

    with open(_schema_path(config.LOG_SCHEMA), "r", encoding="utf-8") as f:
        schema = json.load(f)
    errs = gc.validate_schema(record, schema)
    if errs:
        raise gc.GradeError(gc.errc("SCHEMA"), "; ".join(errs[:10]))

    event = record["event"]
    if "supersedes" in record and event != "run":
        raise gc.GradeError(gc.errc("SUPERSEDE_RUN"),
                            "supersedes is lawful only on event:\"run\" rows (retry supersession)")
    if event == "run":
        missing = [k for k in RUN_REQUIRED if k not in record]
        if missing:
            raise gc.GradeError(gc.errc("SCHEMA"), "run record missing: %s" % ", ".join(missing))
        forbidden = gc.find_forbidden_metric_keys(record["metrics"])
        if forbidden:
            raise gc.GradeError(
                gc.errc("DERIVED_STAT"),
                "raw run metrics may not contain derived statistics: %s" % ", ".join(forbidden),
            )
        # config_sha256 is derivable; stamp it if absent, verify it if present.
        want = gc.canonical_sha256(record["config"])
        if record.setdefault("config_sha256", want) != want:
            raise gc.GradeError(gc.errc("SCHEMA"), "config_sha256 does not match canonical hash of config")
        sup = record.get("supersedes")
        if sup is not None:
            # Retry-supersession channel: schema guarantees a non-empty list of
            # 64-hex strings; the semantic checks here are fail-closed. Targets
            # must ALREADY be chain lines, so forward/self/cyclic references
            # cannot be appended (a self-reference would need a SHA-256 fixed
            # point).
            if len(set(sup)) != len(sup):
                raise gc.GradeError(gc.errc("SUPERSEDE_RUN"), "supersedes carries duplicate targets")
            if not isinstance(record.get("reason"), str) or not record["reason"].strip():
                raise gc.GradeError(gc.errc("SUPERSEDE_RUN"),
                                    "a run row carrying supersedes must state a non-empty reason")
            new_arm = (record.get("config") or {}).get("arm")
            if not isinstance(new_arm, str) or not new_arm:
                raise gc.GradeError(gc.errc("SUPERSEDE_RUN"),
                                    "a run row carrying supersedes must declare a string config.arm")
            row_hashes = [gc.sha256_hex(raw) for raw in raw_lines]
            already = set()
            for prior in records:
                for t in prior.get("supersedes") or []:
                    already.add(t)
            for t in sup:
                if t not in row_hashes:
                    raise gc.GradeError(gc.errc("SUPERSEDE_RUN"),
                                        "supersede target %s… matches no existing log line "
                                        "(row identity = sha256 of the line's exact bytes incl. newline)"
                                        % t[:12])
                target = records[row_hashes.index(t)]
                if target.get("event") != "run":
                    raise gc.GradeError(gc.errc("SUPERSEDE_RUN"),
                                        "supersede target seq %d is not a run row" % target["seq"])
                if target.get("exit") != "ok":
                    raise gc.GradeError(gc.errc("SUPERSEDE_RUN"),
                                        "supersede target seq %d has exit %r — annotate failed rows "
                                        "with event:\"supersede\" instead; the retry channel replaces "
                                        "SUCCESSFUL rows only (they alone reach the scorer)"
                                        % (target["seq"], target.get("exit")))
                if (target.get("config") or {}).get("arm") != new_arm:
                    raise gc.GradeError(gc.errc("SUPERSEDE_RUN"),
                                        "supersede target seq %d config.arm %r != %r — a retry may "
                                        "only replace a row of its OWN arm"
                                        % (target["seq"], (target.get("config") or {}).get("arm"), new_arm))
                if target.get("phase") != record.get("phase"):
                    raise gc.GradeError(gc.errc("SUPERSEDE_RUN"),
                                        "supersede target seq %d phase %r != %r — a retry may only "
                                        "replace a row of its own phase"
                                        % (target["seq"], target.get("phase"), record.get("phase")))
                if t in already:
                    raise gc.GradeError(gc.errc("SUPERSEDE_RUN"),
                                        "supersede target seq %d is already superseded — supersede "
                                        "the LATEST row of the chain instead" % target["seq"])
    elif event == "supersede":
        if "target_seq" not in record or "reason" not in record:
            raise gc.GradeError(gc.errc("SCHEMA"), "supersede requires target_seq and reason")
        t = record["target_seq"]
        if t >= len(records):
            raise gc.GradeError(gc.errc("SCHEMA"), "supersede target_seq %d does not exist" % t)
        target = records[t]
        if target.get("event") != "run":
            raise gc.GradeError(gc.errc("SCHEMA"), "supersede target seq %d is not a run record" % t)
        if target.get("exit") == "ok":
            raise gc.GradeError(gc.errc("SUPERSEDE_OK"),
                                "supersede is valid only when the target's exit != \"ok\"")

    gc.check_identity_fields(record)
    line = (gc.canonical_dumps(record) + "\n").encode("utf-8")
    gc.require_no_account_strings(line, "log line bytes")

    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    with open(log_path, "ab") as f:
        f.write(line)
    return record


def main():
    ap = argparse.ArgumentParser(description="Append one record to the hash-chained results log (fail-closed).")
    ap.add_argument("--experiment", required=True)
    ap.add_argument("--agent-id", required=True, help="pseudonymous identity, e.g. runner-1")
    ap.add_argument("--record", required=True, help="path to partial record JSON, or - for stdin")
    ap.add_argument("--root", default=None)
    ap.add_argument("--ts", default=None, help="UTC timestamp override (tests/determinism)")
    args = ap.parse_args()

    root = args.root or os.getcwd()
    try:
        if args.record == "-":
            body = json.load(sys.stdin)
        else:
            with open(args.record, "r", encoding="utf-8") as f:
                body = json.load(f)
        rec = append_record(root, args.experiment, args.agent_id, body, ts=args.ts)
        print(gc.canonical_dumps(rec))
    except gc.GradeError as e:
        fail(e.code, str(e).split(": ", 1)[1])
    except (FileNotFoundError, json.JSONDecodeError) as e:
        fail(gc.errc("IO"), str(e))


if __name__ == "__main__":
    main()
