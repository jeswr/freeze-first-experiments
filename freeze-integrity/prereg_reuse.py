"""prereg_reuse — OPTIONAL results-reuse ledger + binding pre-spend gate.

Anti-double-counting / anti-"p-hacking-by-reuse" tooling: it prevents silently
re-consuming or double-counting prior runs when a new pre-registration wants to
reuse another record's already-logged rows as a comparator or as prospective
data. Keyed on provable pin identity, with a fail-closed "indeterminate =
potential duplicate" rule.

This is the heaviest and most opinionated block in the kit; it is decoupled
from any specific identity-axis names via prereg_config (REUSE_MAP_AXES,
REUSE_SCALAR_AXES, REUSE_PRIMARY_MAP_AXIS, GRID_ARM_FACTOR, GRID_RUNG_FACTOR).
Disable it entirely with cfg.REUSE_ENABLED = False.

Reuse conditions RC-1..RC-8 (one implementation, four call sites — freeze,
append, verdict, audit — so the pre-spend answer and the freeze/verdict answer
cannot diverge):
  RC-1  the only lawful selection is cell-complete (all matching final rows),
        never row/seed-picked; a comparator pins the exact rows {seqs, hashes}.
  RC-2  exact pin identity on every shared identity-axis name.
  RC-3  the consumer DV must be a pure function of declared per-item fields.
  RC-4  consuming already-unblinded rows requires >=1 freshly-run arm.
  RC-5  a batch-effect gate (overlap re-run) or a bit-identical CPU recompute.
  RC-6  producer-link integrity (frozen, un-drifted, chain-verified).
  RC-7  a data-blind basis for comparator/config selection.
  RC-8  outcome-selected arms need pre-specified selection-adjusted inference.

RATIFICATION INTERLOCK: nothing reuse-PERMISSIVE operates until a maintainer
commits cfg.REUSE_RATIFICATION_FILE pinning the sha256 of the CURRENT ruling
text (editing the ruling voids the ratification). The reuse-RESTRICTIVE side
(collision refusal, the binding pre-spend gate) is live unconditionally.

Every check fails closed with a named ERR_REUSE_* / ERR_CLAIM-free code.
"""

import glob as _glob
import json
import os
import re

import prereg_config as cfg
from prereg_core import (
    PreregError, canonical_dumps, canonical_sha256, frozen_hash, is_real_pin,
    read_log, sha256_hex, _file_sha256, SHA256_RE,
)

# RC-1: the ONLY lawful selection rule — cell-complete, never row/seed-picked.
REUSE_SELECTION_RULE = "all-final-rows-matching-declared-cells"
# RC-7: the closed set of DATA-BLIND comparator-selection bases.
RC7_BASES = ("mandatory-baseline-law", "exhaustive-declared-family", "prior-frozen-rule")
REUSE_ROLES = ("prospective", "comparator")
RC5_KINDS = ("overlap-rerun", "deterministic-cpu-recompute")


# ---------------------------------------------------------------- ratification interlock

def reuse_ratified(root):
    """(ok, detail). True iff the ratification file exists, names a maintainer,
    and pins the sha256 of the CURRENT ruling doc bytes."""
    path = os.path.join(root, cfg.REUSE_RATIFICATION_FILE)
    if not os.path.isfile(path):
        return False, "%s does not exist — the reuse ruling is not ratified" % cfg.REUSE_RATIFICATION_FILE
    try:
        with open(path, "r", encoding="utf-8") as f:
            r = json.load(f)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        return False, "%s unparseable: %s" % (cfg.REUSE_RATIFICATION_FILE, e)
    if r.get("schema_version") != cfg.SV_REUSE_RATIFY:
        return False, "ratification schema_version %r != %s" % (r.get("schema_version"), cfg.SV_REUSE_RATIFY)
    if not (isinstance(r.get("by"), str) and cfg.MAINTAINER_RE.match(r["by"])):
        return False, "ratification 'by'=%r is not maintainer[-N]" % r.get("by")
    plan_path = os.path.join(root, r.get("plan_path", cfg.REUSE_PLAN_FILE))
    if not os.path.isfile(plan_path):
        return False, "ratified plan path %r missing" % r.get("plan_path")
    got = _file_sha256(plan_path)
    if got != r.get("plan_sha256"):
        return False, ("ratification pins plan sha %r but current %s bytes hash %s — the ruling "
                       "changed since ratification; re-ratify" % (r.get("plan_sha256"),
                                                                  r.get("plan_path", cfg.REUSE_PLAN_FILE), got))
    return True, "ratified by %s on %s" % (r["by"], r.get("date"))


