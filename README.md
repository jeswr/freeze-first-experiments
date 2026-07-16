# Freeze-First Experiment Framework

A general-purpose, domain-agnostic toolkit for running **rigorous, reproducible
experiments** — empirical, computational, or ML — under a discipline that makes
it *mechanically impossible* to quietly earn a conclusion you did not commit to
in advance.

The core idea: **freeze the plan before you see the data, then let a machine —
not a person — decide the outcome.** A pre-registration record (hypotheses,
design, the analysis code, the pass/fail rules, the honest-limits text) is
content-hashed and frozen. Runs append to a tamper-evident hash chain. A pure
function reads the frozen plan plus the log and emits the verdict, default-deny.
A PASS is provisional until an independent second model, from a different vendor,
confirms it. Every step is stdlib-only Python (plus a small bash wrapper) with
zero third-party dependencies.

Nothing in the engine knows what any metric *means*: verdict rules are closed
boolean expressions over JSON pointers into an opaque analysis-output document.
Adapting the framework to a new domain is a config edit and one small analysis
script, not a rewrite.

---

## Why it exists

Most ways an honest team fools itself are procedural, not malicious:

- deciding the endpoint *after* seeing which one looks good;
- tweaking a "frozen" plan and forgetting;
- re-using or double-counting a prior run's data;
- reporting a win while burying the pre-registered limits;
- letting the person who ran the experiment also grade it;
- rewarding a system for confident guessing.

This framework closes each of those with a mechanical control rather than a
promise. The reusable product is the **discipline**, encoded in runnable tools.

---

## The freeze-first lifecycle

```
   pre-register  ─►  FREEZE (content hash)  ─►  run  ─►  mechanically grade  ─►  cross-model review  ─►  audit
   (draft plan)      (immutable thereafter)     (append-    (pure function of      (independent 2nd-      (non-runner
                                                 only log)    frozen inputs)         vendor model)          confirms PASS)
```

1. **Pre-register.** Write the plan as a record: hypotheses; the design (arms,
   seeds, sample size); the analysis script pinned by sha256 with the exact
   output fields it emits; one primary endpoint; closed boolean verdict rules;
   the **verbatim** kill criterion and scope/extrapolation envelope; the budget.
2. **Freeze.** Compute a canonical-JSON content hash and register `id ->
   frozen_sha256`. The record is immutable from this instant; any later byte
   change to its meaningful content is detected as *drift* everywhere downstream.
   To change a frozen plan you write an explicit, auditable **amendment** record —
   you never edit the frozen file.
