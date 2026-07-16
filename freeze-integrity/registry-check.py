#!/usr/bin/env python3
"""registry-check — the integrity lint. Pre-push-hook safe.

    python3 registry-check.py [--root <project>]
        [--chain] [--frozen-drift] [--corpus-pins] [--account-lint]
        [--append-only] [--claims] [--reuse]

With no selector flags, ALL checks run. Exit 0 only if every check passes;
any violation prints a named ERR_* finding and exits 1.

Checks:
  --chain         every <LOG_DIR>/*.jsonl chain-verifies (prev_sha256 over the
                  previous line's exact bytes incl. newline; genesis 64 zeros;
                  seq strictly increasing from 0) and every line parses,
                  schema-validates, and (for runs) contains no derived stats.
  --frozen-drift  every id in the frozen index has a record file whose
                  recomputed frozen hash (canonical bytes minus status +
                  frozen_sha256) equals the index entry AND the in-record
                  frozen_sha256, with status at or past FROZEN.
  --corpus-pins   every frozen record carrying the current content-pin recipe
                  has its non-placeholder corpus digests reproduced from
                  <DATA_DIR>/<corpus>/; unknown-recipe records WARN.
  --account-lint  no account-identifying material (config pattern list) inside
                  any hashed byte range: frozen records, log lines, amendments,
                  verdicts, audit/correction records; identity fields are pseudonyms.
  --append-only   <LOG_DIR>/*.jsonl in the working tree must have their git-HEAD
                  content as a byte prefix (repository-level append-only
                  witness). SKIPs with a warning when git or HEAD history is
                  unavailable — the hash chain remains the primary, git-
                  independent witness.
  --claims        the epistemic-tag lint (claims-check.py) over the assumptions
                  register + every docs/**/*.md, fail-closed: a load-bearing
                  EXTRAPOLATION, an untagged/extrapolation-tagged premise line,
                  or an unregistered/unknown assumption citation blocks the push.
  --reuse         (reuse module) the ratification file (when present) pins the
                  current ruling bytes; every frozen record-2 reused_from block
                  re-verifies (producer integrity, chain, row hashes, RC checks);
                  every event:"reuse" log witness restates a frozen declaration's
                  verified row set.

Usable as a pre-push hook:
  ln -s .../registry-check.py .git/hooks/pre-push
"""

import argparse
import glob
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prereg_config as cfg
import prereg_core as core
import prereg_reuse as reuse


class Findings:
    def __init__(self):
        self.items = []

    def err(self, code, msg):
        self.items.append((code, msg))
        print("FAIL %s: %s" % (code, msg))

    def ok(self, msg):
        print("  ok %s" % msg)

    def warn(self, msg):
        print("WARN %s" % msg)


def check_chain(root, f):
    log_schema = None
    schema_path = os.path.join(root, cfg.SCHEMA_DIR, cfg.LOG_SCHEMA_FILE)
    if os.path.isfile(schema_path):
        with open(schema_path, "r", encoding="utf-8") as fh:
            log_schema = json.load(fh)
    logs = sorted(glob.glob(os.path.join(root, cfg.LOG_DIR, "*.jsonl")))
    if not logs:
        f.ok("chain: no logs present")
    for path in logs:
        rel = os.path.relpath(path, root)
        try:
            records, _ = core.read_log(path)
        except core.PreregError as e:
            f.err(e.code, str(e))
            continue
        for rec in records:
            if log_schema is not None:
                errs = core.validate_schema(rec, log_schema)
                if errs:
                    f.err("ERR_SCHEMA", "%s seq %s: %s" % (rel, rec.get("seq"), "; ".join(errs[:5])))
            if rec.get("event") == "run":
                forbidden = core.find_forbidden_metric_keys(rec.get("metrics", {}))
                if forbidden:
                    f.err("ERR_DERIVED_STAT", "%s seq %s: %s" % (rel, rec.get("seq"), ", ".join(forbidden)))
        f.ok("chain: %s (%d records)" % (rel, len(records)))