def require_reuse_ratified(root, what):
    ok, detail = reuse_ratified(root)
    if not ok:
        raise PreregError("ERR_REUSE_UNRATIFIED",
                          "%s requires maintainer ratification of the reuse ruling: %s" % (what, detail))


# ---------------------------------------------------------------- artifact inventory (pure function of the logs)

def derive_artifact_rows(root, include_all=False):
    """The artifact inventory as a PURE FUNCTION of the results-log + verdicts
    dir — derived LIVE (never from the committed ledger file, so staleness
    cannot weaken a gate). One row per logged run row (final-phase unless
    include_all), carrying the identity axes RC-2 compares plus row_sha256 (the
    exact line bytes incl. newline — the RC-1 row-hash pin a consumer freezes).
    Chain integrity is enforced by read_log (fail closed)."""
    results_dir = os.path.join(root, cfg.LOG_DIR)
    verdicts_dir = os.path.join(root, cfg.VERDICTS_DIR)
    if not os.path.isdir(results_dir):
        return []  # nothing logged yet — an empty inventory, not an error
    verdicts = {
        os.path.splitext(os.path.basename(p))[0]
        for p in _glob.glob(os.path.join(verdicts_dir, "*.json"))
    }
    scalar_axes = list(cfg.REUSE_SCALAR_AXES)
    map_axes = list(cfg.REUSE_MAP_AXES)
    known_axes = set(scalar_axes) | set(map_axes)
    rows = []
    for path in sorted(_glob.glob(os.path.join(results_dir, "*.jsonl"))):
        exp = os.path.splitext(os.path.basename(path))[0]
        records, raw_lines = read_log(path)
        for rec, raw in zip(records, raw_lines):
            if rec.get("event") != "run" and not include_all:
                continue
            phase = rec.get("phase")
            if phase != "final" and not include_all:
                continue
            metrics = rec.get("metrics") or {}
            config = rec.get("config") or {}
            per_item = sorted(k for k, v in metrics.items() if isinstance(v, list))
            n_items = None
            for k in cfg.ROW_COUNT_FIELDS:
                if isinstance(metrics.get(k), list):
                    n_items = len(metrics[k])
                    break
            if n_items is None and per_item:
                n_items = len(metrics[per_item[0]])
            pins = rec.get("pins_observed") or {}
            axis_pins = {a: pins.get(a) for a in known_axes}
            axis_pins["other_pins"] = sorted(k for k in pins if k not in known_axes)
            rows.append({
                "schema_version": cfg.SV_ARTIFACT,
                "experiment": exp,
                "log_path": os.path.relpath(path, root),
                "seq": rec.get("seq"),
                "phase": phase,
                "event": rec.get("event"),
                "exit": rec.get("exit"),
                "config": config,
                "config_sha256": rec.get("config_sha256") or canonical_sha256(config),
                "impl_pins": {k: v for k, v in config.items()
                              if isinstance(k, str) and k.endswith("_sha256")},
                "seed": config.get("seed"),
                "n_items": n_items,
                "metrics_logged": sorted(metrics.keys()),
                "per_item_fields": per_item,
                "pins": axis_pins,
                "prereg_hash": rec.get("prereg_hash"),
                "row_sha256": sha256_hex(raw),
                "unblinded": exp in verdicts,
                "ts": rec.get("ts"),
            })
    rows.sort(key=lambda r: (r["experiment"], r["seq"] if r["seq"] is not None else -1))
    return rows


# ---------------------------------------------------------------- pin-identity classification

def _map_axis_state(rec_map, row_map):
    """State of ONE map-valued identity axis: identical / different /
    indeterminate. 'different' ONLY when both sides carry real (hash-proving)
    pins on shared names, none match, and the record side has NO placeholder
    that could later resolve to the row's identity. Anything unprovable is
    indeterminate (fail closed)."""
    rec_map = rec_map if isinstance(rec_map, dict) else {}
    row_map = row_map if isinstance(row_map, dict) else {}
    shared = [n for n in rec_map if n in row_map and not n.startswith("_")]
    rec_has_placeholder = any(
        not is_real_pin(v) for k, v in rec_map.items() if not k.startswith("_"))
    if not shared:
        return "indeterminate"
    any_match, any_real_mismatch = False, False
    for n in shared:
        a, b = rec_map[n], row_map[n]
        if is_real_pin(a) and is_real_pin(b):
            if a == b:
                any_match = True
            else:
                any_real_mismatch = True
    if any_real_mismatch:
        return "different" if not rec_has_placeholder else "indeterminate"
    if any_match:
        return "identical"
    return "indeterminate"


