# Freeze-first experiment-record data model — specification

Four JSON Schema (draft 2020-12) documents plus a small set of cross-field rules
that give any empirical or computational research programme a machine-checkable,
tamper-evident record of an experiment's full lifecycle:

1. **Pre-registration** (`exp-reg/1`, and `exp-reg/2` which adds a
   cross-experiment result-reuse surface) — pin the hypotheses, design, exact
   analysis script and its declared output fields, endpoints with pre-declared
   tests and acceptance gates, the verbatim kill criterion, budget caps, and a
   status/frozen-hash lifecycle.
2. **Run log** (`exp-log/1`) — an append-only, hash-chained JSONL log; each line
   links to the frozen pre-registration by hash and records config, metrics,
   cost, and exit, plus auditable events.
3. **Amendments** (`exp-amend/1`) — JSON-Patch overlays applied onto a frozen
   pre-registration in sequence order, never mutating the frozen file.

The discipline in one line: **pre-register, freeze by content hash, log
immutably with a verifiable chain, and reuse or amend only through explicit,
auditable records.**

The JSON Schemas intentionally carry **field shapes only**. The cross-field
rules below are the contract that a freeze/append/verdict tool must enforce; the
bundled `expreg.py` implements the mechanical, schema-independent parts of that
contract (freeze hash, chain verification, fail-closed artifact re-verification).
Everything here is domain-agnostic — swap in your own experiments.

---

## Schema namespace

| `$id`            | `schema_version` const | Role                          |
| ---------------- | ---------------------- | ----------------------------- |
| `exp-reg-1.json` | `exp-reg/1`            | pre-registration record       |
| `exp-reg-2.json` | `exp-reg/2`            | pre-registration + reuse      |
| `exp-log-1.json` | `exp-log/1`            | append-only run-log line      |
| `exp-amend-1.json` | `exp-amend/1`        | amendment (patch overlay)     |

`additionalProperties: false` is set on every object and is **load-bearing**: it
is what makes "no undeclared fields" a checkable, tamper-evidence guarantee. Do
not relax it.

---

## Actor identities

Fields that name who did something — `frozen_by`, `budget.maintainer_signoff.by`
(reg), and `runner` (log), plus `author` (amend) — are **free-form non-empty
strings**. An actor may be a person, a CI job, a team, or an automated agent.

Adopters who want a controlled vocabulary should enforce it in their tooling or
tighten the schema locally, e.g. constrain to a configured set:

```json
{ "type": "string", "pattern": "^(ci|reviewer|runner|auditor)-[0-9]+$" }
```

The schemas ship with the loose form so no programme's role names are baked in.

---

## Pre-registration record (`exp-reg/1`, `exp-reg/2`)

### Required fields

`schema_version, id, title, hypotheses, prereg_doc, design, pins,
analysis_plan_ref, endpoints, verdict_rules, kill_criterion_verbatim, budget,
status`.

### Key field groups

- **`design`** — `independent_vars` (name + levels), `dependent_vars` (name,
  unit, `better` ∈ higher/lower/n·a, definition), `arms_mandatory_baselines`
  (the baselines a valid comparison *must* include), `seeds`, `n_planned`.
- **`pins`** — content hashes that freeze the inputs: `corpus_hashes` and
  `model_revisions` (open `name → hash` maps), the optional named
  `primary_model_hash`, and (reg/2) `artifact_hashes` (the general open pin map).
  `analysis_script` pins the analysis by `{path, sha256, output_fields}`, where
  `output_fields` is the list of JSON Pointers the script is declared to emit —
  the readout may reference only these.
- **`endpoints`** — each has `id`, `role` (primary/secondary), `metric` (a JSON
  Pointer into the metrics), and `test` (the pre-declared statistical test).
  Optional `smallest_effect_of_interest` (the minimum effect worth caring about)
  and `wilson_gate` (`threshold`, `n_planned`, `expected_rate`) encode the
  acceptance gate up front so it cannot be chosen after seeing data.
- **`verdict_rules`** — a list of `{verdict, when}`. Verdict vocabulary:
  `PASS, FAIL, NULL, INCONCLUSIVE, INSTRUMENT-INVALID, CONSTRUCTION-ANOMALY`.
- **`kill_criterion_verbatim`** — the exact, human-readable condition under
  which the experiment is abandoned. **`extrapolation_envelope_verbatim`**
  (optional) — the exact boundary beyond which results may not be generalized.
  Both are anti-overclaiming discipline; keep them verbatim, not paraphrased.
- **`budget`** — `usd_cap` (required) plus optional `gpu_hours_cap`,
  `wall_clock_cap_hours`, and a `maintainer_signoff`.
- **Lifecycle** — `status` ∈
  `DRAFT → FROZEN → RUNNING → READOUT → (BUDGET-HALT) → CLOSED`, with
  `frozen_sha256`, `frozen_at`, `frozen_by` set at freeze time.

### Optional scaling / anti-overclaiming fields

