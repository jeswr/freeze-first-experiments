# What counts as a valid experiment (four-condition gate)

A domain-neutral gate the **designer must satisfy before freeze** and the **analyst must
confirm before grading**. All four conditions are required; failing any one makes the run
uninformative regardless of the number it produces.

## 1. Validated instrument

The thing that measures the outcome must be shown to work before it is trusted to grade.
- Every instrument / measurement gate — extraction-failure rate, coverage, decidability,
  or your domain's equivalent — has a **declared numeric bound** in the frozen record.
- A **positive control / demonstrated separation** proves the instrument can tell signal
  from noise *before* it is allowed to grade the real contrast. If the instrument cannot
  distinguish a known-positive from a known-negative, its verdict on the real question is
  meaningless.
- The verdict generator treats a failed instrument gate as `INSTRUMENT-INVALID`, not as a
  FAIL — you learn nothing about the hypothesis when the ruler is broken.

## 2. Powered

- Sample size / statistical power is justified **before freeze**, on the slice actually
  covered by the instrument — not on the full nominal dataset if the instrument only
  covers part of it.
- Restate the coverage number alongside the power calculation; a study powered on 1000
  items but with 35% coverage is really powered on ~350.

## 3. Treatment vs matched control

- There is a real **baseline** AND a **budget-matched control** arm. Never treatment-alone.
- "Matched" means the control gets the same budget (tokens, compute, retries, context) as
  the treatment, so any difference is attributable to the mechanism and not to spend.
- The cheapest plausible alternative — e.g. the treatment's own content rendered as plain
  text at matched budget — is the real opponent. Beat that, not a strawman.

## 4. Non-degenerate contrast

- Guard against **degenerate denominators**. If your primary is a ratio (gap-closure,
  relative lift, %-improvement) it can blow up or collapse when the denominator is near
  zero — producing a spurious PASS or FAIL that is an artifact of the arithmetic, not the
  effect.
- Prefer an **absolute** or **non-inferiority** primary endpoint. If a ratio primary is
  unavoidable, gate it on a **pre-declared separation instrument** that certifies the
  denominator is meaningfully non-zero before the ratio is allowed to grade.
- Lesson from the field: a ratio primary once "failed" only because the two arms it
  compared were nearly identical, so its denominator was ~0 — the mechanism itself was
  never actually tested. Design the estimand so this cannot happen.

---

## Checklist (paste into the pre-registration record)

- [ ] Each instrument gate has a numeric bound, and a positive control demonstrates
      separation.
- [ ] Power/sample size justified before freeze, stated on the covered slice with its
      coverage number.
- [ ] Baseline arm present AND a budget-matched control arm present.
- [ ] Primary endpoint is absolute or non-inferiority; any ratio is gated on a separation
      instrument.
- [ ] Exactly one primary endpoint; secondaries in one multiple-comparison family.
- [ ] Kill criteria written verbatim; extrapolation envelope written verbatim.
- [ ] Pre-freeze skeptic memo attached (leakage, baseline asymmetry, endpoint
      gameability, oracle-leakage).