def pin_axis_compare(record_pins, row_pins):
    """Identity classification between a record's pins block and a logged row's
    observed pins, per configured axis. Returns {axis: state, ..., "overall": s}
    with each state in {identical, different, indeterminate}.

    overall = "different" iff ANY axis is provably different (a proven mismatch
    on one identity axis means a different experiment, not reuse); else
    "identical" iff EVERY map axis proves identity (a shared scalar axis alone
    proves nothing — e.g. an encoder every record pins); else "indeterminate"."""
    rec_pins = record_pins or {}
    r_pins = row_pins or {}
    out = {}
    map_states = {}
    for axis in cfg.REUSE_MAP_AXES:
        s = _map_axis_state(rec_pins.get(axis), r_pins.get(axis))
        map_states[axis] = s
        out[axis] = s
    for axis in cfg.REUSE_SCALAR_AXES:
        a, b = rec_pins.get(axis), r_pins.get(axis)
        if is_real_pin(a) and is_real_pin(b):
            out[axis] = "identical" if a == b else "different"
        else:
            out[axis] = "indeterminate"
    states = list(out.values())
    if "different" in states:
        out["overall"] = "different"
    elif map_states and all(s == "identical" for s in map_states.values()):
        out["overall"] = "identical"
    else:
        out["overall"] = "indeterminate"
    return out


# ---------------------------------------------------------------- grid / collision surface

def _cell_matches_config(cell, config):
    """A declared cell matches a row config iff EVERY key the cell names equals
    the config's value (the cell is a config selector; omitted keys are free)."""
    return all(config.get(k) == v for k, v in cell.items())


def record_grid_cells(record):
    """The record's declared (arm x rung) grid (freeze-collision surface)."""
    design = record.get("design") or {}
    ivs = {iv.get("name"): iv.get("levels", []) for iv in design.get("independent_vars", [])}
    arms = ivs.get(cfg.GRID_ARM_FACTOR, [])
    rungs = ivs.get(cfg.GRID_RUNG_FACTOR, design.get(cfg.GRID_SCALE_LEVELS_FIELD, [])) or [None]
    return [(a, r) for a in arms for r in rungs]


def _covered(arm, rung, cell_lists):
    for cells in cell_lists:
        for c in cells:
            if c.get(cfg.GRID_ARM_FACTOR) != arm:
                continue
            if cfg.GRID_RUNG_FACTOR not in c or c.get(cfg.GRID_RUNG_FACTOR) == rung:
                return True
    return False


def reuse_collisions(record, root):
    """Freeze-time COLLISION surface: every (arm, rung) cell of the record that
    the live inventory already holds at identical or unproven-different pins,
    and that is NOT covered by a reused_from block or a reuse_overrides entry.
    Cells whose pin identity is PROVABLY different are not collisions. A
    record's own log rows never collide with itself. Returns
    [{arm, rung, producers, identity}]."""
    rows = derive_artifact_rows(root)
    rec_id = record.get("id")
    rec_pins = record.get("pins") or {}
    declared = [b.get("cells", []) for b in record.get("reused_from", []) or []]
    overridden = [o.get("cells", []) for o in record.get("reuse_overrides", []) or []]
    af, rf = cfg.GRID_ARM_FACTOR, cfg.GRID_RUNG_FACTOR
    out = []
    for arm, rung in record_grid_cells(record):
        # a logged row with NO rung in its config matches ANY rung cell
        # (identity indeterminate on the rung axis — fail closed)
        hits = [r for r in rows
                if r["experiment"] != rec_id
                and (r.get("config") or {}).get(af) == arm
                and (rung is None or rf not in (r.get("config") or {})
                     or (r.get("config") or {}).get(rf) == rung)]
        if not hits:
            continue
        classes = {}
        for r in hits:
            cls = pin_axis_compare(rec_pins, r.get("pins"))["overall"]
            classes.setdefault(cls, set()).add(r["experiment"])
        colliding = sorted(classes.get("identical", set()) | classes.get("indeterminate", set()))
        if not colliding:
            continue
        if _covered(arm, rung, declared) or _covered(arm, rung, overridden):
            continue
        identity = "identical" if classes.get("identical") else "indeterminate"
        out.append({"arm": arm, "rung": rung, "producers": colliding, "identity": identity})
    return out


