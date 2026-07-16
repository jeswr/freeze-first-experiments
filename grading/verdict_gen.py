#!/usr/bin/env python3
"""verdict_gen — the verdict as a pure function of (frozen record, chained log).

    python3 verdict_gen.py --experiment <id> --agent-id coordinator-1 \
        [--root <root>] [--computed-at 2026-07-12T18:00:00Z]

THE GRADER — and it never runs the experiment it grades. The verdict is a
deterministic function of frozen inputs, default-deny at every step:

  1. Load registry/experiments/<id>.json; recompute the frozen hash; require
     equality with registry/frozen-index.json (*_FROZEN_DRIFT — no verdict of
     any kind is producible from a drifted record).
  2. Amendment overlay: apply amendment records from registry/amendments/<id>/
     in seq order as an overlay on the frozen record BEFORE readout. kind
     "ops" / "pre-authorized-fallback" amendments may ONLY fill a
     PINNED-AT-INPUTS placeholder or add a new runtime pin under /pins/; a
     patch touching design scope (endpoints, thresholds, verdict_rules, kill /
     envelope text, the pinned analysis script) aborts with *_DESIGN_AMEND.
     kind "design" amendments are REFUSED once the design-freeze is signed off
     OR the log holds a phase:"final" run record (the only lawful path is a new
     experiment id that supersedes). An invalid amendment always aborts; it is
     never silently skipped. The frozen file is never mutated; the deterministic
     overlay result is logged as inputs.amended_record_sha256 so the amended
     record is independently re-derivable from (frozen record, amendment files).
  3. Select eligible run records from the chain-verified log: event=="run",
     phase=="final", exit=="ok", not superseded, prereg_hash == frozen_sha256,
     config.seed in design.seeds (when registered), config values within
     declared IV level sets. Exclusions are listed with the failed test named.
  4. Completeness gate: an empty eligible set => INCOMPLETE-DATA.
  5. Re-verify the PINNED analysis script by sha256 (*_FROZEN_DRIFT on mismatch)
     and run it as a subprocess with the eligible rows as JSONL on stdin; its
     stdout JSON is written to reports/auto/<id>/analysis-output.json. ALL
     derived statistics live there and nowhere else.
  5a. Rows-artifacts expansion: a ROW-HEAVY eligible record — one whose frozen
     analysis consumes bare per-item rows too large to carry inside the record
     line — declares its rows via EXACTLY ONE artifacts entry
     {path, sha256, role:"rows"}. Step 5 loads that file, re-verifies its
     sha256 against the chained log's pin (*_ROWS_DRIFT — fail closed), and
     places the EXPANDED ROWS on stdin IN PLACE OF the record line. Records
     without a role:"rows" entry keep the record-line behaviour byte-identically
     — the marked entry's presence is the sole discriminator (nothing is
     inferred from filenames or metrics). A rows artifact may back AT MOST ONE
     eligible run's expansion (*_ROWS_DUP); every expanded row must be a strict
     finite JSON object (*_ROWS_MALFORMED). PAIRED variant: a record marking
     BOTH role:"rows" AND role:"sidecar" declares the (rows + sidecar) input
     contract — step 5a verifies both pins fail-closed and feeds the RECORD
     LINE (a bare expansion would strand the sidecar); a sidecar marker without
     its rows partner refuses (*_SIDECAR_ORPHAN).
  6. Write the `unblind` log line (first time only) via the single write path.
  7. Evaluate the frozen verdict_rules top-down with the closed expression
     grammar. A missing/null metric pointer => INCOMPLETE-DATA (fail closed —
     an analysis bug cannot default to a verdict).
  8. A fired PASS is emitted as PASS-PENDING-AUDIT unless a CONFIRMED audit
     record by a NON-RUNNER identity exists under registry/audits/<id>/.
  9. Emit registry/verdicts/<id>.json (canonical JSON; identity/PII-linted).

The rendered markdown report is report_gen's job — not built here.
"""

import argparse
import datetime
import glob
import json
import math
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config
import grading_common as gc
import log_append

