#!/usr/bin/env python3
"""prereg-freeze — validate a DRAFT registry record and freeze it.

    python3 prereg-freeze.py --experiment <id> --agent-id coordinator-1
        [--root <project>] [--frozen-at 2026-01-01T00:00:00Z] [--dry-run]

Reads <RECORDS_DIR>/<id>.json (status DRAFT), runs every freeze-time check
below, then sets status=FROZEN, stamps frozen_at/frozen_by, computes
frozen_sha256 over the canonical-JSON bytes of the record with `status` and
`frozen_sha256` excluded, rewrites the record canonically, and appends
id -> frozen_sha256 to the frozen index. After freeze, any byte change to the
hashed portion is detectable drift (registry-check --frozen-drift).

Fail-closed refusals (all abort with exit 1 and a named code):
  ERR_SCHEMA               record does not validate against its record schema
  ERR_NOT_DRAFT            status is not DRAFT
  ERR_ALREADY_FROZEN       id already present in the frozen index
  ERR_ENDPOINTS            not exactly one role:"primary" endpoint (constraint 1)
  ERR_UNKNOWN_POINTER      a verdict-rule/endpoint metric pointer is not in the
                           analysis script's declared output_fields (constraint 2)
  ERR_RULES_NOT_EXHAUSTIVE last rule is not the INCONCLUSIVE catch-all (constraint 3)
  ERR_NULL_WITHOUT_SESOI   NULL rule present but primary endpoint has no
                           smallest_effect_of_interest (constraint 4)
  ERR_MISSING_METRIC_VECTOR  required-DV vector configured but missing (optional plugin)
  ERR_SEEDS                min-replicates rule configured but too few seeds (optional plugin)
  ERR_MISSING_KILL / ERR_MISSING_ENVELOPE  kill / envelope text blank
  ERR_UNPOWERED_GATE       a Wilson-bound gate undecidable at planned n (constraint 9)
  ERR_ACCOUNT_IN_RECORD    account-identifying material inside hashed bytes (constraint 10)
  ERR_MISSING_BASELINE     mandatory-baseline rule configured but baselines empty (optional)
  ERR_PIN_MISMATCH         pinned analysis script / plan doc / prereg doc / artifact sha
                           does not match the committed file bytes
  ERR_CORPUS_PIN           pins.corpus_hashes._recipe is not the current content-pin
                           recipe, or a non-placeholder corpus digest does not reproduce
  ERR_SIGNOFF              budget cap over the threshold without a maintainer signoff (optional)
  ERR_REUSE_COLLISION      a declared cell is already logged at identical/unproven-different
                           pins with no reused_from block or reuse_overrides entry (reuse module)
  ERR_REUSE_*              a reused_from block fails an RC-1..RC-8 check (reuse module)

PAUSE-and-reassess (optional, non-fatal): a record (or its pinned prereg doc)
that cites an assumption id whose current register entry is an OPEN
EXTRAPOLATION is NOT refused. The freeze proceeds and a non-fatal PAUSE flag is
emitted (a line appended to the pause-flags log plus a message on stdout),
carrying a "resolve the cited assumption first, or prioritise another
candidate" signal. The HARD block on unresolved extrapolations stays on the
CONCLUSION side (claims-check), never on running the experiment — the governing
principle is "stop false conclusions, not experiments".

External freeze-timestamping is a POST-step for the operator: this tool prints
a hash-only line you can publish to an external, append-only witness (a ticket,
a mailing list, a timestamping service) but never touches the network.
"""

import argparse
import datetime
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prereg_config as cfg
import prereg_core as core
import prereg_reuse as reuse

CATCH_ALL = {"verdict": "INCONCLUSIVE", "when": {"const": True}}


def load_assumption_register(root):
    """<ASSUMPTIONS_FILE> -> {id: current entry} (append-only, last-line-wins).
    Malformed lines are skipped here — claims-check owns register validity; this
    reader only needs tag/status resolution for the pause scan."""
    path = os.path.join(root, cfg.ASSUMPTIONS_FILE)
    register = {}
    if not os.path.isfile(path):
        return register
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(entry, dict) and isinstance(entry.get("id"), str):
                register[entry["id"]] = entry
    return register