# ---------------------------------------------------------------- producer-link integrity (RC-6)

def _producer_integrity(root, block):
    """RC-6: producer is frozen, index sha equals the declared
    producer_frozen_sha256, the producer record's bytes have not drifted, and
    its chained log verifies. Returns (producer_record, log_records, raw_lines)."""
    producer = block.get("producer")
    where = "reused_from[producer=%s]" % producer
    index_path = os.path.join(root, cfg.FROZEN_INDEX)
    if not os.path.isfile(index_path):
        raise PreregError("ERR_REUSE_PRODUCER", "%s: no frozen-index" % where)
    with open(index_path, "r", encoding="utf-8") as f:
        index = json.load(f)
    if producer not in index:
        raise PreregError("ERR_REUSE_PRODUCER",
                          "%s: producer is not FROZEN — only frozen producers' logs are consumable" % where)
    if index[producer] != block.get("producer_frozen_sha256"):
        raise PreregError("ERR_REUSE_PRODUCER",
                          "%s: declared producer_frozen_sha256 %r != frozen-index %s"
                          % (where, block.get("producer_frozen_sha256"), index[producer]))
    prod_path = os.path.join(root, cfg.RECORDS_DIR, "%s.json" % producer)
    if not os.path.isfile(prod_path):
        raise PreregError("ERR_REUSE_PRODUCER", "%s: producer record file missing" % where)
    with open(prod_path, "r", encoding="utf-8") as f:
        prod = json.load(f)
    if frozen_hash(prod) != index[producer]:
        raise PreregError("ERR_REUSE_PRODUCER",
                          "%s: producer record bytes drifted from frozen-index" % where)
    expected_log = os.path.join(cfg.LOG_DIR, "%s.jsonl" % producer).replace(os.sep, "/")
    if block.get("producer_log_path") != expected_log:
        raise PreregError("ERR_REUSE_BLOCK",
                          "%s: producer_log_path %r != %s" % (where, block.get("producer_log_path"), expected_log))
    log_records, raw_lines = read_log(os.path.join(root, expected_log))  # ERR_CHAIN on tamper
    return prod, log_records, raw_lines


def _matching_final_rows(log_records, raw_lines, frozen_sha, cells):
    out = []
    for rec, raw in zip(log_records, raw_lines):
        if rec.get("event") != "run" or rec.get("phase") != "final" or rec.get("exit") != "ok":
            continue
        if rec.get("prereg_hash") != frozen_sha:
            continue
        cfg_row = rec.get("config") or {}
        if any(_cell_matches_config(c, cfg_row) for c in cells):
            out.append((rec, raw))
    return out


# ---------------------------------------------------------------- RC-2 pin identity

def _rc2_pin_identity(where, consumer_pins, producer_pins, at_freeze):
    """RC-2: exact-pin identity on every SHARED name across the configured
    identity axes. A real-vs-real mismatch is a hard refusal at any time (not
    reuse — a different experiment). A consumer-side placeholder on a shared
    name is tolerated at freeze (pre-declared inputs, completed by amendment)
    and REFUSED at consumption time (identity must be proven before rows flow).
    At consumption the check is AFFIRMATIVE on the primary map axis: at least
    one shared name there must prove identity real-vs-real."""
    c = consumer_pins or {}
    p = producer_pins or {}

    def check_map(axis, cmap, pmap):
        cmap = cmap if isinstance(cmap, dict) else {}
        pmap = pmap if isinstance(pmap, dict) else {}
        proven = 0
        for name in sorted(set(cmap) & set(pmap)):
            if name.startswith("_"):
                continue
            a, b = cmap[name], pmap[name]
            if is_real_pin(a) and is_real_pin(b):
                if a != b:
                    raise PreregError("ERR_REUSE_RC2",
                                      "%s: %s pin %r differs (consumer %s != producer %s) — not reuse; "
                                      "a fresh run or a different declared experiment is required"
                                      % (where, axis, name, a, b))
                proven += 1
            elif not at_freeze:
                raise PreregError("ERR_REUSE_RC2",
                                  "%s: %s pin %r is not identity-proving on both sides at consumption "
                                  "time (consumer %r / producer %r) — fill placeholders by amendment "
                                  "before the verdict" % (where, axis, name, a, b))
        return proven

    primary_proven = 0
    for axis in cfg.REUSE_MAP_AXES:
        n = check_map(axis, c.get(axis), p.get(axis))
        if axis == cfg.REUSE_PRIMARY_MAP_AXIS:
            primary_proven = n
    if (not at_freeze and cfg.REUSE_PRIMARY_MAP_AXIS in cfg.REUSE_MAP_AXES
            and primary_proven == 0):
        raise PreregError("ERR_REUSE_RC2",
                          "%s: no shared %s name proves identity real-vs-real at consumption time — "
                          "identity must be AFFIRMATIVELY established, not merely un-contradicted"
                          % (where, cfg.REUSE_PRIMARY_MAP_AXIS))
    for axis in cfg.REUSE_SCALAR_AXES:
        ce, pe = c.get(axis), p.get(axis)
        if ce is not None and pe is not None:
            if is_real_pin(ce) and is_real_pin(pe):
                if ce != pe:
                    raise PreregError("ERR_REUSE_RC2", "%s: %s differs" % (where, axis))
            elif not at_freeze:
                raise PreregError("ERR_REUSE_RC2", "%s: %s not identity-proving at consumption" % (where, axis))


