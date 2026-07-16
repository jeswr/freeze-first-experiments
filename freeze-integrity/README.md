# freeze-integrity

A stdlib-only, fail-closed integrity engine for **pre-registered experiments**
and other auditable pipelines. Its two guarantees:

> You cannot silently mutate a frozen pre-registration, and you cannot silently
> earn a conclusion you didn't pre-register.

Every check raises a named `ERR_*` code and aborts. There are **no silent
fallbacks** and **no third-party dependencies** — Python 3.9+ standard library
only (`git` is an optional, gracefully-degrading extra used by one witness).

This is a generalized extraction: all research-domain specifics have been
removed and every previously-hardcoded constant hoisted into one config module.

---

## What it gives you

1. **Tamper-evident freeze.** Canonical-JSON content hashing plus a
   DRAFT→FROZEN freeze that records a `frozen_sha256` over the record's
   canonical bytes (with `status`/`frozen_sha256` excluded) into an append-only
   frozen index. Any later byte change to the hashed portion is detected as
   *drift*. (`prereg_core.frozen_hash` / `prereg-freeze.py` / `registry-check
   --frozen-drift`)
2. **Hash-chained append-only log.** A Merkle-style JSONL log where each line
   pins the sha256 of the previous line's exact bytes (genesis = 64 zeros,
   strictly increasing `seq`), plus an optional git-HEAD-prefix witness.
   (`prereg_core.read_log` / `registry-check --chain --append-only`)
3. **Fail-closed JSON-Schema validator.** A self-contained draft-2020-12 subset
   validator that **raises on any unsupported keyword**, so a schema can never
   promise more than is actually checked. Zero `jsonschema` dependency.
   (`prereg_core.validate_schema`)
4. **Content pins.** A precise, self-describing recursive directory-digest
   recipe for pinning input datasets, plus per-file sha256 pinning of referenced
   scripts/docs, re-verified at freeze and on every push. (`corpus-pin.py` /
   `prereg_core.corpus_hash`)
5. **Closed verdict grammar.** An arithmetic-free `and/or/not/comparator`
   expression over JSON-pointer metrics, so pass/fail rules are frozen *before
   data exists* and evaluated as a pure function — with a freeze-time
   exhaustiveness check (every pointer resolves to a declared analysis output
   field; the rule list ends in a catch-all; exactly one primary endpoint).
   (`prereg_core.eval_expr`)
6. **Epistemic-tag lint.** Every load-bearing claim must be tagged
   `MEASURED` / `LIT-BACKED` / `STIPULATED` / `EXTRAPOLATION`; a load-bearing
   `EXTRAPOLATION` is always a violation; citations must resolve to a registered
   assumption. (`claims-check.py`)
7. **Results-reuse ledger + pre-spend gate** *(optional module)*. Prevents
   silently re-consuming or double-counting prior runs ("p-hacking by reuse"),
   keyed on provable pin identity with a fail-closed "indeterminate = potential
   duplicate" rule. (`reuse-check.py` / `prereg_reuse.py`)
8. **Discipline plumbing.** A PII/account-string lint over hashed byte ranges,
   a pseudonymity requirement on identity fields, a "raw metrics only — no
   derived statistics in logged data" rule, an RFC-6902 amendment overlay as a
   pure function, and a Wilson-lower-bound decidability check so a pre-registered
   pass gate is provably powered at the planned `n`.

---

## Files

| File | Role |
|------|------|
| `prereg_config.py` | **The single config surface.** Every path, schema-version string, role set, account-pattern, identity axis, threshold and status enum. Edit this; touch nothing else. |
| `prereg_core.py` | Domain-agnostic primitives (freeze hash, chain, schema validator, pointer/verdict grammar, patch overlay, lints, Wilson, content pins). |
| `prereg_reuse.py` | **Optional** results-reuse machinery (RC-1..RC-8, ledger, collision refusal, ratification interlock). Disable with `REUSE_ENABLED = False`. |
| `prereg-freeze.py` | Validate a DRAFT record and freeze it (the driver for capabilities 1, 4, 5, 8). |
| `registry-check.py` | The push-time lint: `--chain --frozen-drift --corpus-pins --account-lint --append-only --claims --reuse`. Pre-push-hook safe. |
| `corpus-pin.py` | Reference implementation of the content-pin recipe. |
| `claims-check.py` | The epistemic-tag lint (capability 6). |
| `reuse-check.py` | Reuse-module CLI: `build` (ledger), `check --gate` (binding pre-spend gate), `audit` (producer-chain traversal). |
| `schema/record-1.json` | Baseline pre-registration record schema (generic template). |
| `schema/record-2.json` | `record-1` + the optional results-reuse surface. |
| `schema/log-1.json` | Append-only run-log line schema. |
| `schema/amend-1.json` | Amendment / JSON-Patch record schema. |
| `test_smoke.py` | Self-contained regression harness (20 tests) proving the fail-closed paths. |

