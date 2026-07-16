# Review Gate — methodology

The review gate is a *discipline* backed by a small tool. The tool is ~a hundred
lines of pure bash; the discipline is the part that catches mistakes. In the
programme this was extracted from, running every substantive frozen artifact
through the gate returned a FAIL / BLOCKER / INVALID-class verdict on the
**majority** of work that its authors already believed was ready to ship —
spurious verdicts, over-claims, and circular reasoning caught *before* anything
was committed or any compute was spent. That hit rate is the whole argument for
the gate.

## What the gate is

A cross-model second opinion, produced under hard isolation:

> Before you commit or spend on a substantive frozen artifact, send a
> self-contained brief describing it to an **independent reviewer model from a
> different vendor/family than the author**, in a **read-only, ephemeral session
> that shares none of the author's memory, context, or config**, and capture the
> **raw** findings as auditable artifacts. The findings are **advisory**: the
> author adjudicates and synthesizes them, never auto-applies them.

Two words carry the weight: **independent** (different model family, so shared
blind spots do not survive) and **isolated** (no context carryover, so the
reviewer cannot be led to the author's own conclusion).

## When to gate

Gate **before committing or spending** on any *substantive, frozen* artifact:

- a design or experiment plan about to be frozen / pre-registered;
- an interpretation or analysis about to be written into the record;
- a literature review or an adjudication whose conclusion will premise later work;
- a code patch that a human will approve and merge.

Mechanical tool-output commits (regenerated fixtures, formatting, log captures)
are exempt — there is no judgement to review.

## The rules of the discipline

1. **Different model family than the author.** The reviewer's value is that it
   does *not* share the author's training, priors, or house style. A same-family
   reviewer launders the author's blind spots back as agreement.

2. **No context carryover — ever, for a review.** The reviewer must not inherit
   the author's session, memory, or config. It judges the *brief*, not the
   author's framing. This is why `run-review.sh` mints a fresh ephemeral home
   per call and forbids memory/session persistence, and why the warm/persistent
   lane (`run-warm.sh`) is **disqualified for reviews** (see below).

3. **Findings are advisory and adjudicated — never auto-applied.** The author
   reads the raw findings, decides which to adopt, and records the reasoning.
   A reviewer finding is an input to a decision, not the decision.

4. **Reviewer citations are confidence-flagged and independently verified.**
   Models cite confidently and sometimes wrongly. Every prior-art reference the
   reviewer offers is tagged (high/medium/low confidence) and checked at the
   source before it is allowed to premise anything.

5. **Capture raw artifacts for audit.** The final message, the full event log,
   and stderr are written verbatim to a caller-named out-dir. The gate's output
   is evidence; it must be re-readable later, not summarized away.

6. **The brief is a fully self-contained packet.** Because the reviewer shares
   nothing, the packet must quote the authoritative record — thresholds, kill
   criteria, accept criteria — **verbatim and unsoftened**. See
   `templates/self-contained-packet.md`.

## Neutral framing (a first-class rule, learned the hard way)

When you ask a reviewer to check that something *resists bad input* or *cannot be
gamed*, do **not** phrase it in security-offense terms. Words like **attack,
exploit, tamper, red-team, adversary** trip some reviewer vendors' content
filters: the call returns a **0-byte output plus a cyber-flagged error**, and you
learn nothing.

Frame every integrity / robustness check **neutrally, as a correctness or
statistical review**, and describe the failure mode as behaviour, not offense:

- Not: "try to attack/exploit this to make it crash."
- Instead: "confirm that **malformed / incomplete / out-of-spec input resolves
  invalid — refused or disabled — rather than crashing or triggering undefined
  behaviour**."

`templates/example-brief.md` is a worked exemplar of the correct framing: it
scopes the task as "correctness + safety, NOT security-offense" and states the
robustness requirement as "malformed input => disabled, not crash/UB". Copy that
posture. This lint also lives at the top of the packet template.

## The one hard rule: isolated lane vs warm lane

Two runners ship together, and the distinction between them **is** the subsystem:

- **`run-review.sh` — the isolated lane.** Fresh ephemeral home per call, no
  memory, no session/rollout persistence, read-only, ignores user config. Use
  this for **all reviews and audits**. Independence comes from the *absence* of
  context carryover.

- **`run-warm.sh` — the warm lane (counter-example).** Deliberately *keeps*
  context across calls (persistent per-topic home, warm prompt cache) to save
  cost/latency on batched, related, **non-review** overflow work. It is
  **forbidden for reviews and audits**, precisely because a reviewer must never
  inherit context. It is shipped only to document the boundary in code.

If you are unsure which lane a task belongs in, it belongs in the isolated lane.

## The portable isolation contract

These invariants are the reusable capability. They are **vendor-independent**;
the reference implementation happens to spell them with OpenAI Codex CLI flags,
but the intent is what must survive a vendor swap. `run-review.sh` enforces all
six; everything vendor-specific is confined to its `reviewer_exec()` adapter.

1. **Fresh per-invocation reviewer home** via `mktemp`, with an `EXIT`-trap
   `rm -rf` so nothing persists between calls.
2. **Copy ONLY auth/config** into that home, `chmod 600`; never echo or commit
   secrets.
3. **Read-only sandbox**: no repo write, no network web-search, no
   memory/session/rollout carryover, ignore the operator's user config.
4. **Brief on stdin** as a fully self-contained packet.
5. **Raw outputs** (final message + event log + stderr) written verbatim to a
   caller-named out-dir, for audit.
6. **Foreground / blocking**; the wrapper's exit code is the reviewer's exit code.

## Adjudication and synthesis (after the gate)

The gate produces findings; the author closes the loop:

1. Read the raw findings verbatim (do not let a summary stand in for them).
2. Verify every citation at its source before it may premise anything.
3. Decide adopt / reject / defer per finding, recording the reasoning.
4. If multiple reviewers or lenses ran, **synthesize** them into one steering
   note, labelled as opinion, that never overrides a mechanical verdict.
5. Only then commit or spend.

Reproducibility note: **pin the reviewer CLI version** (e.g. via an exact package
version in `REVIEWER_CLI_PKG`). A pinned reviewer makes a captured review
re-runnable; it is a convenience, not part of the discipline.