def check_frozen_drift(root, f):
    index_path = os.path.join(root, cfg.FROZEN_INDEX)
    if not os.path.isfile(index_path):
        f.ok("frozen-drift: no frozen index yet")
        return
    with open(index_path, "r", encoding="utf-8") as fh:
        index = json.load(fh)
    for exp_id, want in sorted(index.items()):
        if exp_id.startswith("_"):
            f.ok("frozen-drift: %s (reserved metadata key, not an experiment)" % exp_id)
            continue
        rec_path = os.path.join(root, cfg.RECORDS_DIR, "%s.json" % exp_id)
        if not os.path.isfile(rec_path):
            f.err("ERR_FROZEN_DRIFT", "%s: indexed as frozen but %s/%s.json is missing"
                  % (exp_id, cfg.RECORDS_DIR, exp_id))
            continue
        with open(rec_path, "r", encoding="utf-8") as fh:
            record = json.load(fh)
        got = core.frozen_hash(record)
        if got != want:
            f.err("ERR_FROZEN_DRIFT", "%s: recomputed frozen hash %s != frozen index %s — "
                  "frozen bytes changed" % (exp_id, got, want))
        elif record.get("frozen_sha256") != want:
            f.err("ERR_FROZEN_DRIFT", "%s: in-record frozen_sha256 %r != frozen index %s"
                  % (exp_id, record.get("frozen_sha256"), want))
        elif record.get("status") not in cfg.FROZEN_STATUSES:
            f.err("ERR_FROZEN_DRIFT", "%s: indexed as frozen but status=%r" % (exp_id, record.get("status")))
        else:
            f.ok("frozen-drift: %s (%s)" % (exp_id, want[:8]))


def check_corpus_pins(root, f):
    """content-pin verification. For every frozen record whose
    pins.corpus_hashes._recipe is the CURRENT recipe string: recompute each
    non-placeholder digest and fail on mismatch. Records carrying an
    unknown/legacy recipe string are WARNED (unverifiable), not failed, so the
    lint stays usable as a pre-push hook during a migration."""
    index_path = os.path.join(root, cfg.FROZEN_INDEX)
    if not os.path.isfile(index_path):
        f.ok("corpus-pins: no frozen index yet")
        return
    with open(index_path, "r", encoding="utf-8") as fh:
        index = json.load(fh)
    for exp_id in sorted(index):
        if exp_id.startswith("_"):
            continue
        rec_path = os.path.join(root, cfg.RECORDS_DIR, "%s.json" % exp_id)
        if not os.path.isfile(rec_path):
            continue  # frozen-drift check owns the missing-record finding
        with open(rec_path, "r", encoding="utf-8") as fh:
            record = json.load(fh)
        pins = record.get("pins", {}).get("corpus_hashes", {})
        recipe = pins.get("_recipe")
        if recipe != core.CORPUS_RECIPE:
            f.warn("corpus-pins: %s carries an unknown/legacy _recipe string — digests "
                   "unverifiable" % exp_id)
            continue
        for name, want in sorted(pins.items()):
            if name == "_recipe":
                continue
            if isinstance(want, str) and want.startswith(core.PINNED_AT_INPUTS_PREFIX):
                f.warn("corpus-pins: %s/%s is a PINNED-AT-INPUTS placeholder (amendment required "
                       "before any final-phase run)" % (exp_id, name))
                continue
            try:
                got = core.corpus_hash(root, name)
            except core.PreregError as e:
                f.err(e.code, "%s/%s: %s" % (exp_id, name, str(e).split(": ", 1)[1]))
                continue
            if got != want:
                f.err("ERR_CORPUS_PIN", "%s/%s: recomputed %s != pinned %s — corpus bytes "
                      "or pin drifted" % (exp_id, name, got, want))
            else:
                f.ok("corpus-pins: %s/%s (%s)" % (exp_id, name, want[:8]))


def _lint_json_file(path, root, f, hashed_subset=None):
    rel = os.path.relpath(path, root)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            obj = json.load(fh)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        f.err("ERR_IO", "%s: unparseable (%s)" % (rel, e))
        return
    try:
        core.check_identity_fields(obj)
        scan = obj
        if hashed_subset:
            scan = {k: v for k, v in obj.items() if k not in hashed_subset}
        core.require_no_account_strings(core.canonical_bytes(scan), rel)
        f.ok("account-lint: %s" % rel)
    except core.PreregError as e:
        f.err(e.code, str(e))