`design.scale_rungs`, `design.model_scale_rungs`, `design.scale_language_max`
(`none`/`sign-only`/`slope` — the strongest claim allowed about a scale trend),
`design.scale_trend_valid_metrics`, top-level `coverage_requirement`, and
`efficiency_relevant`. **Include these only if your study varies a size/scale
dimension** and you want to bound trend claims; otherwise omit them. They carry
no domain assumptions — a "rung" is just a level of a scale factor (dataset
size, model size, N, …).

---

## Freeze semantics

Freezing turns a `DRAFT` into a `FROZEN` record whose content is pinned by a
content hash. The **reference freeze hash** (implemented by
`expreg.py freeze-hash`) is:

```
sha256( canonical_json( record minus {status, frozen_sha256, frozen_at, frozen_by} ) )
```

where `canonical_json` is `json.dumps(obj, sort_keys=True,
separators=(",", ":"), ensure_ascii=False)` encoded UTF-8. The four volatile
lifecycle fields are excluded so that recording the hash *inside* the record does
not change it. Store the result in `frozen_sha256`.

**Rules a freeze tool must enforce (beyond the schema):**

1. Every pinned file (`prereg_doc`, `analysis_script`, `analysis_plan_ref`, each
   `*_hashes` entry, `blocking_pilot`) exists and its bytes hash to the pinned
   `sha256` — verified fail-closed.
2. Each endpoint `metric` and each `scale_trend_valid_metrics` pointer resolves
   within the analysis script's declared `output_fields`.
3. After freeze, the frozen file is immutable. Any later change is expressed as
   an **amendment** (below), never an edit.
4. A record with `supersedes` set must name an existing prior experiment `id`.

Adopters may define a different canonicalization, but it MUST be documented and
stable, and every consumer MUST use the same one.

---

## Run log (`exp-log/1`)

One JSON object per line in an append-only `results-log/<experiment>.jsonl`.

- **Chain**: line `n` carries `seq = n` (starting at 0) and `prev_sha256` = the
  sha256 of line `n-1`'s **exact bytes including its trailing newline**. The
  genesis line uses `prev_sha256 = "0"*64`. `expreg.py verify-chain` checks this.
- **Row identity**: the sha256 of a line's exact bytes (incl. newline) is that
  row's identity, and is what `supersedes` and `reuse.row_hashes` reference.
  (`expreg.py row-hash --seq N`.)
- **Linkage**: every line pins `prereg_hash` = the producer's `frozen_sha256`.
- **Events**: `event` ∈
  `run, status, unblind, audit-ref, note, supersede, reuse`.
- **Phases**: `phase` ∈ `smoke, mock, exploratory, final`. Only `final` rows are
  campaign evidence.

**Event-conditional requirements a log-append tool must enforce:**

- `run` ⇒ `phase`, `config`, `metrics`, `exit` present.
- **Raw metrics only**: `metrics` holds measured values, never derived
  statistics — those are computed at readout from the pinned analysis.
- `status` ⇒ `from`/`to` status transition.
- `supersede`/`reuse` ⇒ see below.

The schema's `if/else` block is a **scope guard**: `role:'rows'` and
`role:'sidecar'` artifact markers are legal only on `run` events. On any other
event the guard's empty `enum: []` admits no value, so a non-run line can never
carry an expansion marker.

---

## Retry supersession

The **only lawful way to replace a *successful* run row** is a *new* `run` row
that carries `supersedes` (a list of row-identity hashes) and a mandatory
`reason`. A log-append tool must enforce:

- `supersedes` appears on `run` events only.
- Each target is an existing `exit:'ok'` `run` row of the **same** `config`
  arm/cell and `phase`, not already superseded.
- Self / forward / cyclic references are impossible: a target must already be a
  prior line in the chain.
- The separate `event:'supersede'` marker **refuses** `exit:'ok'` targets — so a
  success can never be voided *without* its replacement row appended in the same
  operation. (Use `event:'supersede'` to retire non-successful rows; use a
  `run`-with-`supersedes` to replace a successful one.)

This makes "a successful result disappeared" structurally detectable.

---

## Rows and sidecar externalization

Per-item data too large to live in `metrics` (and excluded from the record's top
level by `additionalProperties:false`) is externalized to a separate JSONL and
declared by an `artifacts` entry with a `role`:

- **`role:'rows'`** — the record declares its per-item rows via **exactly one**
  `artifacts` entry `{path, sha256, role:'rows'}` pointing at a rows JSONL. At
  readout the verdict tool loads that file, **re-verifies its sha256 fail-closed**
  (a mismatch is a hard error), and feeds the **expanded rows** — never the
  record line — to the pinned analysis. Each expanded row must be a strict,
  finite JSON object.
- **`role:'sidecar'`** — for an analysis whose input contract is *(per-item rows
  + a run sidecar) together*: declare **exactly one** `role:'rows'` **and**
  **exactly one** `role:'sidecar'` entry on the same run record. Both pins are
  re-verified fail-closed at consumption time, and the **record line** (not a
  bare rows expansion, which would strand the sidecar) is fed to the analysis.

