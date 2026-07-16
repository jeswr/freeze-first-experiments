#!/usr/bin/env python3
"""report_gen — the fixed-template markdown auto-report.

    python3 report_gen.py --experiment <id> [--root <root>]

Renders reports/auto/<id>/verdict-<id>.md from EXACTLY three machine inputs:
the frozen registry record, the verdict object (registry/verdicts/<id>.json),
and the chained results-log — plus reports/auto/<id>/analysis-output.json when
verdict_gen produced one. No slot is author-editable; the OUTCOME line is copied
from the verdict object, and the kill criterion + scope envelope are printed
verbatim beside it (the anti-overselling guard, mechanised). The only free-text
section is the visually-fenced non-binding commentary appended from
reports/auto/<id>/commentary.md if present.

Fail-closed refusals:
  *_REPORT_INPUT   verdict object or frozen record missing/unreadable
  *_FROZEN_DRIFT   verdict.inputs.frozen_sha256 != the record's recomputed
                   frozen hash (a report must never render from a record that is
                   not the one the verdict was computed from)
  *_REPORT_SLOT    a mandatory slot (verdict, kill criterion, envelope,
                   hypotheses) is empty

Sections, fixed order: header pins -> kill criterion (verbatim, for EVERY
verdict incl. PASS) -> OUTCOME + fired rule -> endpoints (the full pre-declared
metric vector, ALL of them) -> scope envelope (verbatim) -> eligible & excluded
runs -> audit -> deviations/amendments -> fenced commentary.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config
import grading_common as gc

TOOL_VERSION = "report-gen/1"


def _p(root, parts):
    return os.path.join(root, *parts)


def fail(code, msg):
    print("%s: %s" % (code, msg), file=sys.stderr)
    sys.exit(1)


def short(h, n=8):
    return (h or "")[:n] if h else "n/a"


def load_json(path, what):
    if not os.path.isfile(path):
        raise gc.GradeError(gc.errc("REPORT_INPUT"), "%s missing (%s)" % (what, path))
    with open(path, "r", encoding="utf-8") as f:
        try:
            return json.load(f)
        except json.JSONDecodeError as e:
            raise gc.GradeError(gc.errc("REPORT_INPUT"), "%s unparseable: %s" % (what, e))


def _pin_display(v):
    return short(v) if isinstance(v, str) and gc.SHA256_RE.match(v) else "(at-inputs)"


def render(root, exp_id):
    verdict = load_json(_p(root, config.VERDICTS_DIR + ("%s.json" % exp_id,)), "verdict object")
    record = load_json(_p(root, config.EXPERIMENTS_DIR + ("%s.json" % exp_id,)), "frozen record")

    frozen_sha = verdict.get("inputs", {}).get("frozen_sha256")
    if not frozen_sha or gc.frozen_hash(record) != frozen_sha:
        raise gc.GradeError(gc.errc("FROZEN_DRIFT"),
                            "%s: record's recomputed frozen hash != verdict.inputs.frozen_sha256 — "
                            "the verdict was computed from different frozen bytes" % exp_id)

    # Mandatory slots — refuse to render with any of them empty.
    for slot in ("verdict", "kill_criterion_verbatim", "scope_envelope_verbatim", "hypotheses"):
        if not verdict.get(slot):
            raise gc.GradeError(gc.errc("REPORT_SLOT"), "mandatory slot %r is empty in the verdict object" % slot)

    analysis_path = _p(root, config.REPORTS_AUTO_DIR + (exp_id, "analysis-output.json"))
    analysis = load_json(analysis_path, "analysis output") if os.path.isfile(analysis_path) else None

    pins = record.get("pins", {})
    named_pins = {k: v for k, v in (pins.get(config.NAMED_PINS_FIELD, {}) or {}).items() if k != "_recipe"}
    rule_by_index = record.get("verdict_rules", [])

    L = []
    L.append("# %s verdict — %s" % (exp_id, verdict["verdict"]))
    L.append("")
    L.append("computed: %s | %s | analysis %s" % (
        verdict.get("computed_at", "n/a"), TOOL_VERSION,
        short(verdict["inputs"].get("analysis_script_sha256"))))
    L.append("frozen prereg: %s (frozen %s) | amendments applied: %s" % (
        short(frozen_sha), record.get("frozen_at", "n/a"),
        ", ".join(map(str, verdict["inputs"].get("amendments_applied", []))) or "none"))
    L.append("named pins: %s | log tail: %s" % (
        ", ".join("%s:%s" % (k, _pin_display(v)) for k, v in sorted(named_pins.items())) or "none",
        short(verdict["inputs"].get("log_tail_sha256"))))
    L.append("")
    L.append("## Pre-registered statement (from the frozen record)")
    L.append("")
    L.append("**Hypotheses:** %s — %s" % (", ".join(verdict["hypotheses"]), record.get("title", "")))
    L.append("prereg doc: %s (sha256 %s)" % (record["prereg_doc"]["path"], short(record["prereg_doc"]["sha256"])))
    L.append("")
    L.append("## Pre-registered kill criterion (verbatim) — rendered beside EVERY verdict")
    L.append("")
    L.append("> %s" % verdict["kill_criterion_verbatim"].replace("\n", "\n> "))
    L.append("")
    L.append("## OUTCOME: **%s**" % verdict["verdict"])
    L.append("")
    if verdict.get("fired_rule_index") is not None:
        i = verdict["fired_rule_index"]
        declared = rule_by_index[i]["verdict"] if 0 <= i < len(rule_by_index) else "?"
        L.append("Fired rule %d (declares `%s`): `%s`" % (
            i, declared, gc.canonical_dumps(verdict.get("fired_rule"))))
    elif verdict.get("fired_rule"):
        L.append("No rule fired cleanly; fail-closed detail: `%s`" % gc.canonical_dumps(verdict["fired_rule"]))
    else:
        L.append("No verdict rule was evaluated (completeness gate: %s)." % verdict["verdict"])
    L.append("evaluated over analysis-output.json (sha256 %s)."
             % short(verdict["inputs"].get("analysis_output_sha256")))
    if verdict["verdict"] == "PASS-PENDING-AUDIT":
        L.append("")
        L.append("**Not citable as PASS until an independent audit by a non-runner identity confirms.**")
    L.append("")
    L.append("## Endpoints (full pre-declared metric vector — all of them)")
    L.append("")
    L.append("| endpoint | role | metric | value | pre-registered test |")
    L.append("|---|---|---|---|---|")
    ep_results = {e["id"]: e for e in verdict.get("endpoint_results", [])}
    for ep in record.get("endpoints", []):
        res = ep_results.get(ep["id"], {})
        val = res.get("value")
        L.append("| %s | %s | `%s` | %s | %s |" % (
            ep["id"], ep["role"], ep["metric"],
            "—" if val is None else json.dumps(val, sort_keys=True),
            ep["test"].replace("|", "\\|")))
    if analysis is not None:
        L.append("")
        L.append("Raw analysis-output document (ALL derived statistics live here and nowhere else):")
        L.append("")
        L.append("```json")
        L.append(json.dumps(analysis, indent=2, sort_keys=True))
        L.append("```")
    L.append("")
    L.append("## Scope envelope (verbatim — binding on every citation of this verdict)")
    L.append("")
    L.append("> %s" % verdict["scope_envelope_verbatim"].replace("\n", "\n> "))
    L.append("")
    L.append("## Eligible & excluded runs")
    L.append("")
    L.append("%d eligible final run(s)." % verdict["inputs"].get("eligible_runs", 0))
    excluded = verdict["inputs"].get("excluded_runs", [])
    if excluded:
        L.append("")
        L.append("| excluded seq | reason (the failed eligibility test, named) |")
        L.append("|---|---|")
        for ex in excluded:
            L.append("| %s | %s |" % (ex.get("seq"), ex.get("reason", "").replace("|", "\\|")))
    else:
        L.append("Excluded: none.")
    L.append("")
    L.append("## Audit")
    L.append("")
    audit = verdict.get("audit", {})
    L.append("State: %s%s" % (audit.get("state", "N/A"),
                              (" (%s)" % audit["path"]) if audit.get("path") else ""))
    L.append("")
    L.append("## Deviations & amendments")
    L.append("")
    amendments = verdict["inputs"].get("amendments_applied", [])
    if amendments:
        for a in amendments:
            L.append("- amendment %s (see registry/amendments/%s/)" % (a, exp_id))
    else:
        L.append("None applied to this verdict.")
    L.append("")
    L.append("---")
    L.append("### Non-binding commentary (does not and cannot alter the verdict above)")
    L.append("")
    commentary_path = _p(root, config.REPORTS_AUTO_DIR + (exp_id, "commentary.md"))
    if os.path.isfile(commentary_path):
        with open(commentary_path, "r", encoding="utf-8") as f:
            L.append("> " + f.read().strip().replace("\n", "\n> "))
    else:
        L.append("(none)")
    L.append("")

    out_dir = _p(root, config.REPORTS_AUTO_DIR + (exp_id,))
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "verdict-%s.md" % exp_id)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(L))
    print(out_path)


def main():
    ap = argparse.ArgumentParser(description="Render the fixed-template verdict auto-report (fail-closed).")
    ap.add_argument("--experiment", required=True)
    ap.add_argument("--root", default=None)
    args = ap.parse_args()
    root = args.root or os.getcwd()
    try:
        render(root, args.experiment)
    except gc.GradeError as e:
        fail(e.code, str(e).split(": ", 1)[1])


if __name__ == "__main__":
    main()