def check_account_lint(root, f):
    groups = [
        (os.path.join(root, cfg.RECORDS_DIR, "*.json"), ("status", "frozen_sha256")),
        (os.path.join(root, cfg.VERDICTS_DIR, "*.json"), None),
        (os.path.join(root, cfg.AMENDMENTS_DIR, "*", "*.json"), None),
        (os.path.join(root, cfg.AUDITS_DIR, "*", "*.json"), None),
        (os.path.join(root, cfg.CORRECTIONS_DIR, "*", "*.json"), None),
    ]
    any_found = False
    for pattern, hashed_subset in groups:
        for path in sorted(glob.glob(pattern)):
            any_found = True
            _lint_json_file(path, root, f, hashed_subset)
    for path in sorted(glob.glob(os.path.join(root, cfg.LOG_DIR, "*.jsonl"))):
        any_found = True
        rel = os.path.relpath(path, root)
        with open(path, "rb") as fh:
            data = fh.read()
        try:
            core.require_no_account_strings(data, rel)
            for line in data.splitlines():
                if line.strip():
                    core.check_identity_fields(json.loads(line.decode("utf-8")))
            f.ok("account-lint: %s" % rel)
        except core.PreregError as e:
            f.err(e.code, str(e))
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            f.err("ERR_IO", "%s: unparseable (%s)" % (rel, e))
    if not any_found:
        f.ok("account-lint: nothing to scan yet")


def check_append_only(root, f):
    try:
        subprocess.run(["git", "-C", root, "rev-parse", "HEAD"],
                       check=True, capture_output=True)
    except (subprocess.CalledProcessError, FileNotFoundError):
        f.warn("append-only: git/HEAD unavailable — SKIPPED (hash chain remains the primary witness)")
        return
    for path in sorted(glob.glob(os.path.join(root, cfg.LOG_DIR, "*.jsonl"))):
        rel = os.path.relpath(path, root)
        p = subprocess.run(["git", "-C", root, "show", "HEAD:%s" % rel], capture_output=True)
        if p.returncode != 0:
            f.ok("append-only: %s (new file, not in HEAD)" % rel)
            continue
        with open(path, "rb") as fh:
            now = fh.read()
        if not now.startswith(p.stdout):
            f.err("ERR_APPEND_ONLY", "%s: HEAD content is not a byte-prefix of the working copy — "
                  "log was edited, not appended" % rel)
        else:
            f.ok("append-only: %s (+%d bytes)" % (rel, len(now) - len(p.stdout)))


def check_claims(root, f):
    """claims-check over the register + docs. Runs the standalone lint as a
    subprocess so its CLI surface stays the single implementation; findings are
    replayed with their own ERR_CLAIM_* codes. Fail-closed: any nonzero exit is
    a violation."""
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "claims-check.py")
    docs = sorted(glob.glob(os.path.join(root, cfg.DOCS_GLOB), recursive=True))
    p = subprocess.run([sys.executable, script, "--root", root] + docs,
                       capture_output=True, text=True)
    if p.returncode == 0:
        f.ok("claims: register + %d doc(s) pass claims-check" % len(docs))
        return
    failures = [l for l in (p.stdout + p.stderr).splitlines() if l.startswith("FAIL ")]
    for line in failures:
        code, _, msg = line[len("FAIL "):].partition(": ")
        f.err(code or "ERR_CLAIM_CHECK", msg)
    if not failures:
        f.err("ERR_CLAIM_CHECK", "claims-check exited %d without named findings: %s"
              % (p.returncode, (p.stderr or p.stdout).strip()[:400]))