Enforcement rules a verdict tool must apply:

1. A run record **without** a `role:'rows'` entry keeps the plain
   record-line-as-stdin behaviour byte-identically. Presence of the marked entry
   is the **sole** discriminator — nothing is inferred from filenames or metrics.
2. A `role:'rows'` artifact backs **at most one** eligible run's expansion
   (duplicate use is a hard error; `expreg.py verify-artifacts` flags it).
3. A `role:'sidecar'` entry **without** its `role:'rows'` partner is
   unintelligible and refuses.
4. `role:'rows'`/`role:'sidecar'` are **run-record markers only** (the schema
   scope guard enforces this).

---

## Result reuse (`exp-reg/2`)

`exp-reg/2` lets one experiment lawfully consume another frozen experiment's
logged final-phase rows instead of re-running them.

- **`reused_from[]`** — one entry per producer experiment being consumed:
  - `producer` + `producer_frozen_sha256` + `producer_log_path` pin *which*
    frozen experiment and log.
  - `role` ∈ `prospective` (reused as own data) / `comparator` (reused as a
    baseline to compare against).
  - `cells` + `selection_rule: "all-final-rows-matching-declared-cells"` — the
    selection is the *complete* set of the producer's final rows matching the
    declared cells (no cherry-picking).
  - `per_item_fields` — which per-item fields are consumed.
  - `rows` (optional) — the exact `{seqs, row_hashes}` witnessed, re-verified
    against the producer log.
  - `producer_unblinded` / `outcome_selected_arms` — honesty flags; if arms were
    selected on outcome, `selection_adjusted_inference` must declare the
    correction.
  - `comparator_selection` (for comparator role) — the pre-existing rule that
    *fixes* which arm is the baseline (`mandatory-baseline-law`,
    `exhaustive-declared-family`, or `prior-frozen-rule`) so the comparator is
    not chosen post-hoc.
  - **`revalidation`** (required) — how the reused rows are re-checked:
    either `overlap-rerun` (re-run an overlapping sample of `n_items` and bound
    the agreement via `agreement_metric_pointer`/`agreement_bound`) or
    `deterministic-cpu-recompute` (recompute deterministically, pinning
    `consumed_output_hashes`). *This sub-object was a programme-internal rule
    label; it is renamed here to `revalidation`.*
- **`reuse_overrides[]`** — a recorded `{cells, reason}` for **deliberately
  re-running** cells that are already available, i.e. an explicit, auditable
  decision *not* to reuse.

**The `overlap-rerun` `n_items` floor is a policy, not a schema invariant.** The
schema only requires `n_items ≥ 1`; a meaningful floor (a recommended default of
**50**) belongs in your reuse-check tooling/config so it can be tuned per
programme.

**In-log witness.** When a reuse is actually consumed, the log carries a
`reuse` event: `{producer, producer_frozen_sha256, seqs, row_hashes}` — the
in-chain, re-verifiable record of exactly which producer rows were used. A
reuse-check tool must confirm this event matches a `reused_from` declaration in
the (frozen) consumer record and that the `row_hashes` still resolve in the
producer log.

---

## Amendments (`exp-amend/1`)

Amendments overlay changes onto a frozen pre-registration **without modifying the
frozen file**. A verdict tool applies the valid amendments in `seq` order as an
overlay when it reads the record.

- Each amendment pins `experiment`, a strictly increasing `seq` (from 1), `date`,
  `author`, `kind`, `rationale`, and a JSON-Patch `patch` (`add`/`replace`/
  `remove` ops on `^/…` paths).
- **`kind`**:
  - `ops` — operational change (e.g. raising a wall-clock cap, fixing a runner
    detail). A tool should whitelist which paths ops amendments may touch.
  - `design` — changes the design/analysis. These must be barred **after** the
    design-cutoff point (e.g. once final data collection begins); enforce the
    cutoff in tooling.
  - `pre-authorized-fallback` — a change taken along a path that was pre-declared
    before freeze; `pre_authorized_by` points (`^/…`) at the pre-authorizing
    clause.
- **`unblinding_state_at_write`** ∈ `pre`/`post` — records whether the author
  had seen unblinded results when writing the amendment. Post-unblinding design
  amendments are the dangerous case and should be flagged.

Ordering: apply amendments strictly by ascending `seq`; a gap or duplicate `seq`
is an error.

---

## What the schemas do *not* check (enforce in tooling)

The JSON Schemas validate *shape*. A conforming toolchain additionally enforces,
fail-closed: freeze-hash correctness and pin re-verification; endpoint-metric ⊆
declared output-fields; the raw-metrics-only rule; retry-supersession target
rules; the rows/sidecar expansion and its duplicate/orphan guards; reuse cell
completeness, comparator discipline, revalidation, and the `n_items` floor; and
the amendment path-whitelist / design-cutoff / ordering rules. `expreg.py`
implements the mechanical, domain-independent subset (validation, freeze hash,
chain verification, artifact re-verification); the study-specific statistical and
policy checks are yours to add.