def _stratum(cell):
    return "%s|%s" % (cell.get(cfg.GRID_ARM_FACTOR), cell.get(cfg.GRID_RUNG_FACTOR, "-"))


# ---------------------------------------------------------------- RC-5 batch-effect gate / CPU waiver

def _check_rc5(where, block, record, matched_rows, root, mode):
    """RC-5: the batch-effect gate must cover EACH material (arm x rung) stratum
    of the consumed cells for THIS producer, or carry an explicit
    representativeness justification per uncovered stratum, frozen in the
    record. The CPU waiver requires a committed recompute of the EXACT consumed
    outputs with matching content hashes."""
    rc5 = block.get("rc5")
    if not isinstance(rc5, dict):
        raise PreregError("ERR_REUSE_RC5", "%s: rc5 block missing (overlap-rerun or "
                                           "deterministic-cpu-recompute)" % where)
    kind = rc5.get("kind")
    if kind not in RC5_KINDS:
        raise PreregError("ERR_REUSE_RC5", "%s: rc5.kind %r not in %s" % (where, kind, RC5_KINDS))
    output_fields = set(((record.get("pins") or {}).get("analysis_script") or {}).get("output_fields", []))
    if kind == "overlap-rerun":
        cells = rc5.get("cells") or []
        if not cells:
            raise PreregError("ERR_REUSE_RC5", "%s: overlap-rerun declares no overlap cells" % where)
        n = rc5.get("n_items")
        if not isinstance(n, int) or n < 50:
            raise PreregError("ERR_REUSE_RC5", "%s: overlap n_items %r < 50" % (where, n))
        ptr = rc5.get("agreement_metric_pointer")
        if not (isinstance(ptr, str) and ptr.startswith("/")):
            raise PreregError("ERR_REUSE_RC5", "%s: agreement_metric_pointer %r is not a JSON pointer"
                              % (where, ptr))
        if ptr not in output_fields:
            raise PreregError("ERR_REUSE_RC5",
                              "%s: agreement_metric_pointer %s not in pins.analysis_script.output_fields"
                              % (where, ptr))
        if not isinstance(rc5.get("agreement_bound"), (int, float)) or isinstance(rc5.get("agreement_bound"), bool):
            raise PreregError("ERR_REUSE_RC5", "%s: agreement_bound must be a number" % where)
        # a miss must be able to fire INSTRUMENT-INVALID, never hypothesis evidence
        fires = any(r.get("verdict") == "INSTRUMENT-INVALID" and ptr in canonical_dumps(r.get("when", {}))
                    for r in record.get("verdict_rules", []))
        if not fires:
            raise PreregError("ERR_REUSE_RC5",
                              "%s: no INSTRUMENT-INVALID verdict rule references %s — an RC-5 miss "
                              "must score INSTRUMENT-INVALID for the reused arms" % (where, ptr))
        consumed_strata = {_stratum(c) for c in block.get("cells", [])}
        overlap_strata = {_stratum(c) for c in cells}
        justified = rc5.get("representativeness_justification") or {}
        for s in sorted(consumed_strata):
            if s in overlap_strata:
                continue
            j = justified.get(s)
            if not (isinstance(j, str) and j.strip()):
                raise PreregError("ERR_REUSE_RC5",
                                  "%s: consumed stratum %r has no overlap cell and no representativeness "
                                  "justification (per producer AND per arm/rung stratum)" % (where, s))
    else:  # deterministic-cpu-recompute
        for field in ("recompute_command", "recompute_run_log"):
            if not (isinstance(rc5.get(field), str) and rc5[field].strip()):
                raise PreregError("ERR_REUSE_RC5", "%s: waiver missing %s" % (where, field))
        coh = rc5.get("consumed_output_hashes")
        if not (isinstance(coh, dict) and isinstance(coh.get("path"), str)
                and isinstance(coh.get("sha256"), str)):
            raise PreregError("ERR_REUSE_RC5",
                              "%s: waiver missing consumed_output_hashes {path, sha256}" % where)
        full = os.path.join(root, coh["path"])
        if not os.path.isfile(full):
            raise PreregError("ERR_REUSE_RC5", "%s: %s does not exist" % (where, coh["path"]))
        got = _file_sha256(full)
        if got != coh["sha256"]:
            raise PreregError("ERR_REUSE_RC5", "%s: %s sha256 %s != pinned %s"
                              % (where, coh["path"], got, coh["sha256"]))
        with open(full, "r", encoding="utf-8") as f:
            try:
                recomputed = json.load(f)
            except json.JSONDecodeError as e:
                raise PreregError("ERR_REUSE_RC5", "%s: %s unparseable: %s" % (where, coh["path"], e))
        fields = block.get("per_item_fields", [])
        for rec, _raw in matched_rows:
            seq = str(rec.get("seq"))
            metrics = rec.get("metrics") or {}
            if metrics.get("deterministic_repeat_identical") is not True:
                raise PreregError("ERR_REUSE_RC5",
                                  "%s: seq %s does not log deterministic_repeat_identical=true — the CPU "
                                  "waiver applies only to determinism-witnessing producers" % (where, seq))
            want = canonical_sha256({f_: metrics.get(f_) for f_ in fields})
            if recomputed.get(seq) != want:
                raise PreregError("ERR_REUSE_RC5",
                                  "%s: recomputed consumed-output hash for seq %s (%r) != hash of the exact "
                                  "consumed fields in the log (%s) — bit-identity NOT proven" % (where, seq,
                                                                                                 recomputed.get(seq), want))


