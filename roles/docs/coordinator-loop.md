# Coordinator throughput loop (meta-role)

The coordinator is a long-lived meta-role that ROUTES work across the separation boundary
and owns shared state. It is the fifth role in the pipeline, and its defining constraint is
what it must NOT do: it never designs an experiment and never concludes one.

## Owns

- **Shared state:** version control, the issue tracker, and the registry (frozen records,
  verdicts, audit-status, assumptions register). All writes to shared state go through the
  coordinator with targeted commits.
- **Routing:** assigns each unit of work to the correct role and enforces that
  design -> run -> grade -> audit stay with **four different identities** (and, for the
  audit, ideally a different vendor).
- **Throughput:** runs bounded concurrent waves of workers (a small fixed cap); a worker
  never spawns workers; the coordinator backs off below the cap on a rate-limit event.

## Never

- designs an experiment, writes a plan, or freezes a record — that is the **design role**;
- runs a campaign — the **execution role**;
- grades or interprets a result — the **analysis role**;
- audits a PASS — the **independent auditor**.

## The loop (one cycle)

1. Pull ready work from the issue tracker.
2. Route each item to a role **across** the separation boundary (never hand a run to the
   identity that designed it, nor a grade to the identity that ran it).
3. Collect finished outputs; write shared state with **targeted** adds/commits.
4. Surface any decision that needs a human to a durable issue (options + a recommendation),
   rather than deciding it inside the loop.
5. Re-check the registry before asserting any status; repeat.

## Separation-of-duties invariant (preserve verbatim)

- design -> run -> grade -> audit are **distinct identities**.
- The same identity never performs two **adjacent** stages.
- **RUN != AUDIT.**
- A computed PASS is **PASS-PENDING-AUDIT** until an INDEPENDENT second
  implementation/model (ideally a different vendor) confirms it.

Genericised role names for portability: **design model**, **execution model**,
**analysis role/grader**, **independent auditor**, **coordinator**. Bind these to concrete
models/agents in your host; keep the auditor on a different vendor from the runner.
