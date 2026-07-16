#!/usr/bin/env python3
"""Smoke / regression harness for the freeze-integrity kit.

    python3 test_smoke.py [-v]

Exercises the core primitives directly and drives the CLIs (prereg-freeze,
registry-check, claims-check, corpus-pin) over a throwaway root, so the
fail-closed paths — freeze, frozen-drift, chain, schema-keyword, verdict
grammar, amendment overlay, account lint, Wilson gate, content pins, reuse
collision refusal — are all pinned. Set FI_TEST_TMPDIR to a writable path if
the platform default is read-only.

This is the general port of the upstream fixture suite; extend it as you add
project-specific checks.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import prereg_config as cfg
import prereg_core as core
import prereg_reuse as reuse

PREREG_FREEZE = os.path.join(HERE, "prereg-freeze.py")
REGISTRY_CHECK = os.path.join(HERE, "registry-check.py")
CLAIMS_CHECK = os.path.join(HERE, "claims-check.py")
CORPUS_PIN = os.path.join(HERE, "corpus-pin.py")

MOCK_ANALYSIS = """\
import json, sys
recs = [json.loads(l) for l in sys.stdin if l.strip()]
k = sum(r["metrics"]["packed_bytes"] for r in recs)
g = sum(r["metrics"]["plain_bytes"] for r in recs)
print(json.dumps({"ratio": g / k, "n_runs": len(recs)}))
"""


def sha256_file(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def run_cli(script, *args, stdin=None):
    return subprocess.run([sys.executable, script] + list(args),
                          input=stdin, capture_output=True, text=True)


# ------------------------------------------------------------ pure-function unit tests

class CoreUnitTests(unittest.TestCase):
    def test_frozen_hash_excludes_status_and_hash(self):
        rec = {"id": "x", "status": "DRAFT", "frozen_sha256": "z", "a": 1}
        h1 = core.frozen_hash(rec)
        rec2 = {"id": "x", "status": "FROZEN", "frozen_sha256": "different", "a": 1}
        self.assertEqual(h1, core.frozen_hash(rec2))
        rec3 = {"id": "x", "status": "DRAFT", "frozen_sha256": "z", "a": 2}
        self.assertNotEqual(h1, core.frozen_hash(rec3))

    def test_schema_validator_fails_closed_on_unknown_keyword(self):
        with self.assertRaises(core.PreregError) as cm:
            core.validate_schema({"a": 1}, {"type": "object", "multipleOf": 3})
        self.assertEqual(cm.exception.code, "ERR_SCHEMA_KEYWORD")

    def test_eval_expr_grammar(self):
        doc = {"ratio": 3.3, "flag": True}
        expr = {"op": "and",
                "a": {"op": "gte", "a": {"metric": "/ratio"}, "b": {"const": 2.0}},
                "b": {"metric": "/flag"}}
        self.assertTrue(core.eval_expr(expr, doc))
        self.assertFalse(core.eval_expr({"op": "lt", "a": {"metric": "/ratio"}, "b": {"const": 2.0}}, doc))
        with self.assertRaises(core.MissingMetric):
            core.eval_expr({"op": "gt", "a": {"metric": "/nope"}, "b": {"const": 1}}, doc)

    def test_json_patch_is_pure_and_fails_closed(self):
        doc = {"a": {"b": 1}, "list": [1, 2]}
        out = core.json_patch_apply(doc, [{"op": "replace", "path": "/a/b", "value": 9},
                                          {"op": "add", "path": "/list/-", "value": 3}])
        self.assertEqual(out["a"]["b"], 9)
        self.assertEqual(out["list"], [1, 2, 3])
        self.assertEqual(doc["a"]["b"], 1)  # input untouched
        with self.assertRaises(core.PreregError) as cm:
            core.json_patch_apply(doc, [{"op": "replace", "path": "/missing", "value": 1}])
        self.assertEqual(cm.exception.code, "ERR_BAD_AMENDMENT")

    def test_account_lint_catches_email(self):
        with self.assertRaises(core.PreregError) as cm:
            core.require_no_account_strings(b'{"note":"reach me at a.b@example.com"}', "x")
        self.assertEqual(cm.exception.code, "ERR_ACCOUNT_IN_RECORD")

    def test_pseudonym_rule(self):
        core.require_pseudonym("coordinator-1", "x")
        with self.assertRaises(core.PreregError):
            core.require_pseudonym("Jane Doe", "x")

    def test_forbidden_metric_keys(self):
        self.assertTrue(core.find_forbidden_metric_keys({"raw": 1, "p_value": 0.01}))
        self.assertFalse(core.find_forbidden_metric_keys({"raw": 1, "count": 2}))

    def test_wilson_gate(self):
        # HAND-COMPUTED (z=1.645): p=0.95,n=50 -> ~0.872 < 0.9 (undecidable);
        # p=0.95,n=500 -> ~0.931 > 0.9 (powered).
        with self.assertRaises(core.PreregError) as cm:
            core.check_wilson_gate({"threshold": 0.9, "n_planned": 50, "expected_rate": 0.95}, "g")
        self.assertEqual(cm.exception.code, "ERR_UNPOWERED_GATE")
        self.assertGreater(core.check_wilson_gate(
            {"threshold": 0.9, "n_planned": 500, "expected_rate": 0.95}, "g"), 0.9)


# ------------------------------------------------------------ CLI + integration tests

class SpineFixture(unittest.TestCase):
    def setUp(self):
        base = os.environ.get("FI_TEST_TMPDIR") or None
        try:
            if base:
                os.makedirs(base, exist_ok=True)
            self.root = tempfile.mkdtemp(prefix="fi-fixture-", dir=base)
        except OSError:
            self.skipTest("no writable temp dir (set FI_TEST_TMPDIR)")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        for d in (cfg.SCHEMA_DIR, cfg.RECORDS_DIR, cfg.VERDICTS_DIR, cfg.LOG_DIR,
                  "docs", "analysis", os.path.join(cfg.DATA_DIR, "mock-corpus")):
            os.makedirs(os.path.join(self.root, d), exist_ok=True)
        for schema in ("record-1.json", "record-2.json", "log-1.json", "amend-1.json"):
            shutil.copy(os.path.join(HERE, "schema", schema),
                        os.path.join(self.root, cfg.SCHEMA_DIR, schema))
        self.write("docs/prereg.md", "mock prereg text\n")
        self.write("docs/sap.md", "mock statistical analysis plan\n")
        self.write("analysis/mock_analysis.py", MOCK_ANALYSIS)
        self.write("data/mock-corpus/records.jsonl", '{"id":"mock-1"}\n')

    def write(self, rel, text):
        full = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as f:
            f.write(text)

    def path(self, rel):
        return os.path.join(self.root, rel)

    def base_record(self, exp_id="mock-a", **overrides):
        rec = {
            "schema_version": cfg.SV_RECORD_1,
            "id": exp_id,
            "title": "mock byte-accounting experiment",
            "hypotheses": ["H1"],
            "prereg_doc": {"path": "docs/prereg.md", "anchors": ["H1"],
                           "sha256": sha256_file(self.path("docs/prereg.md"))},
            "design": {
                "independent_vars": [{"name": "arm", "levels": ["treatment-vs-baseline"]}],
                "dependent_vars": [
                    {"name": "packed_bytes", "unit": "bytes", "better": "lower",
                     "definition": "bytes of the packed store"},
                    {"name": "plain_bytes", "unit": "bytes", "better": "n/a",
                     "definition": "bytes of the compressed text store"},
                ],
                "n_planned": {"per_arm_items": 1},
            },
            "pins": {
                "corpus_hashes": {"_recipe": core.CORPUS_RECIPE,
                                  "mock-corpus": core.corpus_hash(self.root, "mock-corpus")},
                "analysis_script": {
                    "path": "analysis/mock_analysis.py",
                    "sha256": sha256_file(self.path("analysis/mock_analysis.py")),
                    "output_fields": ["/ratio", "/n_runs"],
                },
            },
            "analysis_plan_ref": {"path": "docs/sap.md", "anchor": exp_id,
                                  "sha256": sha256_file(self.path("docs/sap.md"))},
            "endpoints": [
                {"id": "primary", "role": "primary", "metric": "/ratio",
                 "test": "raw byte ratio vs the pre-registered 2.0 line"},
            ],
            "verdict_rules": [
                {"verdict": "FAIL", "when": {"op": "lt", "a": {"metric": "/ratio"}, "b": {"const": 2.0}}},
                {"verdict": "PASS", "when": {"op": "gte", "a": {"metric": "/ratio"}, "b": {"const": 2.0}}},
                {"verdict": "INCONCLUSIVE", "when": {"const": True}},
            ],
            "kill_criterion_verbatim": "claim dropped if <2x vs the compressed text store",
            "extrapolation_envelope_verbatim": "store-size axis extrapolates freely; no further claim",
            "budget": {"usd_cap": 0},
            "status": "DRAFT",
        }
        rec.update(overrides)
        return rec

    def freeze(self, rec, agent="coordinator-1"):
        self.write(os.path.join(cfg.RECORDS_DIR, "%s.json" % rec["id"]), json.dumps(rec) + "\n")
        return run_cli(PREREG_FREEZE, "--experiment", rec["id"], "--agent-id", agent,
                       "--root", self.root, "--frozen-at", "2026-01-01T00:00:00Z")

    def frozen_sha(self, exp_id):
        with open(self.path(cfg.FROZEN_INDEX), encoding="utf-8") as f:
            return json.load(f)[exp_id]

    def append_chain(self, exp_id, records):
        """Write a correctly-chained results-log for exp_id."""
        prev = core.GENESIS
        buf = []
        for i, rec in enumerate(records):
            r = dict(rec)
            r["seq"] = i
            r["prev_sha256"] = prev
            line = core.canonical_dumps(r) + "\n"
            prev = core.sha256_hex(line.encode("utf-8"))
            buf.append(line)
        self.write(os.path.join(cfg.LOG_DIR, "%s.jsonl" % exp_id), "".join(buf))

    def run_record(self, exp_id, prereg_hash, arm, pins_observed=None):
        return {
            "schema_version": cfg.SV_LOG,
            "ts": "2026-01-01T00:00:00Z",
            "experiment": exp_id,
            "event": "run",
            "phase": "final",
            "runner": "operator-1",
            "prereg_hash": prereg_hash,
            "config": {"arm": arm},
            "metrics": {"packed_bytes": 300, "plain_bytes": 990, "item_ok": [1]},
            "pins_observed": pins_observed or {},
            "exit": "ok",
        }


class FreezeTests(SpineFixture):
    def test_happy_freeze_and_no_drift(self):
        r = self.freeze(self.base_record())
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["status"], "FROZEN")
        # recomputed frozen hash equals index + in-record value
        with open(self.path(os.path.join(cfg.RECORDS_DIR, "mock-a.json"))) as f:
            rec = json.load(f)
        self.assertEqual(core.frozen_hash(rec), self.frozen_sha("mock-a"))
        chk = run_cli(REGISTRY_CHECK, "--root", self.root, "--frozen-drift")
        self.assertEqual(chk.returncode, 0, chk.stdout)

    def test_frozen_drift_detected(self):
        self.freeze(self.base_record())
        # tamper a hashed byte in the frozen record
        p = self.path(os.path.join(cfg.RECORDS_DIR, "mock-a.json"))
        with open(p) as f:
            rec = json.load(f)
        rec["title"] = "tampered"
        with open(p, "w") as f:
            f.write(json.dumps(rec))
        chk = run_cli(REGISTRY_CHECK, "--root", self.root, "--frozen-drift")
        self.assertEqual(chk.returncode, 1)
        self.assertIn("ERR_FROZEN_DRIFT", chk.stdout)

    def test_rules_must_be_exhaustive(self):
        rec = self.base_record()
        rec["verdict_rules"] = rec["verdict_rules"][:-1]  # drop catch-all
        r = self.freeze(rec)
        self.assertEqual(r.returncode, 1)
        self.assertIn("ERR_RULES_NOT_EXHAUSTIVE", r.stderr)

    def test_unknown_pointer_refused(self):
        rec = self.base_record()
        rec["endpoints"][0]["metric"] = "/not_declared"
        r = self.freeze(rec)
        self.assertEqual(r.returncode, 1)
        self.assertIn("ERR_UNKNOWN_POINTER", r.stderr)

    def test_account_string_refused(self):
        rec = self.base_record()
        rec["title"] = "contact a.b@example.com"
        r = self.freeze(rec)
        self.assertEqual(r.returncode, 1)
        self.assertIn("ERR_ACCOUNT_IN_RECORD", r.stderr)

    def test_corpus_pin_reproduces(self):
        self.freeze(self.base_record())
        cp = run_cli(CORPUS_PIN, "--root", self.root, "--record", "mock-a")
        self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)


class ChainTests(SpineFixture):
    def test_chain_verifies_and_tamper_breaks(self):
        r = self.freeze(self.base_record())
        self.assertEqual(r.returncode, 0, r.stderr)
        sha = self.frozen_sha("mock-a")
        # two chained rows: editing the FIRST breaks the SECOND row's prev_sha256
        self.append_chain("mock-a", [self.run_record("mock-a", sha, "treatment-vs-baseline"),
                                     self.run_record("mock-a", sha, "treatment-vs-baseline")])
        chk = run_cli(REGISTRY_CHECK, "--root", self.root, "--chain")
        self.assertEqual(chk.returncode, 0, chk.stdout)
        # flip a byte in the first line -> its hash changes -> line 1's
        # prev_sha256 no longer matches -> ERR_CHAIN
        p = self.path(os.path.join(cfg.LOG_DIR, "mock-a.jsonl"))
        with open(p, "rb") as fh:
            data = fh.read()
        data = data.replace(b'"packed_bytes":300', b'"packed_bytes":301', 1)
        with open(p, "wb") as fh:
            fh.write(data)
        with self.assertRaises(core.PreregError) as cm:
            core.read_log(p)
        self.assertEqual(cm.exception.code, "ERR_CHAIN")
        chk2 = run_cli(REGISTRY_CHECK, "--root", self.root, "--chain")
        self.assertEqual(chk2.returncode, 1)
        self.assertIn("ERR_CHAIN", chk2.stdout)

    def test_derived_stat_in_metrics_refused(self):
        r = self.freeze(self.base_record())
        sha = self.frozen_sha("mock-a")
        rr = self.run_record("mock-a", sha, "treatment-vs-baseline")
        rr["metrics"]["p_value"] = 0.01
        self.append_chain("mock-a", [rr])
        chk = run_cli(REGISTRY_CHECK, "--root", self.root, "--chain")
        self.assertEqual(chk.returncode, 1)
        self.assertIn("ERR_DERIVED_STAT", chk.stdout)


class ReuseCollisionTests(SpineFixture):
    def test_collision_refused_on_indeterminate_pins(self):
        # Producer frozen + a final run row at arm A with no provable pins.
        prod = self.base_record(exp_id="producer-a")
        r = self.freeze(prod)
        self.assertEqual(r.returncode, 0, r.stderr)
        sha = self.frozen_sha("producer-a")
        self.append_chain("producer-a",
                          [self.run_record("producer-a", sha, "treatment-vs-baseline")])
        # Consumer declares the same arm, carries no reuse decision -> collision.
        consumer = self.base_record(exp_id="consumer-a")
        r2 = self.freeze(consumer)
        self.assertEqual(r2.returncode, 1)
        self.assertIn("ERR_REUSE_COLLISION", r2.stderr)

    def test_provably_different_pins_do_not_collide(self):
        prod = self.base_record(exp_id="producer-b")
        self.freeze(prod)
        sha = self.frozen_sha("producer-b")
        # producer row carries a REAL corpus pin (different digest from consumer)
        self.append_chain("producer-b", [self.run_record(
            "producer-b", sha, "treatment-vs-baseline",
            pins_observed={"corpus_hashes": {"mock-corpus": "a" * 64}})])
        # consumer carries a different REAL corpus pin -> provably different
        consumer = self.base_record(exp_id="consumer-b")
        consumer["pins"]["corpus_hashes"]["mock-corpus"] = "b" * 64
        # (the recorded digest need not reproduce here because we bypass by using
        #  a placeholder? no — freeze re-checks. Use a placeholder instead.)
        consumer["pins"]["corpus_hashes"]["mock-corpus"] = cfg.PINNED_AT_INPUTS_PREFIX + "later"
        # with a consumer placeholder the axis is indeterminate, so this would
        # collide; instead assert the pin_axis_compare classifies real-vs-real
        # mismatch as different at the function level:
        klass = reuse.pin_axis_compare(
            {"corpus_hashes": {"mock-corpus": "b" * 64}},
            {"corpus_hashes": {"mock-corpus": "a" * 64}})
        self.assertEqual(klass["overall"], "different")


class ClaimsTests(SpineFixture):
    def test_loadbearing_extrapolation_blocks(self):
        self.write("docs/plan.md",
                   "- DECISION: ship it [EXTRAPOLATION: ASM-0001]\n")
        cc = run_cli(CLAIMS_CHECK, "--root", self.root, self.path("docs/plan.md"))
        self.assertEqual(cc.returncode, 1)
        self.assertIn("ERR_CLAIM_EXTRAPOLATION_PREMISE", cc.stdout)

    def test_measured_premise_passes(self):
        self.write("docs/plan.md",
                   "- DECISION: ship it [MEASURED: registry/verdicts/x.json]\n")
        cc = run_cli(CLAIMS_CHECK, "--root", self.root, self.path("docs/plan.md"))
        self.assertEqual(cc.returncode, 0, cc.stdout)


if __name__ == "__main__":
    unittest.main()