# Design scope — JSON-pointer prefixes an "ops" / "pre-authorized-fallback"
# amendment may NEVER touch (endpoints and verdict_rules carry the thresholds;
# design carries seeds and IV levels; the kill / scope-envelope text and the
# pinned analysis script are the frozen contract). Touching any of these is a
# design change and fails closed with *_DESIGN_AMEND.
DESIGN_SCOPE_PREFIXES = (
    "/endpoints",
    "/verdict_rules",
    "/design",
    "/kill_criterion_verbatim",
    "/scope_envelope_verbatim",
    "/pins/analysis_script",
    "/hypotheses",
    "/analysis_plan_ref",
    "/prereg_doc",
)

# Freeze bookkeeping — no amendment of ANY kind may touch these.
FREEZE_FIELD_PREFIXES = ("/status", "/frozen_sha256", "/frozen_at", "/frozen_by", "/id", "/schema_version")

# Rows-artifacts role markers.
ROWS_ROLE = "rows"
SIDECAR_ROLE = "sidecar"


def _p(root, parts):
    return os.path.join(root, *parts)


def _schema_path(name):
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), config.SCHEMA_DIR, name)


def _utc_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _touches(path, prefixes):
    return any(path == p or path.startswith(p + "/") for p in prefixes)


def fail(code, msg):
    print("%s: %s" % (code, msg), file=sys.stderr)
    sys.exit(1)


def freeze_signoff_covers(root, exp_id):
    """True iff the experiment's frozen record is covered by the design-freeze
    signoff file (registry/freeze-signoff.json)."""
    path = _p(root, config.FREEZE_SIGNOFF)
    if not os.path.isfile(path):
        return False
    with open(path, "r", encoding="utf-8") as f:
        signoff = json.load(f)
    return exp_id in signoff.get("frozen_records", {})


def load_amendments(root, exp_id):
    """Load, schema-validate, and identity/PII-lint the amendment files.

    Returns [(relpath, amendment)] sorted by seq. Any malformed record aborts
    (*_BAD_AMENDMENT) — an unreadable amendment is never skipped.
    """
    paths = sorted(glob.glob(_p(root, config.AMENDMENTS_DIR + (exp_id, "*.json"))))
    if not paths:
        return []
    with open(_schema_path(config.AMEND_SCHEMA), "r", encoding="utf-8") as f:
        schema = json.load(f)
    out, seen = [], set()
    for path in paths:
        rel = os.path.relpath(path, root)
        try:
            with open(path, "r", encoding="utf-8") as f:
                am = json.load(f)
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            raise gc.GradeError(gc.errc("BAD_AMENDMENT"), "%s: unparseable (%s)" % (rel, e))
        errs = gc.validate_schema(am, schema)
        if errs:
            raise gc.GradeError(gc.errc("BAD_AMENDMENT"), "%s: %s" % (rel, "; ".join(errs[:5])))
        if am["experiment"] != exp_id:
            raise gc.GradeError(gc.errc("BAD_AMENDMENT"),
                                "%s: experiment %r != %r" % (rel, am["experiment"], exp_id))
        prefix = os.path.basename(path).split("-", 1)[0]
        if not prefix.isdigit() or int(prefix) != am["seq"]:
            raise gc.GradeError(gc.errc("BAD_AMENDMENT"),
                                "%s: filename seq prefix does not match seq=%r (<seq>-<slug>.json)"
                                % (rel, am["seq"]))
        if am["seq"] in seen:
            raise gc.GradeError(gc.errc("BAD_AMENDMENT"), "%s: duplicate amendment seq %d" % (rel, am["seq"]))
        seen.add(am["seq"])
        gc.check_identity_fields(am)
        gc.require_no_account_strings(gc.canonical_bytes(am), rel)
        out.append((rel, am))
    out.sort(key=lambda t: t[1]["seq"])
    return out