def check_reuse(root, f):
    """(reuse module) re-verify the ratification file, every frozen record-2
    reused_from block, and every event:"reuse" log witness."""
    rat_path = os.path.join(root, cfg.REUSE_RATIFICATION_FILE)
    if os.path.isfile(rat_path):
        ok, detail = reuse.reuse_ratified(root)
        if ok:
            f.ok("reuse: ratification valid (%s)" % detail)
        else:
            f.err("ERR_REUSE_UNRATIFIED", "ratification file present but invalid: %s" % detail)
    else:
        f.ok("reuse: no ratification file (consumption paths stay fail-closed)")

    index_path = os.path.join(root, cfg.FROZEN_INDEX)
    index = {}
    if os.path.isfile(index_path):
        with open(index_path, "r", encoding="utf-8") as fh:
            index = json.load(fh)
    frozen_blocks = {}  # (producer, producer_sha) -> [(consumer_record, block)]
    for exp_id in sorted(index):
        if exp_id.startswith("_"):
            continue
        rec_path = os.path.join(root, cfg.RECORDS_DIR, "%s.json" % exp_id)
        if not os.path.isfile(rec_path):
            continue  # frozen-drift check owns that finding
        with open(rec_path, "r", encoding="utf-8") as fh:
            record = json.load(fh)
        blocks = record.get("reused_from") or []
        if not blocks:
            continue
        try:
            reuse.check_record_reuse(record, root, mode="recheck")
            f.ok("reuse: %s (%d reused_from block(s) re-verify)" % (exp_id, len(blocks)))
        except core.PreregError as e:
            f.err(e.code, "%s: %s" % (exp_id, str(e).split(": ", 1)[1]))
        for b in blocks:
            frozen_blocks.setdefault(
                (b.get("producer"), b.get("producer_frozen_sha256")), []).append((record, b))

    for path in sorted(glob.glob(os.path.join(root, cfg.LOG_DIR, "*.jsonl"))):
        rel = os.path.relpath(path, root)
        exp_id = os.path.splitext(os.path.basename(path))[0]
        try:
            records, _ = core.read_log(path)
        except core.PreregError:
            continue  # chain check owns that finding
        for rec in records:
            if rec.get("event") != "reuse":
                continue
            wr = rec.get("reuse") or {}
            key = (wr.get("producer"), wr.get("producer_frozen_sha256"))
            candidates = [(r, b) for r, b in frozen_blocks.get(key, []) if r.get("id") == exp_id]
            if not candidates:
                f.err("ERR_REUSE_UNDECLARED",
                      "%s seq %s: reuse witness for producer %r has no frozen reused_from "
                      "declaration in %s/%s.json"
                      % (rel, rec.get("seq"), wr.get("producer"), cfg.RECORDS_DIR, exp_id))
                continue
            record, block = candidates[0]
            try:
                rows, _seqs = reuse.verify_reuse_block(root, record, block, mode="recheck")
                verified = {r_["seq"]: core.sha256_hex(raw) for r_, raw in rows}
                if dict(zip(wr.get("seqs", []), wr.get("row_hashes", []))) != verified:
                    f.err("ERR_REUSE_ROWS",
                          "%s seq %s: reuse witness rows do not re-derive from producer %s's "
                          "current chain" % (rel, rec.get("seq"), wr.get("producer")))
                else:
                    f.ok("reuse: %s seq %s witness re-derives (%d rows)"
                         % (rel, rec.get("seq"), len(verified)))
            except core.PreregError as e:
                f.err(e.code, "%s seq %s: %s" % (rel, rec.get("seq"), str(e).split(": ", 1)[1]))


def _default_root():
    return os.getcwd()


def main():
    ap = argparse.ArgumentParser(description="Verify registry + append-only log integrity (fail-closed).")
    ap.add_argument("--root", default=None)
    ap.add_argument("--chain", action="store_true")
    ap.add_argument("--frozen-drift", action="store_true")
    ap.add_argument("--corpus-pins", action="store_true")
    ap.add_argument("--account-lint", action="store_true")
    ap.add_argument("--append-only", action="store_true")
    ap.add_argument("--claims", action="store_true")
    ap.add_argument("--reuse", action="store_true")
    # pre-push hooks pass "<remote> <url>" positionals; accept and ignore them.
    ap.add_argument("hook_args", nargs="*", help=argparse.SUPPRESS)
    args = ap.parse_args()

    root = args.root or _default_root()
    run_all = not (args.chain or args.frozen_drift or args.corpus_pins
                   or args.account_lint or args.append_only or args.claims
                   or args.reuse)

    f = Findings()
    if run_all or args.chain:
        check_chain(root, f)
    if run_all or args.frozen_drift:
        check_frozen_drift(root, f)
    if run_all or args.corpus_pins:
        check_corpus_pins(root, f)
    if run_all or args.account_lint:
        check_account_lint(root, f)
    if run_all or args.append_only:
        check_append_only(root, f)
    if run_all or args.claims:
        check_claims(root, f)
    if (run_all and cfg.REUSE_ENABLED) or args.reuse:
        check_reuse(root, f)

    if f.items:
        print("registry-check: %d violation(s)" % len(f.items))
        sys.exit(1)
    print("registry-check: PASS")


if __name__ == "__main__":
    main()