# ---------------------------------------------------------------- per-block + record-level verification

def verify_reuse_block(root, record, block, mode):
    """Verify ONE reused_from block. mode: 'freeze' | 'verdict' | 'append' |
    'recheck'. Returns (matched_rows, seqs) where matched_rows = [(record, raw)].
    Raises PreregError (fail closed) on any RC violation this mode can check."""
    if mode not in ("freeze", "verdict", "append", "recheck"):
        raise PreregError("ERR_REUSE_BLOCK", "unknown reuse verification mode %r" % mode)
    producer = block.get("producer")
    where = "reused_from[producer=%s]" % producer
    if producer == record.get("id"):
        raise PreregError("ERR_REUSE_BLOCK", "%s: a record cannot reuse its own log" % where)
    role = block.get("role")
    if role not in REUSE_ROLES:
        raise PreregError("ERR_REUSE_BLOCK", "%s: role %r not in %s" % (where, role, REUSE_ROLES))
    if block.get("selection_rule") != REUSE_SELECTION_RULE:
        raise PreregError("ERR_REUSE_BLOCK",
                          "%s: selection_rule must be %r (RC-1: cell-complete, never row/seed-picked)"
                          % (where, REUSE_SELECTION_RULE))
    cells = block.get("cells") or []
    if not cells or not all(isinstance(c, dict) and isinstance(c.get(cfg.GRID_ARM_FACTOR), str) for c in cells):
        raise PreregError("ERR_REUSE_BLOCK",
                          "%s: cells must be non-empty objects each naming %r" % (where, cfg.GRID_ARM_FACTOR))
    fields = block.get("per_item_fields") or []
    if not fields:
        raise PreregError("ERR_REUSE_RC3", "%s: per_item_fields is empty — a consumer DV must be a "
                                           "pure function of declared producer fields" % where)
    if not isinstance(block.get("outcome_selected_arms"), bool):
        raise PreregError("ERR_REUSE_SURVIVOR",
                          "%s: outcome_selected_arms must be declared true/false (RC-8)" % where)

    prod, log_records, raw_lines = _producer_integrity(root, block)
    frozen_sha = block["producer_frozen_sha256"]
    matched = _matching_final_rows(log_records, raw_lines, frozen_sha, cells)
    matched_seqs = [rec["seq"] for rec, _ in matched]
    unblinded_now = os.path.isfile(os.path.join(root, cfg.VERDICTS_DIR, "%s.json" % producer))

    if role == "prospective":
        if "rows" in block:
            raise PreregError("ERR_REUSE_BLOCK",
                              "%s: prospective (Case A) blocks pin no rows — the row set is derived as "
                              "all matching final rows once the producer lands" % where)
        if block.get("producer_unblinded") is not False:
            raise PreregError("ERR_REUSE_RC4",
                              "%s: prospective block must declare producer_unblinded:false" % where)
        if mode == "freeze":
            has_final = any(r.get("event") == "run" and r.get("phase") == "final" for r in log_records)
            if has_final or unblinded_now:
                raise PreregError("ERR_REUSE_BLOCK",
                                  "%s: producer already has final-phase data (final rows=%s, unblinded=%s) — "
                                  "this is retrospective consumption; declare role:comparator under "
                                  "RC-4/RC-7 or run fresh" % (where, has_final, unblinded_now))
        if mode == "verdict":
            if not matched:
                raise PreregError("ERR_REUSE_ROWS",
                                  "%s: prospective block has no matching producer rows at consumption time"
                                  % where)
    else:  # comparator (Case B)
        rows_pin = block.get("rows")
        if not (isinstance(rows_pin, dict) and isinstance(rows_pin.get("seqs"), list)
                and isinstance(rows_pin.get("row_hashes"), list)
                and len(rows_pin["seqs"]) == len(rows_pin["row_hashes"])
                and rows_pin["seqs"]):
            raise PreregError("ERR_REUSE_BLOCK",
                              "%s: comparator block must pin rows {seqs, row_hashes} of equal non-zero "
                              "length (RC-1)" % where)
        if block.get("producer_unblinded") is not True:
            raise PreregError("ERR_REUSE_RC4",
                              "%s: comparator blocks exist for already-unblinded producers; declare "
                              "producer_unblinded:true (disclosure, RC-4) — for not-yet-run producers "
                              "use role:prospective" % where)
        if mode == "freeze" and not unblinded_now:
            raise PreregError("ERR_REUSE_RC4",
                              "%s: declared producer_unblinded:true but no verdict exists — the "
                              "disclosure must be accurate at freeze" % where)
        declared = sorted(rows_pin["seqs"])
        if declared != sorted(matched_seqs):
            raise PreregError("ERR_REUSE_ROWS",
                              "%s: declared seqs %s != all matching final rows %s — RC-1 requires the "
                              "COMPLETE cell (no subset, no superset)" % (where, declared, sorted(matched_seqs)))
        by_seq = {rec["seq"]: raw for rec, raw in matched}
        for seq, want in zip(rows_pin["seqs"], rows_pin["row_hashes"]):
            got = sha256_hex(by_seq[seq])
            if got != want:
                raise PreregError("ERR_REUSE_ROWS",
                                  "%s: seq %d line-bytes sha %s != pinned %s" % (where, seq, got, want))
        # RC-7: data-blind comparator/config selection basis
        sel = block.get("comparator_selection")
        if not isinstance(sel, dict):
            raise PreregError("ERR_REUSE_RC7",
                              "%s: comparator_selection missing — the comparator family AND its "
                              "config-selection rule must be fixed by a data-blind rule (RC-7)" % where)
        if sel.get("basis") not in RC7_BASES:
            raise PreregError("ERR_REUSE_RC7",
                              "%s: comparator_selection.basis %r not in %s — a basis selected after "
                              "unblinding makes the primary exploratory unless freshly replicated"
                              % (where, sel.get("basis"), RC7_BASES))
        ref = sel.get("ref") or {}
        if not (isinstance(ref.get("path"), str) and isinstance(ref.get("sha256"), str)):
            raise PreregError("ERR_REUSE_RC7", "%s: comparator_selection.ref {path, sha256} required" % where)
        full = os.path.join(root, ref["path"])
        if not os.path.isfile(full):
            raise PreregError("ERR_REUSE_RC7", "%s: comparator_selection.ref path %r missing"
                              % (where, ref["path"]))
        if _file_sha256(full) != ref["sha256"]:
            raise PreregError("ERR_REUSE_RC7", "%s: comparator_selection.ref %s sha mismatch — the "
                                               "data-blind rule's bytes must be pinned" % (where, ref["path"]))
        if not (isinstance(sel.get("rule_verbatim"), str) and sel["rule_verbatim"].strip()):
            raise PreregError("ERR_REUSE_RC7", "%s: comparator_selection.rule_verbatim required" % where)

    # RC-8: survivor/slope rule
    if block.get("outcome_selected_arms") is True:
        sai = block.get("selection_adjusted_inference")
        if not (isinstance(sai, dict) and isinstance(sai.get("method"), str) and sai["method"].strip()
                and isinstance(sai.get("analysis_anchor"), str) and sai["analysis_anchor"].startswith("/")):
            raise PreregError("ERR_REUSE_SURVIVOR",
                              "%s: outcome_selected_arms:true requires pre-specified "
                              "selection_adjusted_inference {method, analysis_anchor} (RC-8) — otherwise "
                              "rerun the lower rungs fresh, or keep the slope component exploratory" % where)
        anchors = set(((record.get("pins") or {}).get("analysis_script") or {}).get("output_fields", []))
        if sai["analysis_anchor"] not in anchors:
            raise PreregError("ERR_REUSE_SURVIVOR",
                              "%s: selection_adjusted_inference.analysis_anchor %s not in "
                              "pins.analysis_script.output_fields — the adjustment must live in the "
                              "pinned analysis" % (where, sai["analysis_anchor"]))

    # RC-2 pin identity + RC-3 field computability over rows.
    check_rows = matched if role == "comparator" or mode in ("verdict", "recheck") else []
    at_freeze = mode in ("freeze", "append", "recheck")
    if role == "prospective" and mode == "freeze":
        _rc2_pin_identity(where, record.get("pins"), prod.get("pins"), at_freeze=True)
    for rec, _raw in check_rows:
        _rc2_pin_identity(where + "[seq=%s]" % rec.get("seq"), record.get("pins"),
                          rec.get("pins_observed"), at_freeze=at_freeze)
        metrics = rec.get("metrics") or {}
        for f_ in fields:
            if not isinstance(metrics.get(f_), list):
                raise PreregError("ERR_REUSE_RC3",
                                  "%s: seq %s does not log per-item field %r as a list — the consumer DV "
                                  "is not computable from this row (RC-3)" % (where, rec.get("seq"), f_))

    # RC-5 batch-effect gate / CPU waiver.
    if role == "comparator" or (mode in ("verdict", "recheck") and matched):
        _check_rc5(where, block, record, matched, root, mode)
    elif mode == "freeze":
        _check_rc5(where, block, record, [], root, mode)

    return matched, sorted(matched_seqs)