def apply_amendment_overlay(root, exp_id, record, log_records):
    """Apply valid amendments in seq order as an overlay.

    Returns (effective_record, applied_seqs, effective_sha256-or-None). The
    frozen record file is never touched; the overlay is a pure function of
    (frozen record, amendment files) so effective_sha256 is re-derivable by any
    verifier. Fails closed on the first invalid amendment.
    """
    amendments = load_amendments(root, exp_id)
    if not amendments:
        return record, [], None

    signed = freeze_signoff_covers(root, exp_id)
    has_final = any(r.get("event") == "run" and r.get("phase") == "final" for r in log_records)
    effective = record
    applied = []
    for rel, am in amendments:
        for j, op in enumerate(am["patch"]):
            if _touches(op["path"], FREEZE_FIELD_PREFIXES):
                raise gc.GradeError(gc.errc("BAD_AMENDMENT"),
                                    "%s patch[%d]: freeze bookkeeping field %s may never be amended"
                                    % (rel, j, op["path"]))
        if am["kind"] == "design":
            # Design amendments die at first raw-data exposure (first
            # phase:"final" run record), and a freeze-signed record's design is
            # immutable outright. The only lawful path afterwards is a new
            # experiment id that supersedes, with a fresh freeze.
            if signed or has_final:
                raise gc.GradeError(
                    gc.errc("BAD_AMENDMENT"),
                    "%s: design amendment after the freeze cutoff (freeze-signed=%s, final-phase run "
                    "present=%s) — the frozen design is immutable; supersede with a new experiment id"
                    % (rel, signed, has_final))
        else:  # "ops" | "pre-authorized-fallback"
            if am["kind"] == "pre-authorized-fallback":
                ptr = am.get("pre_authorized_by")
                if not ptr:
                    raise gc.GradeError(gc.errc("BAD_AMENDMENT"),
                                        "%s: pre-authorized-fallback must name the frozen-record field "
                                        "that pre-authorized it (pre_authorized_by)" % rel)
                if gc.resolve_pointer(record, ptr) is gc._MISSING:
                    raise gc.GradeError(gc.errc("BAD_AMENDMENT"),
                                        "%s: pre_authorized_by pointer %r is not present in the frozen record"
                                        % (rel, ptr))
            for j, op in enumerate(am["patch"]):
                where = "%s patch[%d] (%s %s)" % (rel, j, op["op"], op["path"])
                if _touches(op["path"], DESIGN_SCOPE_PREFIXES):
                    raise gc.GradeError(
                        gc.errc("DESIGN_AMEND"),
                        "%s: ops-scope amendment touches design scope (endpoints / thresholds / "
                        "verdict_rules / kill text / pinned analysis) — refused; a design change "
                        "needs a new experiment id" % where)
                if not op["path"].startswith("/pins/"):
                    raise gc.GradeError(gc.errc("BAD_AMENDMENT"),
                                        "%s: an ops amendment may only fill a PINNED-AT-INPUTS placeholder "
                                        "or add a runtime pin under /pins/" % where)
                if op["op"] == "remove":
                    raise gc.GradeError(gc.errc("BAD_AMENDMENT"),
                                        "%s: ops amendments may not remove pins" % where)
                value = op.get("value")
                if not isinstance(value, str) or not config.PIN_VALUE_RE.match(value):
                    raise gc.GradeError(gc.errc("BAD_AMENDMENT"),
                                        "%s: pin value must be a bare 40- or 64-char lowercase hex digest, "
                                        "got %r" % (where, value))
                current = gc.resolve_pointer(effective, op["path"])
                if op["op"] == "replace":
                    if not (isinstance(current, str) and current.startswith(gc.PINNED_AT_INPUTS_PREFIX)):
                        raise gc.GradeError(gc.errc("BAD_AMENDMENT"),
                                            "%s: replace target is not a PINNED-AT-INPUTS placeholder "
                                            "(current=%r) — frozen pins are immutable" % (where, current))
                else:  # add
                    if current is not gc._MISSING:
                        raise gc.GradeError(gc.errc("BAD_AMENDMENT"),
                                            "%s: add target already exists — an existing pin cannot be "
                                            "overwritten" % where)
        effective = gc.json_patch_apply(effective, am["patch"])
        applied.append(am["seq"])

    # Post-overlay integrity: the effective record must still validate against
    # its own schema version and be identity/PII-clean — an overlay cannot
    # smuggle in what a freeze would have refused.
    sv = effective.get("schema_version")
    if sv not in config.REG_SCHEMA_FILES:
        raise gc.GradeError(gc.errc("BAD_AMENDMENT"),
                            "amended effective record schema_version %r is not one of %s"
                            % (sv, sorted(config.REG_SCHEMA_FILES)))
    with open(_schema_path(config.REG_SCHEMA_FILES[sv]), "r", encoding="utf-8") as f:
        reg_schema = json.load(f)
    errs = gc.validate_schema(effective, reg_schema)
    if errs:
        raise gc.GradeError(gc.errc("BAD_AMENDMENT"),
                            "amended effective record no longer validates against %s: %s"
                            % (sv, "; ".join(errs[:5])))
    gc.check_identity_fields(effective)
    hashed = {k: v for k, v in effective.items() if k not in ("status", "frozen_sha256")}
    gc.require_no_account_strings(gc.canonical_bytes(hashed), "amended effective record")
    return effective, applied, gc.frozen_hash(effective)


