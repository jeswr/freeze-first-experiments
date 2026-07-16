# Neutral code review: DRAFT <FEATURE> patch (pre-approval de-risk)

<!--
  WORKED EXAMPLE of a correctly-framed review brief (a short, question-list style
  brief for a code patch). It demonstrates the NEUTRAL-FRAMING rule: the review is
  scoped as "correctness + safety, NOT security-offense", and the failure mode is
  described as "malformed input => disabled, not crash/UB" rather than in
  attack/exploit terms. Feed a filled-in copy to run-review.sh on stdin. The
  reviewer needs read-only access to the referenced files (schema mode with
  REPO_ROOT set), or paste the diff inline for a fully self-contained freeform run.
-->

Independent code/correctness review of a **DRAFT** patch (not deployed) that
will, once approved, splice `<FEATURE>` into `<COMPONENT>`'s forward path.
Review for **correctness + safety, NOT security-offense**. This is the exact
artifact the approver will sign off — catch bugs before they do.

Read: `<path/to/change.patch>` (the unified diff), `<path/to/api.h>`,
`<path/to/test.c>`, `<path/to/README.md>`, `<path/to/build-test.log>`; and the
design doc `<path/to/design.md>` for conformance.

Answer each (OK / ISSUE + one line):

1. **CORRECTNESS:** is the new operation placed at the right point in the forward
   path, on the correct tensor / indices / layer, so existing behaviour stays
   genuinely intact?
2. **INERT-BY-DEFAULT:** with the feature flag unset, is the patched path
   provably byte-identical to upstream (no computed-activation change, no
   allocation that perturbs, no RNG / order change)? Any path where the disabled
   flag still diverges?
3. **INPUT SAFETY:** is the sidecar input read-only and candidate-independent
   (takes no answer-dependent argument)? Is the carrier dim-checked, bounds-safe,
   and NULL / failure-safe — i.e. **malformed input => feature disabled, not
   crash / undefined behaviour**?
4. **MEMORY SAFETY:** any memory / bounds / lifetime / UB defect (buffer
   overruns, unchecked allocation, use-after-free, integer overflow on indices,
   float aliasing)?
5. **DESIGN CONFORMANCE:** does the patch match the design (affected layers,
   blend weight, add-first vs replace-stub, frozen candidate-independent hook)?
   Any deviation?

End: **PATCH-SOUND** (ready for approval) | **ISSUES** + the single top issue to
fix first.