3. **Run.** Execute out-of-band and **append** each result as a `phase:"final"`
   row to an append-only, hash-chained log (each line pins the sha256 of the
   previous line's exact bytes). The log carries **raw facts only** — no p-values,
   effect sizes, or CIs; those are derived statistics and are refused in the log.
4. **Mechanically grade.** A grader that *never runs the experiment it grades*
   recomputes the frozen hash (refusing on drift), re-verifies the pinned
   analysis by sha256, runs it over the eligible rows, evaluates the frozen rules
   top-down, and emits the official verdict. **Default-deny / fail-closed:** every
   refusal carries a named `ERR_*` code and nothing ever silently degrades to a
   PASS. A missing metric is `INCOMPLETE-DATA`; a broken instrument gate is
   `INSTRUMENT-INVALID`; a passing primary is `PASS-PENDING-AUDIT`, never a bare
   PASS.
5. **Cross-model review.** Every substantive frozen design or interpretation gets
   an **independent second-model review** — a different vendor than the author,
   in a hard-isolated, read-only, ephemeral session with no shared context —
   *before* any commit or spend. Findings are advisory and adjudicated, never
   auto-applied. Reviews use neutral framing ("does malformed / incomplete input
   resolve to *invalid*?"), never adversarial wording.
6. **Audit.** A computed PASS stays `PASS-PENDING-AUDIT` until an independent
   identity — ideally a different implementation, model, and vendor from the one
   that ran it — files a `CONFIRMED` audit. **RUN ≠ AUDIT.**

### Separation of duties (the invariant, preserved verbatim)

```
design  ─►  run  ─►  grade  ─►  audit
```

- design → run → grade → audit are **distinct identities**;
- the same identity never performs two **adjacent** stages;
- **RUN ≠ AUDIT**;
- a computed PASS is **PASS-PENDING-AUDIT** until an independent second
  implementation / model (ideally a different vendor) confirms it.

---

## The four-condition validity criterion

A run is only *informative* if all four hold. The designer must satisfy them
before freeze; the analyst must confirm them before grading. Fail any one and
the number the run produces means nothing. (Full spec:
`roles/docs/validity-criterion.md`.)

1. **Validated instrument.** Whatever measures the outcome has a declared numeric
   bound, and a **positive control** demonstrates it can separate a known-positive
   from a known-negative *before* it is trusted to grade the real contrast. A
   failed instrument gate returns `INSTRUMENT-INVALID` — a broken ruler cannot
   grade.
2. **Adequately powered.** Sample size / power is justified **before freeze**, on
   the slice actually *covered* by the instrument (not the full nominal dataset if
   coverage is partial). State the coverage number beside the power calculation.
3. **Treatment vs matched control.** A real baseline **and** a **budget-matched**
   control arm — never treatment-alone. "Matched" means the control gets the same
   budget (tokens, compute, retries, context), so any difference is attributable
   to the mechanism, not the spend.
4. **Non-degenerate contrast.** Guard against degenerate denominators. Prefer an
   **absolute** or **non-inferiority** primary endpoint; if a ratio primary is
   unavoidable, gate it on a pre-declared separation instrument that certifies the
   denominator is meaningfully non-zero — so a PASS/FAIL can't be an artifact of
   the arithmetic.

---

## Honesty-first scoring

An optional evaluation rule that rewards a system for answering **only when it is
sure** (`roles/docs/honesty-first-scoring.md`, `roles/tools/honesty_score.py`):

| Outcome | Score |
|---|---|
| Abstention ("I don't know") | `0` — a miss, not a penalty |
| Correct answer | `+1` |
| **Wrong answer** | **`-W`**, with `W` in `2..5` (tunable) |

A **wrong answer is penalized more than a "don't know."** Under symmetric scoring
a guess pays off whenever `p(correct) > 0.5`, training a system to bluff; under
this rule a guess pays only when `p(correct) > W/(W+1)` (e.g. `W=4` ⇒ break-even
at 80% confidence), so *answer only when sure* becomes the dominant strategy.
Documented caveat: public leaderboards score a blank as wrong, so an
abstaining system looks worse there — keep a separate non-penalized variant for
leaderboard comparability and report both.

---

## The five subsystems

The framework is assembled from five staged subsystems. Each is independently
usable and carries its own README; together they implement the lifecycle above.

| Subsystem | Role in the lifecycle | Read |
|---|---|---|
| **`schemas/`** | The **record model** — four JSON-Schema (draft 2020-12) documents (pre-registration, chained run-log line, amendment) with a stdlib validator + integrity CLI (`expreg.py`). The wire formats every other subsystem speaks. | `schemas/README.md` |
| **`freeze-integrity/`** | The **freeze + integrity engine** — canonical-hash freeze (DRAFT→FROZEN), the hash-chained append-only log, a fail-closed schema validator, content pins, the closed verdict grammar with freeze-time exhaustiveness checks, epistemic-claim lint, and an optional results-reuse ledger + pre-spend gate. | `freeze-integrity/README.md` |
| **`grading/`** | The **mechanical grader** — a pure function that ingests a pinned run record + the frozen record and emits the official verdict (default-deny), plus the single-writer chained log-append, an audit-status ledger, and a render-only report generator. Ships a runnable demo. | `grading/README.md` |
| **`review-gate/`** | The **cross-model review discipline** — a ~130-line bash isolation wrapper that sends a self-contained brief to an independent second-vendor reviewer LLM (fresh ephemeral home, read-only, no context carryover, max reasoning effort), plus the methodology and neutral-framing templates. | `review-gate/README.md` |
| **`roles/`** | The **separation-of-duties roles** — prompt files (Markdown + YAML frontmatter) for designer → runner → analyst → auditor + a coordinator, plus the four-condition criterion, the four-tag epistemic-honesty discipline, and honesty-first scoring, wired to a small reference honesty toolchain. | `roles/README.md` |

How they compose: `roles/` says **who** may do each stage and never cross the
separation boundary; `schemas/` defines the **records** they exchange;
`freeze-integrity/` **freezes** a plan and guards the chain; `grading/` computes
the **verdict** as a pure function; `review-gate/` gets an **independent second
opinion** before any commit or spend; and a non-runner **audit** flips a
`PASS-PENDING-AUDIT` to `PASS`.

---

## Quickstart

Everything is Python 3.9+ **standard library only** (the review gate additionally
needs `bash` + coreutils and, at call time, one non-interactive second-vendor LLM
CLI). No `pip install`, no network for the core.

```bash
# 1. See the whole lifecycle run green on a neutral toy A/B (coin-bias):
python3 example/run_example.py
#    pre-register -> freeze -> run rows -> grade (PASS-PENDING-AUDIT)
#    -> integrity checks (incl. a tamper caught fail-closed) -> audit -> PASS

# 2. Each subsystem also ships its own runnable check:
python3 schemas/expreg.py selfcheck          # validate the record model + verify a demo chain
python3 grading/demo/run_demo.py             # the grading loop on a second A/B toy
python3 freeze-integrity/test_smoke.py       # 20-test fail-closed regression harness
python3 roles/regen.py --check               # assert the built role files are current
```

To adopt it in your own project, start from `example/`, then read the subsystem
READMEs in the order **schemas → freeze-integrity → grading → roles →
review-gate**. Domain-specific settings live in each subsystem's small config
surface (`freeze-integrity/prereg_config.py`, `grading/config.py`) — the
algorithms don't change.

---

## Design guarantees (what the tools enforce, not merely recommend)

- **Tamper-evident freeze** — a frozen plan cannot be silently mutated; drift is
  detected everywhere downstream.
- **Append-only provenance** — a single writer, a SHA-256 chain over exact line
  bytes; any edit or deletion upstream breaks the chain.
- **Verdict as a pure function** — re-grading the same frozen record + log yields
  the same verdict, with zero grader discretion.
- **Default-deny** — every refusal is a named `ERR_*` code; nothing degrades to a
  PASS.
- **Raw log, derived-stats-in-the-pinned-script** — the log carries facts; every
  statistic is re-derivable from the frozen analysis code.
- **Independent confirmation** — a PASS is not citable until a non-runner (ideally
  different-vendor) audit confirms it.

## License

See `LICENSE`. The recommendation is **Apache-2.0** (patent grant + explicit
contribution terms). It is the repository owner's decision to set — replace the
placeholder copyright holder and year.