def select_eligible(records, frozen_sha, design):
    """Returns (eligible, excluded=[{seq, reason}])."""
    superseded = {r.get("target_seq") for r in records if r.get("event") == "supersede"}
    iv_levels = {iv["name"]: iv["levels"] for iv in design.get("independent_vars", [])}
    seeds = design.get("seeds", [])
    eligible, excluded = [], []

    def exclude(rec, reason):
        excluded.append({"seq": rec["seq"], "reason": reason})

    for rec in records:
        if rec.get("event") != "run":
            continue
        if rec.get("phase") != "final":
            exclude(rec, "phase!=final (%r)" % rec.get("phase"))
            continue
        if rec.get("exit") != "ok":
            exclude(rec, "exit!=ok (%r)" % rec.get("exit"))
            continue
        if rec["seq"] in superseded:
            exclude(rec, "superseded")
            continue
        if rec.get("prereg_hash") != frozen_sha:
            exclude(rec, "prereg_hash mismatch")
            continue
        cfg = rec.get("config", {})
        if seeds and "seed" in cfg and cfg["seed"] not in seeds:
            exclude(rec, "seed %r not registered" % cfg["seed"])
            continue
        bad_level = None
        for name, levels in iv_levels.items():
            if name in cfg and cfg[name] not in levels:
                bad_level = "config.%s=%r not in declared levels" % (name, cfg[name])
                break
        if bad_level:
            exclude(rec, bad_level)
            continue
        eligible.append(rec)
    return eligible, excluded


# ---------------------------------------------------------------- rows-artifacts
# Every check here fails closed with a named ERR_* code — an unreadable /
# ambiguous / drifted rows declaration can never silently degrade to the
# record-line stdin path (that silent degradation IS the defect this convention
# removes: a pinned row-consuming analysis would compute over n=0 and emit a
# spurious INSTRUMENT-INVALID).

def rows_artifact_entry(rec):
    """The record's single role:"rows" artifacts entry, or None (not row-heavy).

    More than one marked entry is unintelligible — which file carries THE
    per-item rows the frozen analysis is defined on? — and refuses rather than
    guessing or concatenating.
    """
    entries = [a for a in (rec.get("artifacts") or [])
               if isinstance(a, dict) and a.get("role") == ROWS_ROLE]
    if not entries:
        return None
    if len(entries) > 1:
        raise gc.GradeError(gc.errc("ROWS_AMBIGUOUS"),
                            "run record seq %s carries %d role:\"rows\" artifacts entries; the "
                            "convention admits exactly one per record" % (rec.get("seq"), len(entries)))
    return entries[0]


def sidecar_artifact_entry(rec):
    """The record's single role:"sidecar" artifacts entry, or None.

    Paired convention: an analysis whose frozen input contract is (per-item
    rows + run sidecar) TOGETHER marks BOTH on the same run record; step 5a then
    verifies both pins and feeds the RECORD LINE instead of expanding the rows
    (a bare expansion would strand the sidecar and the pinned analysis would
    reject raw rows). More than one marked entry refuses, exactly like the rows
    marker.
    """
    entries = [a for a in (rec.get("artifacts") or [])
               if isinstance(a, dict) and a.get("role") == SIDECAR_ROLE]
    if not entries:
        return None
    if len(entries) > 1:
        raise gc.GradeError(gc.errc("SIDECAR_AMBIGUOUS"),
                            "run record seq %s carries %d role:\"sidecar\" artifacts entries; the "
                            "paired convention admits exactly one per record"
                            % (rec.get("seq"), len(entries)))
    return entries[0]