def scan_open_extrapolations(record, root):
    """PAUSE-and-reassess scan: every assumption id cited anywhere in the
    record's canonical bytes or in its pinned prereg doc whose CURRENT register
    entry is an OPEN EXTRAPOLATION. Returns the sorted list of such ids.
    Non-fatal by design — guard conclusions, not experiments."""
    register = load_assumption_register(root)
    cited = set(cfg.ASSUMPTION_CITE_RE.findall(core.canonical_dumps(record)))
    prereg_path = os.path.join(root, record.get("prereg_doc", {}).get("path", ""))
    if os.path.isfile(prereg_path):
        try:
            with open(prereg_path, "r", encoding="utf-8") as f:
                cited |= set(cfg.ASSUMPTION_CITE_RE.findall(f.read()))
        except (OSError, UnicodeDecodeError):
            pass  # the pin check already guarantees the doc's bytes
    return sorted(a for a in cited
                  if register.get(a, {}).get("tag") == "EXTRAPOLATION"
                  and register.get(a, {}).get("status") == "open")


def fail(code, msg):
    print("%s: %s" % (code, msg), file=sys.stderr)
    sys.exit(1)


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def check_record(record, root):
    """All freeze-time lints. Raises core.PreregError on the first violation."""
    sv = record.get("schema_version")
    if sv not in cfg.SCHEMA_FILES:
        raise core.PreregError("ERR_SCHEMA", "schema_version %r is not one of %s"
                               % (sv, sorted(cfg.SCHEMA_FILES)))
    schema_path = os.path.join(root, cfg.SCHEMA_DIR, cfg.SCHEMA_FILES[sv])
    with open(schema_path, "r", encoding="utf-8") as f:
        schema = json.load(f)
    errs = core.validate_schema(record, schema)
    if errs:
        raise core.PreregError("ERR_SCHEMA", "; ".join(errs[:10]))

    if record["status"] != "DRAFT":
        raise core.PreregError("ERR_NOT_DRAFT", "status=%r; only DRAFT records can be frozen" % record["status"])

    # Constraint 1: exactly one primary endpoint.
    primaries = [e for e in record["endpoints"] if e["role"] == "primary"]
    if len(primaries) != 1:
        raise core.PreregError("ERR_ENDPOINTS", "found %d primary endpoints; exactly one required" % len(primaries))

    # Constraint 3: provably exhaustive rule list (ends in the catch-all).
    if record["verdict_rules"][-1] != CATCH_ALL:
        raise core.PreregError(
            "ERR_RULES_NOT_EXHAUSTIVE",
            'last verdict rule must be {"verdict":"INCONCLUSIVE","when":{"const":true}}',
        )

    # Constraint 2: every metric pointer resolves to a declared analysis-output field.
    declared = set(record["pins"]["analysis_script"]["output_fields"])
    pointers = []
    for rule in record["verdict_rules"]:
        pointers.extend(core.collect_metric_pointers(rule["when"]))
    for ep in record["endpoints"]:
        pointers.append(ep["metric"])
    unknown = sorted(set(p for p in pointers if p not in declared))
    if unknown:
        raise core.PreregError(
            "ERR_UNKNOWN_POINTER",
            "metric pointers not in pins.analysis_script.output_fields: %s" % ", ".join(unknown),
        )

    # Constraint 4: NULL requires an equivalence bound (SESOI) on the primary endpoint.
    if any(r["verdict"] == "NULL" for r in record["verdict_rules"]):
        if "smallest_effect_of_interest" not in primaries[0]:
            raise core.PreregError(
                "ERR_NULL_WITHOUT_SESOI",
                "NULL verdict declared but primary endpoint has no smallest_effect_of_interest",
            )

    # Constraint 5 (OPTIONAL plugin): required dependent-variable vector.
    if cfg.REQUIRED_DEPENDENT_VARS and record.get(cfg.REQUIRED_DV_FLAG):
        dv_names = {dv["name"] for dv in record["design"].get("dependent_vars", [])}
        missing = [v for v in cfg.REQUIRED_DEPENDENT_VARS if v not in dv_names]
        if missing:
            raise core.PreregError(
                "ERR_MISSING_METRIC_VECTOR",
                "%s set but dependent_vars missing required components: %s"
                % (cfg.REQUIRED_DV_FLAG, ", ".join(missing)),
            )

    # Constraint 6 (OPTIONAL plugin): minimum replicates when a trigger key is present.
    if cfg.REPLICATE_TRIGGER_KEY and cfg.REPLICATE_TRIGGER_KEY in record["design"].get("n_planned", {}):
        n_seeds = len(record["design"].get("seeds", []))
        if n_seeds < cfg.MIN_REPLICATES:
            raise core.PreregError("ERR_SEEDS", "%s present but only %d seeds registered (>=%d required)"
                                   % (cfg.REPLICATE_TRIGGER_KEY, n_seeds, cfg.MIN_REPLICATES))

    # Constraints 7/8: non-empty kill + envelope text.
    if not record["kill_criterion_verbatim"].strip():
        raise core.PreregError("ERR_MISSING_KILL", "kill_criterion_verbatim is blank")
    if not record["extrapolation_envelope_verbatim"].strip():
        raise core.PreregError("ERR_MISSING_ENVELOPE", "extrapolation_envelope_verbatim is blank")

    # Constraint 9: Wilson-bound gates must be powered at planned n.
    for ep in record["endpoints"]:
        if "wilson_gate" in ep:
            core.check_wilson_gate(ep["wilson_gate"], "endpoint %r" % ep["id"])

    # OPTIONAL: mandatory baselines declared.
    if cfg.REQUIRE_MANDATORY_BASELINES and not record["design"].get("arms_mandatory_baselines"):
        raise core.PreregError("ERR_MISSING_BASELINE", "arms_mandatory_baselines is empty")

    # OPTIONAL: budget-signoff interlock above the configured threshold.
    if cfg.BUDGET_SIGNOFF_THRESHOLD is not None:
        cap = record["budget"].get(cfg.BUDGET_CAP_FIELD, 0)
        if cap > cfg.BUDGET_SIGNOFF_THRESHOLD and cfg.BUDGET_SIGNOFF_FIELD not in record["budget"]:
            raise core.PreregError("ERR_SIGNOFF", "%s %s > %s requires budget.%s"
                                   % (cfg.BUDGET_CAP_FIELD, cap, cfg.BUDGET_SIGNOFF_THRESHOLD,
                                      cfg.BUDGET_SIGNOFF_FIELD))

    # Content pins: the record must carry the exact current recipe string, and
    # every non-placeholder digest must reproduce from <DATA_DIR>/<corpus>/ at
    # freeze time. PINNED-AT-INPUTS:* placeholders are exempt.
    corpus_pins = record["pins"]["corpus_hashes"]
    if corpus_pins.get("_recipe") != core.CORPUS_RECIPE:
        raise core.PreregError(
            "ERR_CORPUS_PIN",
            "pins.corpus_hashes._recipe is not the current content-pin recipe string "
            "(prereg_config.CORPUS_RECIPE) — unverifiable corpus pins cannot be frozen",
        )
    for name, want in sorted(corpus_pins.items()):
        if name == "_recipe":
            continue
        if isinstance(want, str) and want.startswith(core.PINNED_AT_INPUTS_PREFIX):
            continue
        if not isinstance(want, str) or not core.SHA256_RE.match(want):
            raise core.PreregError("ERR_CORPUS_PIN",
                                   "pins.corpus_hashes[%r] is neither a sha256 digest nor a "
                                   "PINNED-AT-INPUTS placeholder" % name)
        got = core.corpus_hash(root, name)
        if got != want:
            raise core.PreregError("ERR_CORPUS_PIN",
                                   "pins.corpus_hashes[%r]: recomputed %s != pinned %s "
                                   "(content-pin over %s/%s/)" % (name, got, want, cfg.DATA_DIR, name))

    # Pins: the pinned analysis script and referenced docs must match their shas NOW.
    for what, path, want in (
        ("pins.analysis_script", record["pins"]["analysis_script"]["path"], record["pins"]["analysis_script"]["sha256"]),
        ("analysis_plan_ref", record["analysis_plan_ref"]["path"], record["analysis_plan_ref"]["sha256"]),
        ("prereg_doc", record["prereg_doc"]["path"], record["prereg_doc"]["sha256"]),
    ):
        full = os.path.join(root, path)
        if not os.path.isfile(full):
            raise core.PreregError("ERR_PIN_MISMATCH", "%s: %s does not exist" % (what, path))
        got = file_sha256(full)
        if got != want:
            raise core.PreregError("ERR_PIN_MISMATCH", "%s: %s sha256 %s != pinned %s" % (what, path, got, want))

    # record/2: artifact_hashes values must be identity-proving pins or
    # PINNED-AT-INPUTS placeholders (the minimal validator cannot value-check an
    # open map, so it is done here).
    if sv == cfg.SV_RECORD_2:
        for name, val in sorted((record["pins"].get("artifact_hashes") or {}).items()):
            if isinstance(val, str) and val.startswith(core.PINNED_AT_INPUTS_PREFIX):
                continue
            if not core.is_real_pin(val):
                raise core.PreregError("ERR_PIN_MISMATCH",
                                       "pins.artifact_hashes[%r]=%r is neither an identity-proving "
                                       "digest nor a PINNED-AT-INPUTS placeholder" % (name, val))

    # OPTIONAL reuse module:
    #  (a) RC-1..RC-8 checks over every reused_from block, ratification-gated;
    #  (b) COLLISION REFUSAL: a declared cell the live inventory already holds
    #      at identical or unproven-different pins must be covered by a
    #      reused_from block or a reuse_overrides entry — else refuse the
    #      freeze. Provably-different pins do not collide.
    if cfg.REUSE_ENABLED:
        reuse.check_record_reuse(record, root, mode="freeze")
        collisions = reuse.reuse_collisions(record, root)
        if collisions:
            detail = "; ".join(
                "arm=%s rung=%s producers=%s (%s pins)" % (c["arm"], c["rung"],
                                                           ",".join(c["producers"]), c["identity"])
                for c in collisions[:8])
            hint = ("declare a %s reused_from block (RC-1..RC-8) or a reuse_overrides entry with a "
                    "reason" % cfg.SV_RECORD_2 if sv == cfg.SV_RECORD_2 else
                    "%s has no reuse surface — upgrade to %s and declare reused_from / "
                    "reuse_overrides, or change the pins so the cells are provably different"
                    % (cfg.SV_RECORD_1, cfg.SV_RECORD_2))
            raise core.PreregError("ERR_REUSE_COLLISION",
                                   "%d declared cell(s) already logged at identical/unproven-different pins "
                                   "without a frozen reuse decision: %s — %s" % (len(collisions), detail, hint))

    # Constraint 10: no account-identifying material inside hashed bytes, and
    # every identity field is a pseudonym. Scanned over exactly the byte range
    # frozen_sha256 will cover (record minus status/frozen_sha256).
    core.check_identity_fields(record)
    hashed = {k: v for k, v in record.items() if k not in ("status", "frozen_sha256")}
    core.require_no_account_strings(core.canonical_bytes(hashed), "frozen-record hashed bytes")


