# MANIFEST

Every file in the kit with a one-line description. The kit is stdlib-only
(Python 3.9+) with no third-party dependencies; the review gate additionally
needs `bash` + coreutils and, at call time, one non-interactive second-vendor
LLM CLI.

## Top level

| File | Description |
|---|---|
| `README.md` | The framework overview: the freeze-first lifecycle, the four-condition validity criterion, honesty-first scoring, how the five subsystems compose, and the quickstart. |
| `LICENSE` | License note — recommends Apache-2.0 (owner's choice to set), with instructions to apply Apache-2.0 or MIT. |
| `MANIFEST.md` | This file. |

## `example/` — the worked, end-to-end example

| File | Description |
|---|---|
| `example/README.md` | How to run the example and what each lifecycle stage demonstrates. |
| `example/run_example.py` | End-to-end driver on a neutral coin-bias A/B: pre-register → freeze → run rows → grade → integrity checks (incl. a tamper caught fail-closed) → audit → PASS. Drives the staged `grading/` tools. |
| `example/coin_analysis.py` | The example's single pinned analysis script: reads run rows on stdin, tallies heads per arm, emits `{n, rate, delta}`. |

## `schemas/` — the record model

| File | Description |
|---|---|
| `schemas/README.md` | Overview + quickstart for the four-schema research-integrity record model. |
| `schemas/SPEC.md` | The full cross-field contract (freeze semantics, retry supersession, rows/sidecar externalization, reuse discipline, amendment overlay). |
| `schemas/CHANGELOG.md` | De-branding history relative to the original internal schemas. |
| `schemas/expreg.py` | Stdlib-only reference validator + integrity CLI (`validate`, `freeze-hash`, `verify-chain`, `verify-artifacts`, `row-hash`, `selfcheck`). |
| `schemas/exp-reg-1.json` | Pre-registration record schema: hypotheses, design, pinned analysis, endpoints, verdict rules, verbatim kill criterion, budget, freeze lifecycle. |
| `schemas/exp-reg-2.json` | `exp-reg/1` plus the cross-experiment result-reuse surface (`reused_from`, `reuse_overrides`, `pins.artifact_hashes`). |
| `schemas/exp-log-1.json` | One line of the append-only, hash-chained run log. |
| `schemas/exp-amend-1.json` | Amendment record schema: an RFC-6902 JSON-Patch overlay applied to a frozen prereg in `seq` order. |
| `schemas/examples/_build_examples.py` | Generator that (re)builds the bundled examples with consistent hashes. |
| `schemas/examples/reg-1-example.json` | Valid `exp-reg/1` example (a neutral cache-policy A/B). |
| `schemas/examples/reg-2-example.json` | Valid `exp-reg/2` example (adds the reuse surface). |
| `schemas/examples/amend-1-example.json` | Valid amendment example. |
| `schemas/examples/log-example.jsonl` | A valid hash-chained run log. |
| `schemas/examples/rows-example.jsonl` | A per-item rows sidecar artifact. |

## `freeze-integrity/` — the freeze + integrity engine

| File | Description |
|---|---|
| `freeze-integrity/README.md` | Overview, quickstart, and the config surface for the fail-closed integrity engine. |
| `freeze-integrity/prereg_config.py` | The single config surface: paths, schema-version strings, role set, account patterns, thresholds, status enums (edit this; touch nothing else). |
| `freeze-integrity/prereg_core.py` | Domain-agnostic primitives: freeze hash, hash chain, schema validator, pointer/verdict grammar, patch overlay, lints, Wilson bound, content pins. |
| `freeze-integrity/prereg_reuse.py` | Optional results-reuse machinery (ledger, collision refusal, ratification interlock); disable with `REUSE_ENABLED = False`. |
| `freeze-integrity/prereg-freeze.py` | CLI: validate a DRAFT record and freeze it (drives freeze, content-pin, verdict-grammar, and decidability checks). |
| `freeze-integrity/registry-check.py` | The push-time lint CLI (`--chain --frozen-drift --corpus-pins --account-lint --append-only --claims --reuse`); pre-push-hook safe. |
| `freeze-integrity/corpus-pin.py` | Reference implementation of the recursive directory-digest content-pin recipe. |
| `freeze-integrity/claims-check.py` | The epistemic-tag lint (MEASURED / LIT-BACKED / STIPULATED / EXTRAPOLATION; a load-bearing EXTRAPOLATION is a violation). |
| `freeze-integrity/reuse-check.py` | Reuse-module CLI: `build` (ledger), `check --gate` (binding pre-spend gate), `audit` (producer-chain traversal). |
| `freeze-integrity/test_smoke.py` | Self-contained 20-test regression harness proving the fail-closed paths. |
| `freeze-integrity/schema/record-1.json` | Baseline pre-registration record schema (generic template). |
| `freeze-integrity/schema/record-2.json` | `record-1` plus the optional results-reuse surface. |
| `freeze-integrity/schema/log-1.json` | Append-only run-log line schema. |
| `freeze-integrity/schema/amend-1.json` | Amendment / JSON-Patch record schema. |

## `grading/` — the mechanical grader

| File | Description |
|---|---|
| `grading/README.md` | Overview, the freeze→append→grade→report→audit loop, the verdict grammar, and how to configure for a new domain. |
| `grading/config.py` | The only domain-shaped surface: error-code prefix, identity vocabulary, PII denylist, pin field name, directory layout, schema filenames, `nice` toggle. |
| `grading/grading_common.py` | Shared primitives: canonical JSON, content-hash pinning, the chained-log reader/verifier, a fail-closed schema validator, RFC-6902 patch, RFC-6901 pointer, the closed verdict grammar, identity/PII lints. |
| `grading/freeze.py` | A minimal freeze step: schema-validate a DRAFT record, stamp freeze bookkeeping, compute the content hash, register `id -> frozen_sha256`. |
| `grading/log_append.py` | The single writer to `results-log/<id>.jsonl`: stamps caller-forbidden fields, chain-verifies before appending, schema-validates, rejects derived statistics, enforces lawful retry-supersession. |
| `grading/verdict_gen.py` | The grader: recompute the frozen hash (refuse on drift), apply a minimal amendment overlay, select eligible rows, run the pinned analysis, evaluate the frozen rules, hold a PASS to `PASS-PENDING-AUDIT`, emit the verdict object. |
| `grading/report_gen.py` | Renders a fixed-template, non-author-editable Markdown readout (full metric vector + verbatim kill criterion + scope envelope beside every outcome). |
| `grading/audit_status.py` | A pure-reader governance ledger deriving each experiment's run-state from registry ground truth; flags rows awaiting an independent audit; fails closed on an inconsistent ledger. |
| `grading/schema/grade-reg-1.json` | The registry (pre-registration) wire format for the grader. |
| `grading/schema/grade-log-1.json` | The append-only run-log line wire format for the grader. |
| `grading/schema/grade-amend-1.json` | The amendment (JSON-Patch) wire format for the grader. |
| `grading/demo/run_demo.py` | Runs the whole grading loop on a trivial A/B accuracy toy (builds under `demo/work/`). |
| `grading/demo/analysis_toy.py` | The demo's pinned analysis script (per-arm accuracy + delta). |

## `review-gate/` — the cross-model review discipline

| File | Description |
|---|---|
| `review-gate/README.md` | Overview, requirements, configuration, usage, and how to swap in a different reviewer vendor. |
| `review-gate/METHODOLOGY.md` | The discipline as prose: when to gate, why a different model family, advisory/adjudicated findings, citation verification, raw-artifact capture, neutral framing, and the portable isolation contract. |
| `review-gate/run-review.sh` | The canonical isolated reviewer: fresh ephemeral home per call, read-only sandbox, max reasoning effort, raw outputs captured. |
| `review-gate/run-warm.sh` | The deliberate counter-example — a warm-context lane for non-review overflow work only; forbidden for reviews/audits (shipped to document the boundary in code). |
| `review-gate/templates/reviewer-framing.md` | The neutral REVIEWER-FRAMING block to paste atop every brief. |
| `review-gate/templates/self-contained-packet.md` | A domain-free brief skeleton with the neutral-framing lint baked in. |
| `review-gate/templates/example-brief.md` | A worked, correctly-framed example brief (code-patch review). |

## `roles/` — the separation-of-duties roles

| File | Description |
|---|---|
| `roles/README.md` | Overview: the four roles + two meta-roles, the invariant, layout, assembly/caching, and how to adopt. |
| `roles/regen.py` | Assembles `agents/` from `parts/` + shared snippets; `--verify-prefix` and `--check` for CI. |
| `roles/context/project-context.md` | The shared project-context prefix embedded verbatim into every same-model role (edit the one placeholder paragraph here). |
| `roles/snippets/honesty-guard.md` | The byte-identical epistemic-honesty tail appended to every role. |
| `roles/parts/experiment-designer.part.md` | Source (frontmatter + body) for the Designer role. |
| `roles/parts/experiment-runner.part.md` | Source for the Runner (execution) role. |
| `roles/parts/analyst.part.md` | Source for the Analyst / grader role. |
| `roles/parts/architecture-advisor.part.md` | Source for the Architecture-advisor role. |
| `roles/parts/_role-template.part.md` | Copy-this template for adding a new role. |
| `roles/agents/experiment-designer.md` | BUILT Designer role file a host loads (regen.py output). |
| `roles/agents/experiment-runner.md` | BUILT Runner role file. |
| `roles/agents/analyst.md` | BUILT Analyst role file. |
| `roles/agents/architecture-advisor.md` | BUILT Architecture-advisor role file. |
| `roles/agents/_role-template.md` | BUILT template role file. |
| `roles/docs/validity-criterion.md` | The four-condition "valid experiment" gate (validated instrument; powered; treatment vs matched control; non-degenerate contrast). |
| `roles/docs/honesty-first-scoring.md` | The optional asymmetric scoring module (wrong penalized more than "don't know") with the leaderboard caveat. |
| `roles/docs/coordinator-loop.md` | The coordinator meta-role: routes work across the separation boundary, owns shared state, runs bounded waves. |
| `roles/tools/_lib.py` | Shared canonical-hash / chain helpers for the reference honesty toolchain. |
| `roles/tools/prereg-freeze.py` | Reference tool: freeze a draft pre-registration record → `frozen_sha`. |
| `roles/tools/log-append.py` | Reference tool: append-only hash-chained log (+ verify). |
| `roles/tools/verdict-gen.py` | Reference tool: the pure-function verdict generator. |
| `roles/tools/report-gen.py` | Reference tool: the render-only reporter. |
| `roles/tools/claims-check.py` | Reference tool: lint load-bearing marker lines for epistemic tags. |
| `roles/tools/registry-check.py` | Reference tool: lint registry consistency. |
| `roles/tools/honesty_score.py` | Reference tool: honesty-first scoring (optional). |