def _refuse_nonstandard_constant(name):
    """json.loads parse_constant hook: NaN/Infinity/-Infinity are NOT JSON
    (RFC 8259 section 6) — Python's default acceptance is a liberal extension
    the pinned analyses must never receive (a NaN row silently poisons every
    aggregate it touches)."""
    raise ValueError("non-standard JSON constant %s" % name)


def _finite_float(s):
    """json.loads parse_float hook: a numeric literal that overflows to an
    infinity (e.g. 1e999) is non-finite by the back door — refuse it exactly
    like the spelled-out constants (fail closed)."""
    v = float(s)
    if not math.isfinite(v):
        raise ValueError("numeric literal %s is non-finite" % s)
    return v


def load_rows_payload(root, rec, entry):
    """Load + fail-closed-verify a row-heavy record's pinned rows JSONL.

    Returns (payload_bytes, n_rows): the file's exact bytes (newline-terminated)
    ready for the analysis stdin, and the parsed row count for the verdict
    object's disclosure. The sha256 is re-verified against the chained log's
    artifacts pin at THIS consumption time; every line must parse as a STRICT
    JSON OBJECT — RFC-8259 JSON only (NaN/Infinity/overflow literals refused via
    the two hooks) and a top-level object, never a scalar or array — so a
    truncated, corrupted, or nonstandard rows file can never feed a partial or
    poisoned row set to the analysis (*_ROWS_MALFORMED).
    """
    seq = rec.get("seq")
    path = os.path.join(root, entry["path"])
    if not os.path.isfile(path):
        raise gc.GradeError(gc.errc("ROWS_MISSING"),
                            "run record seq %s: pinned rows file %s does not exist" % (seq, entry["path"]))
    with open(path, "rb") as f:
        data = f.read()
    got = gc.sha256_hex(data)
    if got != entry["sha256"]:
        raise gc.GradeError(gc.errc("ROWS_DRIFT"),
                            "run record seq %s: rows file %s sha256 %s != pinned %s — no verdict is "
                            "producible from drifted rows" % (seq, entry["path"], got, entry["sha256"]))
    n_rows = 0
    for i, line in enumerate(data.split(b"\n")):
        if not line.strip():
            continue
        try:
            # json.JSONDecodeError is a ValueError subclass, so the two
            # strictness hooks' refusals land in the same fail-closed branch.
            row = json.loads(line.decode("utf-8"),
                             parse_constant=_refuse_nonstandard_constant,
                             parse_float=_finite_float)
        except (ValueError, UnicodeDecodeError) as e:
            raise gc.GradeError(gc.errc("ROWS_MALFORMED"),
                                "run record seq %s: rows file %s line %d is not strict JSON (%s)"
                                % (seq, entry["path"], i, e))
        if not isinstance(row, dict):
            raise gc.GradeError(gc.errc("ROWS_MALFORMED"),
                                "run record seq %s: rows file %s line %d is a top-level %s, not the "
                                "JSON OBJECT the row contract requires"
                                % (seq, entry["path"], i, type(row).__name__))
        n_rows += 1
    if n_rows == 0:
        raise gc.GradeError(gc.errc("ROWS_MISSING"),
                            "run record seq %s: rows file %s contains no rows" % (seq, entry["path"]))
    if not data.endswith(b"\n"):
        data += b"\n"
    return data, n_rows