def check_record_reuse(record, root, mode):
    """Record-level RC checks over ALL reused_from blocks + the RATIFICATION
    interlock. Returns [{'block': b, 'rows': [(rec, raw)], 'seqs': [...]}].
    mode as in verify_reuse_block."""
    blocks = record.get("reused_from") or []
    if not blocks:
        return []
    if record.get("schema_version") != cfg.SV_RECORD_2:
        raise PreregError("ERR_REUSE_BLOCK",
                          "reused_from requires schema %s (the machine-enforced wire format); "
                          "%s has no lawful reuse surface" % (cfg.SV_RECORD_2, cfg.SV_RECORD_1))
    if mode in ("freeze", "verdict", "append"):
        require_reuse_ratified(root, "consuming logged rows (reused_from)")
    results = []
    for block in blocks:
        rows, seqs = verify_reuse_block(root, record, block, mode)
        results.append({"block": block, "rows": rows, "seqs": seqs})
    # RC-4 record-level: when ANY block consumes already-unblinded rows, at
    # least one declared arm must be fresh (no block covers it at any rung).
    if any(b.get("producer_unblinded") for b in blocks):
        arms = set()
        for iv in (record.get("design") or {}).get("independent_vars", []):
            if iv.get("name") == cfg.GRID_ARM_FACTOR:
                arms = set(iv.get("levels", []))
        reused_arms = {c.get(cfg.GRID_ARM_FACTOR) for b in blocks for c in b.get("cells", [])}
        unknown = reused_arms - arms
        if unknown:
            raise PreregError("ERR_REUSE_RC4",
                              "reused cells name arms not in the design: %s" % sorted(unknown))
        if arms and not (arms - reused_arms):
            raise PreregError("ERR_REUSE_RC4",
                              "every declared arm is covered by reused rows — RC-4 requires >=1 "
                              "freshly-run arm in the primary contrast when consuming already-"
                              "unblinded data")
    # reuse_overrides shape (proceed-with-reason, machine-recorded)
    for i, o in enumerate(record.get("reuse_overrides") or []):
        if not (isinstance(o, dict) and o.get("cells") and isinstance(o.get("reason"), str)
                and o["reason"].strip()):
            raise PreregError("ERR_REUSE_BLOCK",
                              "reuse_overrides[%d] must carry cells + a non-empty reason" % i)
    return results