def _default_root():
    return os.getcwd()


def main():
    ap = argparse.ArgumentParser(description="Freeze a DRAFT pre-registration record (fail-closed).")
    ap.add_argument("--experiment", required=True, help="record id (<RECORDS_DIR>/<id>.json)")
    ap.add_argument("--agent-id", required=True, help="pseudonymous identity, e.g. coordinator-1")
    ap.add_argument("--root", default=None, help="project root (default: CWD)")
    ap.add_argument("--frozen-at", default=None, help="UTC timestamp override (byte-determinism/tests)")
    ap.add_argument("--dry-run", action="store_true", help="run every check, write nothing")
    args = ap.parse_args()

    root = args.root or _default_root()
    rec_path = os.path.join(root, cfg.RECORDS_DIR, "%s.json" % args.experiment)
    index_path = os.path.join(root, cfg.FROZEN_INDEX)

    try:
        core.require_pseudonym(args.agent_id, "--agent-id")
        with open(rec_path, "r", encoding="utf-8") as f:
            record = json.load(f)
        if record.get("id") != args.experiment:
            fail("ERR_SCHEMA", "record id %r != --experiment %r" % (record.get("id"), args.experiment))

        index = {}
        if os.path.isfile(index_path):
            with open(index_path, "r", encoding="utf-8") as f:
                index = json.load(f)
        if args.experiment in index:
            fail("ERR_ALREADY_FROZEN", "%s already in the frozen index — frozen records are immutable; "
                 "changes are amendments or a new experiment id" % args.experiment)

        # Stamp freeze fields BEFORE hashing (they are inside the hashed bytes).
        record["frozen_by"] = args.agent_id
        record["frozen_at"] = args.frozen_at or datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")

        check_record(record, root)

        # PAUSE-and-reassess: non-fatal by design — never blocks the freeze.
        pause_asm_ids = scan_open_extrapolations(record, root)

        record["status"] = "FROZEN"
        record["frozen_sha256"] = core.frozen_hash(record)

        if not args.dry_run:
            core.write_canonical_json(rec_path, record)
            index[args.experiment] = record["frozen_sha256"]
            core.write_canonical_json(index_path, index)
            if pause_asm_ids:
                pause_line = core.canonical_dumps({
                    "schema_version": cfg.SV_PAUSE,
                    "kind": "PAUSE-REASSESS",
                    "experiment": args.experiment,
                    "frozen_sha256": record["frozen_sha256"],
                    "assumption_ids": pause_asm_ids,
                    "reason": "freeze premise/motivation cites open EXTRAPOLATION register "
                              "entr%s; the experiment is NOT blocked (guard conclusions, "
                              "not experiments)" % ("y" if len(pause_asm_ids) == 1 else "ies"),
                    "signal": "backlog-reprioritise",
                    "options": ["resolve the cited assumption first (run its resolution_path, then re-tag)",
                                "prioritise another candidate"],
                    "emitted_by": args.agent_id,
                    "date": record["frozen_at"],
                    "tool": "prereg-freeze/1",
                }) + "\n"
                pause_path = os.path.join(root, cfg.PAUSE_FLAGS_FILE)
                os.makedirs(os.path.dirname(pause_path), exist_ok=True)
                with open(pause_path, "a", encoding="utf-8") as f:
                    f.write(pause_line)

        if pause_asm_ids:
            print("PAUSE (non-fatal): %s cites open EXTRAPOLATION(s) %s — backlog-reprioritisation "
                  "signal %s %s; resolve the premise first, or prioritise another candidate. "
                  "Conclusions stay hard-gated (claims-check)."
                  % (args.experiment, ", ".join(pause_asm_ids),
                     "recorded in" if not args.dry_run else "would be recorded in", cfg.PAUSE_FLAGS_FILE))

        print(json.dumps({
            "experiment": args.experiment,
            "status": "FROZEN" if not args.dry_run else "DRY-RUN-OK",
            "frozen_sha256": record["frozen_sha256"],
            "frozen_at": record["frozen_at"],
            "frozen_by": record["frozen_by"],
            "pause_flags": pause_asm_ids,
            "external_timestamp_post": "prereg freeze %s frozen_sha256=%s (publish this hash-only line to "
                                       "an external append-only witness)"
                                       % (args.experiment, record["frozen_sha256"]),
        }, indent=2, sort_keys=True))
    except core.PreregError as e:
        fail(e.code, str(e).split(": ", 1)[1])
    except FileNotFoundError as e:
        fail("ERR_IO", str(e))


if __name__ == "__main__":
    main()
