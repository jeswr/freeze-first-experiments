# example — the freeze-first lifecycle on a toy domain

A minimal, self-contained worked example that drives the whole framework
lifecycle end to end on a neutral toy A/B: **does a candidate coin-minting
process ("treatment") land heads at a higher rate than the current process
("control")?**

Nothing here is domain-specific to the engine — the coin-bias framing lives
entirely in one pre-registration record and one small pinned analysis script;
the grading/integrity machinery is the staged `grading/` subsystem, unchanged.

## Run it

```bash
python3 example/run_example.py
```

One command. Exit code `0` means the whole lifecycle ran green. It builds a
fresh working root under `example/work/` (safe to delete; regenerated on every
run) and walks these stages:

1. **Pre-register** — write a DRAFT `grade-reg/1` record: the hypothesis, two
   arms (treatment + a matched control), a pinned analysis script with its
   declared output pointers, one primary endpoint, closed boolean verdict rules,
   and the verbatim kill criterion + scope envelope.
2. **Freeze** — content-hash the record and register `id -> frozen_sha256`. From
   here any drift in the record's meaningful bytes is detected everywhere.
3. **Run record** — append four hash-chained `phase:"final"` run rows (2 arms x
   2 seeds) carrying only **raw** per-flip 0/1 outcomes (no rates, no deltas —
   those are derived statistics and may not live in the raw log).
4. **Grade** — the grader recomputes the frozen hash, re-verifies the pinned
   analysis by sha256, runs it over the eligible rows, evaluates the frozen
   rules top-down, and emits the official verdict. A PASS is held to
   `PASS-PENDING-AUDIT`.
5. **Integrity checks** — the append-only chain verifies; the frozen record still
   hashes to the registered index; and a deliberate one-byte tamper of the
   frozen record is **caught fail-closed** (`*_FROZEN_DRIFT`), then reverted.
6. **Report** — render the fixed-template Markdown readout (prints the full
   pre-declared metric vector and the verbatim kill criterion + scope envelope
   beside the outcome).
7. **Audit -> PASS** — file a `CONFIRMED` audit by a non-runner identity and
   re-grade; the verdict flips from `PASS-PENDING-AUDIT` to `PASS`.

## What "runs green" demonstrates

- the verdict is a **pure function** of frozen inputs (re-grading the same frozen
  record + log yields the same verdict);
- **default-deny**: a tampered frozen record produces *no* verdict, never a
  silent PASS;
- a **PASS is not citable** until an independent (non-runner) audit confirms it;
- the raw log carries facts (per-flip 0/1); every derived statistic
  (`rate`, `delta`) is produced *only* by the pinned analysis script.

## Files

| File | What it is |
|---|---|
| `run_example.py` | The end-to-end driver. Imports the staged `grading/` tools directly. |
| `coin_analysis.py` | The pinned analysis script (the toy domain's only analysis code): reads run rows on stdin, tallies heads per arm, emits `{n, rate, delta}`. |
| `work/` | Generated on each run (git-ignorable); holds the frozen record, hash-chained log, verdict, and report. |

## Where to go next

The other subsystems ship their own runnable checks:

```bash
python3 schemas/expreg.py selfcheck          # validate the record model + verify a demo chain
python3 grading/demo/run_demo.py             # the grading loop on a different A/B toy
python3 freeze-integrity/test_smoke.py       # 20-test fail-closed regression harness
python3 roles/regen.py --check               # assert the built role files are current
```