`prereg_core.py` and `prereg_reuse.py` are import-only modules (underscored so
they import); the hyphenated files are CLIs you run with `python3`.

---

## Quick start

The tools operate on a **project root** (`--root`, default: current directory)
laid out per `prereg_config.py`. Copy the schema templates into the root's
`registry/schema/`, then:

```bash
# 1. copy the schemas your project uses
mkdir -p myproject/registry/schema
cp schema/*.json myproject/registry/schema/

# 2. author a DRAFT record at registry/experiments/<id>.json, then freeze it
python3 prereg-freeze.py --experiment exp-1 --agent-id coordinator-1 --root myproject

# 3. verify integrity on every push (install as a pre-push hook)
python3 registry-check.py --root myproject
ln -s "$(pwd)/registry-check.py" myproject/.git/hooks/pre-push

# 4. (optional) reuse module: build the ledger, run the binding pre-spend gate
python3 reuse-check.py --root myproject build
python3 reuse-check.py --root myproject check --record registry/experiments/exp-2.json --gate
```

Run the regression harness:

```bash
python3 test_smoke.py -v        # set FI_TEST_TMPDIR if the temp dir is read-only
```

---

## Configuring it for your project

Everything project-specific lives in **`prereg_config.py`**:

- **Layout** — `RECORDS_DIR`, `LOG_DIR`, `SCHEMA_DIR`, `VERDICTS_DIR`,
  `DATA_DIR`, `FROZEN_INDEX`, etc.
- **Namespace** — `SV_*` schema-version strings and the `ERR_` / `ERR_CLAIM_`
  code prefixes.
- **Roles** — `ROLES` and `IDENTITY_FIELDS` drive the pseudonym rule. **If you
  change `ROLES`, also regenerate the role `pattern`s in the schema `.json`
  files** (they are static JSON and cannot read the config).
- **Account lint** — `ACCOUNT_PATTERNS` (defaults: email + github URL; add your
  own org handles).
- **Reuse axes** — `REUSE_MAP_AXES`, `REUSE_SCALAR_AXES`,
  `REUSE_PRIMARY_MAP_AXIS`, `GRID_ARM_FACTOR`, `GRID_RUNG_FACTOR`, `CELL_KEYS`.
- **Optional freeze plugins (off by default)** — `REQUIRED_DEPENDENT_VARS`
  (+`REQUIRED_DV_FLAG`), `REPLICATE_TRIGGER_KEY`/`MIN_REPLICATES`,
  `REQUIRE_MANDATORY_BASELINES`, `BUDGET_SIGNOFF_THRESHOLD`.
- **Content pin** — `CORPUS_RECIPE` is kept verbatim as a self-describing spec;
  only its base directory (`DATA_DIR`) is parametrized.
- **Assumption grammar** — `ASSUMPTION_ID_RE` / `ASSUMPTION_CITE_RE` (default
  `ASM-NNNN`).

The generic schema templates (`record-1`, `record-2`) carry only
pre-registration-hygiene fields. Add project-specific fields to *your* copy of
the schema (they are `additionalProperties: false`), and wire any new
cross-field rule into `prereg-freeze.check_record`.

---

## Dependencies

- **Python 3.9+ standard library only.** No pip packages, no `jsonschema`, no
  `numpy`/`scipy` — the JSON-Schema validator and the Wilson bound are
  implemented from scratch.
- **`git`** is an *optional* runtime extra, used only by `registry-check
  --append-only`. It degrades to a loud SKIP when git or HEAD history is
  unavailable, because the hash chain is the primary, git-independent witness.
- `registry-check --claims` shells out to `claims-check.py` (bundled) so the
  epistemic lint has a single implementation.

---

## Notes on the extraction

This kit was extracted from a research programme's internal tooling and fully
generalized. Removed or made optional:

- The domain "scale-language / extrapolation-envelope" governance plugin, the
  fixed required-DV vector, the seeds-per-arm rule, the literature-KB backing
  gate, and the backlog "L-score" scorer — all dropped or turned into config.
- All programme-specific identifiers (module/class names, error-code prefixes,
  schema-version strings, role roster, account patterns, doc-anchor citations)
  were rebranded to a neutral namespace.
- The heavy, opinionated reuse machinery was split into an optional module
  decoupled from any specific identity-axis names.

What was kept as pure pre-registration hygiene (the core): canonical JSON +
freeze hash, the hash-chained log + git witness, the fail-closed schema
validator, the closed verdict grammar + freeze-time exhaustiveness checks, the
amendment overlay, the account/pseudonym/raw-metrics lints, the content-pin
digest, and the Wilson-bound decidability check.
