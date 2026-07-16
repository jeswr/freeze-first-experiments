# Changelog

De-branding / generalization history relative to the original internal schemas
(`kot-reg-1`, `kot-reg-2`, `kot-log-1`, `kot-amend-1`). The **structure** is
unchanged — the integrity machinery is carried over verbatim. Changes are purely
namespace and prose de-branding plus a few fields made generic/optional.

## Extracted — generalization pass

### Renamed
- Namespace `kot-*` → `exp-*` in every `$id` and `schema_version` const:
  `exp-reg/1`, `exp-reg/2`, `exp-log/1`, `exp-amend/1`.
- `pins.encoder_hash` → `pins.primary_model_hash` (neutral named pin; additional
  artifacts belong in the open `artifact_hashes` map).
- `reused_from[].rc5` → `reused_from[].revalidation` (the sub-object was named
  after an internal rule label; renamed to a documented, descriptive name).

### Prose moved to `SPEC.md`
- The four verbose `title` strings previously doubled as design-rationale essays
  citing internal design docs, tool paths, per-experiment change history, dated
  ratification notes, internal rule-label codes, and assumption ids. Each title
  is now a one-line description; all of that rationale — freeze semantics,
  cross-field constraints, retry supersession, the rows/sidecar convention, the
  reuse discipline, and the amendment overlay — now lives in `SPEC.md`.
- The `exp-log-1` `else`-branch scope-guard description was rewritten to describe
  the mechanism generically (unchanged behaviour).
- The `blocking_pilot` description was rewritten to describe a generic pinned
  pre-freeze pilot artifact.

### Made generic / configurable
- Actor fields — `frozen_by`, `budget.maintainer_signoff.by` (reg) and `runner`
  (log) — changed from a hardcoded role-vocabulary pattern
  (`^(runner|auditor|coordinator|writer|redteam|maintainer)-[0-9]+$`) to a
  free-form non-empty string. Adopters may re-tighten with their own pattern.
- `revalidation.n_items` minimum relaxed from `50` to `1`; the meaningful floor
  (recommended default 50) is now a tooling/config policy, documented in SPEC.md.

### Made optional / de-framed
- The scale/extrapolation-thesis-flavoured design fields — `design.scale_rungs`,
  `design.model_scale_rungs`, `design.scale_language_max`,
  `design.scale_trend_valid_metrics`, top-level `coverage_requirement`,
  `extrapolation_envelope_verbatim`, and `efficiency_relevant` — are now optional
  and documented generically. `scale_rungs` was removed from `design.required`
  and `extrapolation_envelope_verbatim` from the record's top-level `required`.

### Unchanged (the reusable integrity machinery)
- Hash-chaining (`prev_sha256`), prereg linkage (`prereg_hash`), row identity.
- The retry-supersession rule and the `event` enum
  (`run/status/unblind/audit-ref/note/supersede/reuse`).
- The rows/sidecar externalization with fail-closed sha256 re-verification, and
  the `if/else` scope guard confining `role:'rows'`/`role:'sidecar'` to run
  events.
- The JSON-Patch amendment overlay (`ops`/`design`/`pre-authorized-fallback`
  kinds, `unblinding_state_at_write`).
- Endpoint fields (`smallest_effect_of_interest`, `wilson_gate`), the verdict
  enum (`PASS/FAIL/NULL/INCONCLUSIVE/INSTRUMENT-INVALID/CONSTRUCTION-ANOMALY`),
  and the status lifecycle
  (`DRAFT/FROZEN/RUNNING/READOUT/BUDGET-HALT/CLOSED`).
- The reuse surface (`reused_from`/`reuse_overrides`, log `reuse` event) —
  selection rule, comparator-selection bases, prospective/comparator roles.
- `additionalProperties: false` everywhere.