def verify_sidecar_pin(root, rec, entry):
    """Fail-closed verification of a paired record's pinned sidecar JSON.

    Same at-consumption discipline as load_rows_payload: existence
    (*_SIDECAR_MISSING), sha256 against the chained log's pin (*_SIDECAR_DRIFT),
    and a strict RFC-8259 parse to a top-level JSON OBJECT via the same two
    non-finite-refusing hooks (*_SIDECAR_MALFORMED). The pinned analysis
    re-verifies the same sha before reading a byte — two independent
    enforcements of one pin.
    """
    seq = rec.get("seq")
    path = os.path.join(root, entry["path"])
    if not os.path.isfile(path):
        raise gc.GradeError(gc.errc("SIDECAR_MISSING"),
                            "run record seq %s: pinned sidecar file %s does not exist"
                            % (seq, entry["path"]))
    with open(path, "rb") as f:
        data = f.read()
    got = gc.sha256_hex(data)
    if got != entry["sha256"]:
        raise gc.GradeError(gc.errc("SIDECAR_DRIFT"),
                            "run record seq %s: sidecar file %s sha256 %s != pinned %s — no verdict "
                            "is producible from a drifted sidecar" % (seq, entry["path"], got, entry["sha256"]))
    try:
        side = json.loads(data.decode("utf-8"),
                          parse_constant=_refuse_nonstandard_constant,
                          parse_float=_finite_float)
    except (ValueError, UnicodeDecodeError) as e:
        raise gc.GradeError(gc.errc("SIDECAR_MALFORMED"),
                            "run record seq %s: sidecar file %s is not strict JSON (%s)"
                            % (seq, entry["path"], e))
    if not isinstance(side, dict):
        raise gc.GradeError(gc.errc("SIDECAR_MALFORMED"),
                            "run record seq %s: sidecar file %s is a top-level %s, not the JSON "
                            "OBJECT the sidecar contract requires"
                            % (seq, entry["path"], type(side).__name__))


def confirmed_audit(root, exp_id, runner_ids):
    """Return the path of a CONFIRMED audit by a non-runner identity, or None."""
    for path in sorted(glob.glob(_p(root, config.AUDITS_DIR + (exp_id, "*.json")))):
        with open(path, "r", encoding="utf-8") as f:
            audit = json.load(f)
        if audit.get("outcome") != "CONFIRMED":
            continue
        auditor = audit.get("auditor")
        if auditor in runner_ids:
            raise gc.GradeError(gc.errc("SELF_AUDIT"),
                                "%s: auditor %r also appears as a runner in the eligible log" % (path, auditor))
        return os.path.relpath(path, root)
    return None


def _analysis_command(script_path):
    cmd = [sys.executable, script_path]
    if config.NICE_ANALYSIS and os.name == "posix" and shutil.which(config.NICE_ARGS[0]):
        cmd = list(config.NICE_ARGS) + cmd
    return cmd


def main():
    ap = argparse.ArgumentParser(description="Compute an experiment verdict purely from frozen record + log.")
    ap.add_argument("--experiment", required=True)
    ap.add_argument("--agent-id", required=True, help="pseudonym stamped on the unblind log line")
    ap.add_argument("--root", default=None)
    ap.add_argument("--computed-at", default=None, help="UTC timestamp override (byte-determinism/tests)")
    args = ap.parse_args()

    root = args.root or os.getcwd()
    exp_id = args.experiment
    try:
        run(root, exp_id, args.agent_id, args.computed_at)
    except gc.GradeError as e:
        fail(e.code, str(e).split(": ", 1)[1])
    except FileNotFoundError as e:
        fail(gc.errc("IO"), str(e))


