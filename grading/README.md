# grading — mechanical grading + tamper-evident provenance

A domain-agnostic toolkit that turns a **pre-registered experiment design** plus
an **append-only, hash-chained run log** into an **official, reproducible
verdict** computed as a *pure function of frozen inputs*, with **default-deny /
fail-closed** semantics at every step.

The reusable product here is the **discipline**, not any domain logic:

- **tamper-evident, append-only provenance** — one writer, a SHA-256 hash chain
  over exact line bytes;
- **a grader that never runs the experiment it grades** — the verdict is a
  deterministic function of frozen bytes;
- **default-deny error handling** — every refusal has a named `ERR_*` code, and
  nothing ever silently degrades to a PASS;
- **all derived statistics live only in a pinned analysis script's output**, so
  the raw log carries facts and the verdict is re-derivable;
- **pseudonymous identities** (no account strings in the immutable bytes);
- **a PASS is held to `PASS-PENDING-AUDIT` until an independent (non-runner)
  audit confirms it.**

Nothing in the control flow knows what a metric *means*: the grader treats the
analysis-output document as opaque JSON and evaluates frozen boolean rules over
JSON pointers; the log treats config/metrics as opaque JSON. Adapting it to a
new domain is a config edit, not a rewrite.

Stdlib only (Python 3.9+). No third-party packages.

---

## The tools

| file | role |
|---|---|
| `grading_common.py` | shared primitives: canonical JSON, content-hash pinning, the hash-chained log reader/verifier, a fail-closed minimal JSON-Schema validator, RFC-6902 JSON-Patch, RFC-6901 pointer resolver, the closed boolean verdict grammar, identity/PII lints. |
| `config.py` | the only domain-shaped surface: error-code prefix, identity role vocabulary + identity fields, PII denylist, pin field name, directory layout, schema filenames, `nice` toggle. |
| `log_append.py` | **the single writer** to `results-log/<id>.jsonl`. Stamps the fields a caller may never set (`seq`, `prev_sha256`, `ts`, `runner`, `schema_version`), chain-verifies the whole file before appending, schema-validates the stamped record, rejects derived statistics in raw metrics, and enforces the lawful retry-supersession channel. Importable (`append_record`). |
| `verdict_gen.py` | **the grader.** Recomputes the frozen hash and refuses on drift; applies a minimal amendment overlay (fill a placeholder pin / add a runtime pin only); selects eligible run rows from the chain-verified log (naming every exclusion); runs the sha-pinned analysis script over those rows on stdin; evaluates the frozen boolean verdict rules top-down; holds a PASS to `PASS-PENDING-AUDIT`; emits a canonical verdict object. Includes the row-heavy / paired rows-artifacts expansion path. |
| `report_gen.py` | renders a fixed-template, non-author-editable Markdown readout from exactly the frozen record + verdict object + analysis output. Prints the full pre-declared metric vector and the verbatim kill-criterion + scope envelope beside every outcome, so a PASS cannot be reported without its pre-registered limits. |
| `audit_status.py` | a pure-reader governance ledger. Derives each experiment's run-state (`DRAFT` / `FROZEN-UNRUN` / `RUN-AWAITING-VERDICT` / `VERDICTED`) from registry ground truth rather than trusting note text, flags rows awaiting an independent audit or interpretive assessment, and fails closed (exit 2) on a malformed or inconsistent ledger. |
| `freeze.py` | a **minimal** freeze step (needed to drive the loop and generally useful): schema-validate a DRAFT record, stamp the freeze bookkeeping, compute the content hash, and register `id -> frozen_sha256`. A production deployment would layer richer pre-registration checks on top. |
| `schema/grade-{reg,log,amend}-1.json` | the three wire formats, loaded at runtime as package data (resolved relative to the code, not the working root). |

---

## Run the demo

```bash
cd grading
python3 demo/run_demo.py
```

It drives the whole **freeze → append → grade → report → audit** loop on a
trivial A/B accuracy toy (no domain assets), building everything under
`demo/work/`. You will see the grade land as `PASS-PENDING-AUDIT`, then flip to
`PASS` once a `CONFIRMED` audit by a non-runner identity is filed. It is
deterministic (fixed timestamps) so re-running reproduces byte-identical records.

Each tool is also a standalone CLI, e.g.:

```bash
python3 freeze.py       --experiment <id> --agent-id coordinator-1 --root <root>
python3 log_append.py   --experiment <id> --agent-id runner-1 --record - --root <root>
python3 verdict_gen.py  --experiment <id> --agent-id coordinator-1 --root <root>
python3 report_gen.py   --experiment <id> --root <root>
python3 audit_status.py --root <root>
```

---

## The loop, concretely

1. **Author** a `grade-reg/1` record under `registry/experiments/<id>.json`
   describing hypotheses, the design (arms, seeds), pins (`named_pins` +
   `analysis_script` with its sha256 and the JSON pointers it emits),
   `endpoints`, boolean `verdict_rules`, and the verbatim `kill_criterion` +
   `scope_envelope`. Status `DRAFT`.
2. **Freeze** it. The content hash is registered; from now on any drift in the
   record's meaningful bytes is detected everywhere.
3. **Run** the experiment out-of-band and **append** each result as a
   `phase:"final"` run row via `log_append` (the only writer). Raw per-item
   facts only — no p-values, effect sizes, CIs, etc.
4. **Grade**. `verdict_gen` re-verifies the frozen hash, selects eligible rows,
   runs the pinned analysis over them (all statistics are produced *there*),
   evaluates the frozen rules, and writes `registry/verdicts/<id>.json`.
5. **Report** and **audit**. A PASS is not citable until a non-runner files a
   `CONFIRMED` audit under `registry/audits/<id>/`.

### Working-root layout (all relative to `--root`, configurable in `config.py`)

```
registry/experiments/<id>.json     frozen records
registry/frozen-index.json         {id -> frozen_sha256}
registry/amendments/<id>/*.json    minimal RFC-6902 overlays (fill pins only)
registry/verdicts/<id>.json        emitted verdict objects
registry/audits/<id>/*.json        independent audits (CONFIRMED gates a PASS)
registry/audit-status.jsonl        the governance ledger
results-log/<id>.jsonl             the append-only hash chain
reports/auto/<id>/                 analysis-output.json, verdict-<id>.md
```

---

## The verdict grammar (all of it)

Frozen `verdict_rules` are evaluated top-down; the first rule whose `when`
expression is true fires. The expression grammar is closed — no arithmetic, no
strings, no quantifiers:

```
expr := {"op":"and"|"or","a":expr,"b":expr} | {"op":"not","a":expr}
      | {"op":"gt"|"gte"|"lt"|"lte"|"eq","a":val,"b":val} | val
val  := {"metric": <json-pointer-into-analysis-output>} | {"const": number|bool}
```

A missing/null metric pointer ⇒ `INCOMPLETE-DATA` (an analysis bug can never
default to a substantive verdict). Give your rules a trivially-true catch-all
last so a verdict is never left undefined.

---

## Configuring for a new domain

Edit `config.py` — nothing else changes the algorithms:

- **`ERR_PREFIX`** — the neutral prefix on every fail-closed code.
- **`ROLES` / `PSEUDONYM_RE` / `IDENTITY_FIELDS`** — the identity vocabulary.
  When you change `ROLES`, update the matching `pattern` strings in the schemas
  (grep `schema/` for `runner|auditor`).
- **`PII_PATTERNS`** — the account-string denylist (default: email + GitHub
  URL). Append your org/handle literals to harden a deployment.
- **`NAMED_PINS_FIELD` / `PIN_VALUE_RE` / `PINNED_AT_INPUTS_PREFIX`** — the
  generic `{name -> digest | placeholder}` pin map that replaces any per-domain
  input-pin vocabulary.
- **directory layout**, **schema filenames**, and the **`nice`** subprocess
  toggle.

---

## Deliberately omitted (extension points)

This is a clean first release of the grading spine. Three pieces of the original
system were intentionally left out because they are the most domain-shaped and
not needed for a single-experiment grader:

- **Cross-experiment row reuse** — consuming another run's logged rows under a
  frozen, re-verified, in-chain-witnessed declaration. The spine is written so a
  record that declares no reuse runs without it; adding it back is a self
  -contained module. (The log event enum and record schema here carry no reuse
  surface.)
- **Claim-strength / extrapolation-language caps** keyed to model-scale rungs.
  The generic, strongly-recommended anti-overselling mechanism it sat beside —
  printing the verbatim `kill_criterion` and `scope_envelope` beside every
  outcome — is kept.
- **A coverage-disclosure block** tied to a domain census. The generic scope
  -envelope pass-through covers the honest-limits need.

Re-introduce any of these as an optional layer without touching the spine.
