#!/usr/bin/env python3
"""reuse-check — artifact-ledger builder + BINDING pre-spend reuse gate +
reuse-chain audit traversal (part of the OPTIONAL reuse module).

This tool and the freeze/verdict gates share ONE implementation
(prereg_reuse.check_record_reuse), so the pre-spend answer and the
freeze/verdict answer cannot diverge.

Subcommands
-----------
build
    Regenerate <LEDGER_FILE> as a pure function of the results-log + verdicts
    dir. One line per logged final-phase run row carrying the identity axes,
    config cell, config_sha256, impl pins, observed pins, per-item metric
    fields, unblinded status, and row_sha256 (the exact line bytes). The
    committed ledger is the browsing inventory; every GATE below derives rows
    LIVE from the log so a stale ledger can never weaken a check.

check
    The PRE-SPEND GATE — BINDING for paid launches:

        check --record <RECORDS_DIR>/<id>.json --gate

    Record mode classifies every declared arm x rung cell against the live
    inventory by PIN IDENTITY:
      IDENTICAL      logged at provably identical pins
      INDETERMINATE  logged, identity unproven (placeholder/absent pins) —
                     fail-closed: treated as a potential duplicate spend
      DIFFERENT      logged only at provably different pins — NOT a collision
    Cells covered by the record's own reused_from or reuse_overrides
    declarations are reported COVERED and do not gate. With --gate the exit code
    is 3 iff any IDENTICAL/INDETERMINATE cell is UNCOVERED — the same predicate
    prereg-freeze refuses on (ERR_REUSE_COLLISION). Ad-hoc mode
    (--arm/--rung/--corpus/... --gate) keeps the conservative behaviour: ANY
    match gates.

audit
    Producer-chain traversal (RC-6) for the auditor:

        audit --experiment <id>

    walks the record's reused_from blocks recursively (chained reuse A<-B<-C:
    every link must satisfy the RC conditions independently), re-verifying at
    each link. Prints the provenance tree; exit 1 on any failed link.

Conventions: stdlib only; fail closed with ERR_* codes; no silent fallbacks.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prereg_config as cfg
import prereg_core as core
import prereg_reuse as reuse

# config keys that identify a cell (order matters for display only)
CELL_KEYS = cfg.CELL_KEYS


def _die(code, msg):
    sys.stderr.write("%s: %s\n" % (code, msg))
    sys.exit(2)


def _root(args):
    return os.path.abspath(args.root) if getattr(args, "root", None) else os.getcwd()


def build(args):
    root = _root(args)
    if not os.path.isdir(os.path.join(root, cfg.LOG_DIR)):
        _die("ERR_NO_RESULTS_LOG", os.path.join(root, cfg.LOG_DIR))
    try:
        rows = reuse.derive_artifact_rows(root, include_all=args.all)
    except core.PreregError as e:
        _die(e.code, str(e).split(": ", 1)[1])
    ledger_path = os.path.join(root, cfg.LEDGER_FILE)
    os.makedirs(os.path.dirname(ledger_path), exist_ok=True)
    with open(ledger_path, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, sort_keys=True) + "\n")
    print(
        "artifact-ledger: wrote %d rows from %d experiments -> %s"
        % (len(rows), len({r["experiment"] for r in rows}), cfg.LEDGER_FILE)
    )
    return 0


def _cell_str(cfg_row):
    return " ".join(
        "%s=%s" % (k, cfg_row[k]) for k in CELL_KEYS if k in cfg_row and cfg_row[k] is not None
    )


def _match(entry, args):
    cfg_row = entry.get("config") or {}
    if args.arm and cfg_row.get(cfg.GRID_ARM_FACTOR) != args.arm:
        return False
    if args.rung and cfg_row.get(cfg.GRID_RUNG_FACTOR) != args.rung:
        return False
    if args.seed is not None and cfg_row.get("seed") != args.seed:
        return False
    if args.producer and entry.get("experiment") != args.producer:
        return False
    if args.metric and args.metric not in entry.get("metrics_logged", []):
        return False
    if args.config_sha256 and entry.get("config_sha256") != args.config_sha256:
        return False
    if args.impl_sha256 and args.impl_sha256 not in (entry.get("impl_pins") or {}).values():
        return False
    if args.unblinded_only and not entry.get("unblinded"):
        return False
    if args.corpus:
        ch = (entry.get("pins") or {}).get("corpus_hashes") or {}
        if args.corpus not in ch and args.corpus not in ch.values():
            return False
    if args.model_revision:
        mr = (entry.get("pins") or {}).get("model_revisions") or {}
        if args.model_revision not in mr and args.model_revision not in [
            str(v) for v in mr.values()
        ]:
            return False
    return True


def _report_matches(matches):
    by_cell = {}
    for m in matches:
        key = (m["experiment"], _cell_str(m.get("config") or {}))
        by_cell.setdefault(key, []).append(m)
    for (exp, cell), ms in sorted(by_cell.items()):
        m0 = ms[0]
        print(
            "  MATCH producer=%s cell[%s] rows=%d n_items=%s per_item=%s unblinded=%s log=%s"
            % (
                exp,
                cell,
                len(ms),
                m0.get("n_items"),
                ",".join(m0.get("per_item_fields") or []) or "-",
                m0.get("unblinded"),
                m0.get("log_path"),
            )
        )


def _check_record_mode(args, root, rows):
    """Record mode: pin-identity-tiered per-cell classification + the frozen
    collision predicate (shared with prereg-freeze). Returns exit code."""
    with open(args.record, "r", encoding="utf-8") as fh:
        rec = json.load(fh)
    rec_pins = rec.get("pins") or {}
    declared = [b.get("cells", []) for b in rec.get("reused_from", []) or []]
    overridden = [o.get("cells", []) for o in rec.get("reuse_overrides", []) or []]
    grid = reuse.record_grid_cells(rec)
    deps = rec.get("depends_on", [])
    af, rf = cfg.GRID_ARM_FACTOR, cfg.GRID_RUNG_FACTOR
    print(
        "pre-spend reuse check for record %s (%d grid cells; depends_on=%s)"
        % (args.record, len(grid), ",".join(deps))
    )
    n_covered_decl, n_blocking, n_different, n_free = 0, 0, 0, 0
    for arm, rung in grid:
        # rung-less logged rows match any rung cell (same fail-closed rule as
        # prereg_reuse.reuse_collisions — the two surfaces must agree)
        hits = [r for r in rows
                if r["experiment"] != rec.get("id")
                and (r.get("config") or {}).get(af) == arm
                and (rung is None or rf not in (r.get("config") or {})
                     or (r.get("config") or {}).get(rf) == rung)]
        if not hits:
            n_free += 1
            continue
        classes = {}
        for r in hits:
            cls = reuse.pin_axis_compare(rec_pins, r.get("pins"))["overall"]
            classes.setdefault(cls, []).append(r)
        colliding = classes.get("identical", []) + classes.get("indeterminate", [])
        covered = (reuse._covered(arm, rung, declared) or reuse._covered(arm, rung, overridden))
        if colliding and covered:
            n_covered_decl += 1
            label = "COVERED "
        elif colliding:
            n_blocking += 1
            label = ("IDENTICAL" if classes.get("identical") else "INDETERM.")
        else:
            n_different += 1
            label = "DIFFERENT"
        producers = sorted({r["experiment"] for r in hits})
        unblinded = any(r.get("unblinded") for r in hits)
        print("  %-9s arm=%-32s rung=%-6s rows=%3d unblinded=%-5s producers=%s"
              % (label, arm, rung, len(hits), unblinded, ",".join(producers)))
    # renamed-identical heuristic: same impl pin or config hash under another arm name
    named_arms = {a for a, _ in grid}
    impl_vals = {v for r in rows for v in (r.get("impl_pins") or {}).values()
                 if (r.get("config") or {}).get(af) in named_arms}
    renamed = [r for r in rows
               if (r.get("config") or {}).get(af) not in named_arms
               and impl_vals & set((r.get("impl_pins") or {}).values())]
    for r in renamed[:10]:
        print("  RENAMED-CANDIDATE producer=%s cell[%s] shares impl pins with a declared arm "
              "under another name — verify RC-2 config identity before treating as distinct"
              % (r["experiment"], _cell_str(r.get("config") or {})))
    print("cells: %d blocking (identical/indeterminate pins, no frozen reuse decision); "
          "%d covered by reused_from/reuse_overrides; %d provably-different pins (no gate); "
          "%d unlogged" % (n_blocking, n_covered_decl, n_different, n_free))
    if n_blocking:
        print(
            "NOTE: consuming logged rows is lawful ONLY through a frozen record-2 reused_from"
            " block satisfying RC-1..RC-8; a deliberate fresh re-run of ledger-held cells needs"
            " a reuse_overrides entry (machine-recorded reason). prereg-freeze refuses these"
            " cells with ERR_REUSE_COLLISION until one of those is declared."
        )
        if args.gate:
            print("GATE: %d uncovered cell(s) with identical/unproven-different pins — STOP; "
                  "no spend before a frozen reuse decision (exit 3)." % n_blocking)
            return 3
        print("WARNING: run WITHOUT --gate — this output is DISCOVERY ONLY and licenses "
              "nothing; paid launches must use --gate (binding, exit 3).")
    return 0


def check(args):
    root = _root(args)
    try:
        rows = reuse.derive_artifact_rows(root)
    except core.PreregError as e:
        _die(e.code, str(e).split(": ", 1)[1])

    if args.record:
        return _check_record_mode(args, root, rows)

    matches = [e for e in rows if _match(e, args)]
    if matches:
        print("pre-spend reuse check: %d matching logged rows" % len(matches))
        _report_matches(matches)
    else:
        print("pre-spend reuse check: no matching logged cells")
    if matches and args.gate:
        print(
            "GATE: matching logged results exist — STOP; consuming them requires a frozen"
            " record-2 reused_from block (RC-1..RC-8), a deliberate re-run requires a"
            " reuse_overrides entry (exit 3)."
        )
        return 3
    if matches and not args.gate:
        print("WARNING: run WITHOUT --gate — discovery only; paid launches must use --gate.")
    return 0


def audit(args):
    """RC-6 traversal: re-verify the full producer chain behind a record's
    reused_from blocks, recursively. Exit 1 on any failed link."""
    root = _root(args)
    failures = []

    def walk(exp_id, depth, seen):
        indent = "  " * depth
        if exp_id in seen:
            print("%s%s: CYCLE — already on this chain" % (indent, exp_id))
            failures.append((exp_id, "reuse chain cycle"))
            return
        rec_path = os.path.join(root, cfg.RECORDS_DIR, "%s.json" % exp_id)
        if not os.path.isfile(rec_path):
            print("%s%s: MISSING record file" % (indent, exp_id))
            failures.append((exp_id, "record file missing"))
            return
        with open(rec_path, "r", encoding="utf-8") as fh:
            record = json.load(fh)
        blocks = record.get("reused_from") or []
        if not blocks:
            print("%s%s: no reuse (leaf)" % (indent, exp_id))
            return
        try:
            results = reuse.check_record_reuse(record, root, mode="recheck")
        except core.PreregError as e:
            print("%s%s: FAIL %s" % (indent, exp_id, e))
            failures.append((exp_id, str(e)))
            return
        for res in results:
            b = res["block"]
            print("%s%s <- %s [%s] cells=%d rows=%d seqs=%s unblinded=%s outcome_selected=%s"
                  % (indent, exp_id, b["producer"], b["role"], len(b.get("cells", [])),
                     len(res["rows"]), res["seqs"], b.get("producer_unblinded"),
                     b.get("outcome_selected_arms")))
            walk(b["producer"], depth + 1, seen | {exp_id})

    walk(args.experiment, 0, frozenset())
    if failures:
        print("reuse-audit: %d failed link(s)" % len(failures))
        return 1
    print("reuse-audit: chain verifies")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=None, help="project root (default: CWD)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="regenerate the artifact ledger")
    b.add_argument("--all", action="store_true",
                   help="include non-final phases (exploratory rows are uncitable; "
                        "listed only so re-analysis work is visible)")
    b.set_defaults(func=build)

    c = sub.add_parser("check", help="the pre-spend gate (BINDING with --gate)")
    c.add_argument("--record", help="a <RECORDS_DIR>/<id>.json to expand and check")
    c.add_argument("--arm")
    c.add_argument("--rung")
    c.add_argument("--seed", type=int)
    c.add_argument("--corpus", help="corpus name or sha256 pin")
    c.add_argument("--model-revision", help="model name or revision pin")
    c.add_argument("--producer", help="restrict to one producer experiment id")
    c.add_argument("--metric", help="require this metric key to be logged")
    c.add_argument("--config-sha256", help="exact canonical config hash")
    c.add_argument("--impl-sha256", help="an implementation pin (config *_sha256 value) — "
                                         "finds renamed-identical arm implementations")
    c.add_argument("--unblinded-only", action="store_true",
                   help="only rows whose producer already has a verdict (RC-4 surface)")
    c.add_argument("--gate", action="store_true",
                   help="BINDING: exit 3 on uncovered identical/indeterminate-pin cells "
                        "(record mode) or on any match (ad-hoc mode) — REQUIRED for paid launches")
    c.set_defaults(func=check)

    a = sub.add_parser("audit", help="re-verify the reused_from producer chain (RC-6)")
    a.add_argument("--experiment", required=True, help="consumer experiment id")
    a.set_defaults(func=audit)

    args = ap.parse_args()
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