def run(root, exp_id, agent_id, computed_at):
    gc.require_pseudonym(agent_id, "--agent-id")

    # Step 1 — frozen record integrity.
    rec_path = _p(root, config.EXPERIMENTS_DIR + ("%s.json" % exp_id,))
    index_path = _p(root, config.FROZEN_INDEX)
    with open(rec_path, "r", encoding="utf-8") as f:
        record = json.load(f)
    with open(index_path, "r", encoding="utf-8") as f:
        index = json.load(f)
    if exp_id not in index:
        raise gc.GradeError(gc.errc("NOT_FROZEN"), "%s absent from the frozen index" % exp_id)
    frozen_sha = index[exp_id]
    if gc.frozen_hash(record) != frozen_sha or record.get("frozen_sha256") != frozen_sha:
        raise gc.GradeError(gc.errc("FROZEN_DRIFT"),
                            "%s: frozen record bytes drifted from the frozen index — no verdict is producible"
                            % exp_id)

    # Step 2 — amendment overlay (fail closed, never silently skipped). The
    # chain-verified log is read first: it is the freeze-cutoff witness. The
    # overlay never touches the frozen file; `record` stays the frozen anchor
    # (prereg_hash eligibility is checked against frozen_sha), `effective` is
    # what readout runs against.
    log_path = _p(root, config.RESULTS_LOG_DIR + ("%s.jsonl" % exp_id,))
    records, raw_lines = gc.read_log(log_path)
    effective, amendments_applied, amended_sha = apply_amendment_overlay(root, exp_id, record, records)

    # Step 3 — eligibility.
    eligible, excluded = select_eligible(records, frozen_sha, effective["design"])
    tail_sha = gc.log_tail_sha256(raw_lines)
    runner_ids = {r["runner"] for r in eligible}

    verdict = None
    fired_index = None
    fired_rule = None
    analysis = None
    analysis_output_sha = None
    # Ops amendments cannot touch /pins/analysis_script, so this pin is
    # byte-identical between `record` and `effective`.
    script_sha = effective["pins"]["analysis_script"]["sha256"]
    endpoint_results = []
    rows_expanded = []
    paired_verified = []

    if not eligible:
        # Step 4 — completeness gate.
        verdict = "INCOMPLETE-DATA"
    else:
        # Step 5 — pinned analysis script over eligible records only.
        script_path = os.path.join(root, effective["pins"]["analysis_script"]["path"])
        got = gc.file_sha256(script_path)
        if got != script_sha:
            raise gc.GradeError(gc.errc("FROZEN_DRIFT"),
                                "pinned analysis script %s sha256 %s != frozen pin %s"
                                % (effective["pins"]["analysis_script"]["path"], got, script_sha))
        # Step 5a — assemble stdin in eligible-log order. A row-heavy record
        # (exactly one role:"rows" entry) contributes its sha-re-verified
        # per-item rows IN PLACE OF its record line; a paired record (rows +
        # sidecar) contributes its record line after both pins verify; every
        # other record contributes its canonical record line byte-identically.
        #
        # DUP GUARD: a rows artifact may back AT MOST ONE eligible run's
        # expansion. Two ELIGIBLE marked records referencing the same rows file
        # — same pinned sha256 (content identity) or same path — would place the
        # SAME rows on stdin twice: inflated n / precision that could FORCE a
        # verdict while every sha check verifies. Fail closed. Only ELIGIBLE
        # marked records count (a superseded/excluded duplicate is lawful).
        marked = [(r, rows_artifact_entry(r), sidecar_artifact_entry(r)) for r in eligible]
        seen_rows = {}
        for r, entry, _side in marked:
            if entry is None:
                continue
            for dim in ("sha256", "path"):
                key = (dim, entry[dim])
                if key in seen_rows:
                    raise gc.GradeError(
                        gc.errc("ROWS_DUP"),
                        "run records seq %s and seq %s both declare the same rows artifact "
                        "(%s %s) for expansion — a rows artifact may back at most one eligible "
                        "run's expansion; duplicated rows would inflate n and could force a "
                        "verdict" % (seen_rows[key], r.get("seq"), dim, entry[dim]))
                seen_rows[key] = r.get("seq")
        payload = []
        for r, entry, side_entry in marked:
            if entry is None and side_entry is None:
                payload.append((gc.canonical_dumps(r) + "\n").encode("utf-8"))
            elif entry is not None and side_entry is not None:
                _rows_bytes, n_rows = load_rows_payload(root, r, entry)
                verify_sidecar_pin(root, r, side_entry)
                payload.append((gc.canonical_dumps(r) + "\n").encode("utf-8"))
                paired_verified.append({
                    "seq": r["seq"],
                    "rows": {"path": entry["path"], "sha256": entry["sha256"], "rows": n_rows},
                    "sidecar": {"path": side_entry["path"], "sha256": side_entry["sha256"]}})
            elif entry is not None:
                rows_bytes, n_rows = load_rows_payload(root, r, entry)
                payload.append(rows_bytes)
                rows_expanded.append({"seq": r["seq"], "path": entry["path"],
                                      "sha256": entry["sha256"], "rows": n_rows})
            else:
                raise gc.GradeError(
                    gc.errc("SIDECAR_ORPHAN"),
                    "run record seq %s carries a role:\"sidecar\" artifacts entry without its "
                    "role:\"rows\" partner — the paired convention requires both; refusing rather "
                    "than guessing which stdin shape the frozen analysis expects" % r.get("seq"))
        stdin_payload = b"".join(payload)
        proc = subprocess.run(
            _analysis_command(script_path),
            input=stdin_payload, capture_output=True, cwd=root,
        )
        if proc.returncode != 0:
            raise gc.GradeError(gc.errc("ANALYSIS"),
                                "pinned analysis script exited %d: %s"
                                % (proc.returncode, proc.stderr.decode("utf-8", "replace")[-2000:]))
        try:
            analysis = json.loads(proc.stdout.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            raise gc.GradeError(gc.errc("ANALYSIS"), "analysis output is not JSON: %s" % e)
        out_dir = _p(root, config.REPORTS_AUTO_DIR + (exp_id,))
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, "analysis-output.json")
        gc.write_canonical_json(out_path, analysis)
        analysis_output_sha = gc.file_sha256(out_path)

        # Step 6 — unblind line, first time only, via the single write path.
        if not any(r.get("event") == "unblind" for r in records):
            log_append.append_record(root, exp_id, agent_id,
                                     {"event": "unblind", "prereg_hash": frozen_sha})
            records, raw_lines = gc.read_log(log_path)
            tail_sha = gc.log_tail_sha256(raw_lines)

        for ep in effective["endpoints"]:
            v = gc.resolve_pointer(analysis, ep["metric"])
            endpoint_results.append({
                "id": ep["id"], "role": ep["role"], "metric": ep["metric"],
                "value": None if v is gc._MISSING else v,
            })

        # Step 7 — frozen verdict rules, first match wins; fail closed on gaps.
        try:
            for i, rule in enumerate(effective["verdict_rules"]):
                if gc.eval_expr(rule["when"], analysis):
                    verdict = rule["verdict"]
                    fired_index = i
                    fired_rule = rule["when"]
                    break
        except gc.MissingMetric as e:
            verdict = "INCOMPLETE-DATA"
            fired_rule = {"missing_metric": e.pointer}
        if verdict is None:
            # no rule fired (a well-formed record should carry a catch-all);
            # fail closed rather than default to a substantive verdict.
            verdict = "INCOMPLETE-DATA"

    # Step 8 — audit gate on PASS.
    audit_state = {"state": "N/A", "path": None}
    if verdict == "PASS":
        audit_path = confirmed_audit(root, exp_id, runner_ids)
        if audit_path is None:
            verdict = "PASS-PENDING-AUDIT"
            audit_state = {"state": "PENDING", "path": None}
        else:
            audit_state = {"state": "CONFIRMED", "path": audit_path}

    verdict_obj = {
        "schema_version": "grade-verdict/1",
        "experiment": exp_id,
        "hypotheses": effective["hypotheses"],
        "verdict": verdict,
        "fired_rule_index": fired_index,
        "fired_rule": fired_rule,
        "computed_at": computed_at or _utc_now(),
        "inputs": {
            "frozen_sha256": frozen_sha,
            "amendments_applied": amendments_applied,
            "amended_record_sha256": amended_sha,
            "log_tail_sha256": tail_sha,
            "eligible_runs": len(eligible),
            "excluded_runs": excluded,
            "analysis_output_sha256": analysis_output_sha,
            "analysis_script_sha256": script_sha,
        },
        "endpoint_results": endpoint_results,
        "kill_criterion_verbatim": effective["kill_criterion_verbatim"],
        "scope_envelope_verbatim": effective["scope_envelope_verbatim"],
        "audit": audit_state,
    }
    if rows_expanded:
        # Transparency: which eligible records' rows-artifacts were expanded
        # onto the analysis stdin, with re-verified pins and parsed row counts.
        # Added only when the row-heavy path was taken.
        verdict_obj["inputs"]["rows_expanded"] = rows_expanded
    if paired_verified:
        # Transparency: which eligible records' rows+sidecar artifact PAIRS were
        # verified at consumption time (the record line fed the analysis, which
        # re-verified the same pins). Added only when the paired path was taken.
        verdict_obj["inputs"]["paired_artifacts_verified"] = paired_verified

    # The identity / PII lints apply to verdict objects too (audits re-hash them).
    gc.check_identity_fields(verdict_obj)
    gc.require_no_account_strings(gc.canonical_bytes(verdict_obj), "verdict object")

    verdict_dir = _p(root, config.VERDICTS_DIR)
    os.makedirs(verdict_dir, exist_ok=True)
    gc.write_canonical_json(os.path.join(verdict_dir, "%s.json" % exp_id), verdict_obj)
    print(json.dumps(verdict_obj, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
