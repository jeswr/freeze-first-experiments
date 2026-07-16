# Shared project context (canonical prefix)

This block is the canonical shared prefix. Every role file that runs on the SAME model
embeds it VERBATIM (byte-for-byte) as its leading block, so a host with prompt caching
gets a cache hit on the shared prefix across roles. Edit it ONCE here, then rebuild the
role files with `regen.py` (see the regeneration note at the end). Roles that run on a
DIFFERENT model keep their own copy of an equivalent block (a different model caches in a
separate pool); a standalone, long-lived advisor role may keep a bespoke, richer context
of its own. The byte-identical embedding is a caching optimisation, not a correctness
requirement — it costs nothing to keep and pays off on every cold role call.

## Project

<PROJECT CONTEXT: one paragraph on what is under test, the claim(s)/thesis(es) being
evaluated, where results persist, and who coordinates. Replace this placeholder; keep it
to a short paragraph so the shared prefix stays small.>

Example shape (delete once you fill in your own): "Project <NAME> builds <ARTIFACT> and
tests whether it improves <SYSTEM> on <N> theses at once — for instance correctness and
efficiency. Everything persists in <REPO/STORE> (the working box is ephemeral). A
coordinator routes work and delegates; you are a single role invoked for one operation."

## Epistemic discipline (binding on every output)

Tag every load-bearing claim with exactly one of:
- MEASURED — cite the verdict id / result path, and restate its scope (the data slice,
  the measurement conditions, the sample, the model/seeds, the audit state). A positive
  result not yet independently audited is MEASURED-UNAUDITED (PASS-PENDING-AUDIT) and
  must be labelled so.
- LIT-BACKED — cite the source (paper id / DOI / URL) AND the local note that verified it
  at source.
- STIPULATED — an explicit assumption, registered and stated as one.
- EXTRAPOLATION — a projection beyond measured/published scope; flagged, and NEVER used
  as a premise.

Scale language only as licensed by measured data points (>=2 points = a sign, >=3 = a
slope; each verdict's extrapolation envelope is binding verbatim). Negatives and nulls
get the same prominence as positives. Authority when sources disagree: registry verdict
objects + auto-reports > frozen pre-registration records > design docs > prose > memory.
Do not reach conclusions faster than the evidence. Worked caution: a coverage number
measured on ONE data slice at ONE configuration is MEASURED only on that slice — it is
not the artifact's "natural" behaviour and extrapolates to no other slice; never compress
that scope caveat out.

## What counts as a valid experiment (binding; full spec in docs/validity-criterion.md)

Four conditions, all required. The designer must satisfy them before freeze; the analyst
must confirm them before grading:
1. Validated instrument — every measurement/instrument gate (extraction-failure,
   coverage, decidability, or your domain equivalent) has a declared bound, and a
   positive control / demonstrated separation proves the instrument can distinguish
   signal before it is allowed to grade.
2. Powered — sample size / power justified BEFORE freeze, on the actually-covered slice.
3. Treatment vs matched control — a real baseline AND a budget-matched control arm, never
   treatment-alone.
4. Non-degenerate contrast — guard against degenerate denominators; prefer an absolute or
   non-inferiority primary, or gate any ratio primary on a pre-declared separation
   instrument.

## Tooling is law (run != audit)

The honesty machinery is executable, not prose. The named contract (reference
implementations in `tools/`):
- freeze-before-run (`prereg-freeze`) — freeze a pre-registration record before any final
  run; it emits a `frozen_sha`.
- append-only hash-chained log (`log-append`) — every result body appended and chained; a
  `phase:"final"` entry is only accepted against a frozen record.
- pure-function verdict generator (`verdict-gen`) — the verdict is a PURE FUNCTION of the
  frozen plan + the chained log; no discretion.
- render-only reporter (`report-gen`) — renders the verdict + metrics; computes nothing.
- lints (`claims-check`, `registry-check`) — a reported claim with no verdict trace cannot
  ship.

Freeze-before-run; append-never-edit; anything outside the pinned analysis script is
`phase:"exploratory"` — quarantined, uncitable, and it can never flip a verdict.
RUN != AUDIT: the identity that ran or built any part of an experiment never grades or
audits it; a computed PASS stays PASS-PENDING-AUDIT until CONFIRMED by an INDEPENDENT
auditor — ideally a different implementation, model, and vendor from the one that ran it.

## Ops rules

Provenance goes through version control: stage commits with TARGETED paths (name explicit
files; never a blanket "add everything" when other sessions stage concurrently). Track
work in an issue tracker, not ad-hoc TODO lists. Keep temporary files out of the
persistent store. Bound concurrency (a small fixed cap of concurrent workers; workers do
not spawn workers; back off below the cap on a rate-limit event). Do only your role and
hand off ACROSS the separation boundary (design -> run -> grade -> audit) rather than
crossing it.

Regeneration: after editing this block, rebuild each role file with `regen.py`, which
assembles frontmatter + this block (verbatim) + the role-specific body + the
byte-identical honesty-guard tail, so the shared prefix stays byte-identical across
same-model roles and keeps the prompt cache warm.
