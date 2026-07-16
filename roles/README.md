# roles — a prompt-only, role-based discipline for trustworthy experiments

A separation-of-duties pipeline for running research experiments you can trust. The
reusable capability is a **methodology encoded as roles**: a set of agent system-prompt
files (Markdown + YAML frontmatter) plus a small executable honesty toolchain, arranged so
that **no single identity crosses two adjacent stages** of

```
design  ->  run  ->  grade  ->  audit
```

Everything here is domain-agnostic. Drop it into any project that runs experiments (ML or
otherwise), fill in one placeholder paragraph, bind the roles to concrete models/agents in
your host, and you have a working discipline.

## The four roles (+ two meta-roles)

| Role | File | Does | Never does |
|------|------|------|------------|
| **Designer** | `agents/experiment-designer.md` | Turns a falsifiable claim into a *frozen* pre-registration record: one primary endpoint, declared baseline + matched control, power justified before freeze, per-instrument gates with bounds, verbatim kill criteria + extrapolation envelope; hash-pins inputs; runs a $0 mock and a pre-freeze skeptic attack. | run, grade, audit |
| **Runner** | `agents/experiment-runner.md` | Executes ONLY the already-frozen design on a pinned harness; verifies every pin fail-closed; keeps provenance; computes the **mechanical** verdict (pure function of frozen plan + hash-chained log) and triggers the audit. | design, conclude, audit |
| **Analyst / grader** | `agents/analyst.md` | Runs the pure-function grader + the pre-registered stats/extrapolation; writes an honest readout with nulls at equal prominence. | grade a run its own identity ran, audit |
| **Architecture advisor** | `agents/architecture-advisor.md` | Long-lived design/seam thinking; emits **forks** (options + why-uncertain + deciding experiment + kill). | run, grade |
| **Coordinator** (meta) | `docs/coordinator-loop.md` | Routes work across the separation boundary; owns shared state; runs bounded waves. | design, conclude |
| **Independent auditor** (meta) | — bind to a **different vendor** | Independently CONFIRMs a computed PASS. A PASS is `PASS-PENDING-AUDIT` until it does. | design, run |

### The invariant (preserve verbatim)

- design -> run -> grade -> audit are **distinct identities**.
- The same identity never performs two **adjacent** stages.
- **RUN != AUDIT.**
- A computed PASS is **PASS-PENDING-AUDIT** until an INDEPENDENT second
  implementation/model (ideally a different vendor) confirms it.

## Layout

```
roles/
  README.md                     # this file
  regen.py                      # assembles agents/ from parts/ + shared snippets
  context/project-context.md    # the shared prefix (edit the placeholder here)
  snippets/honesty-guard.md     # the byte-identical honesty tail (edit here)
  parts/                        # role SOURCE: frontmatter + body + markers
    experiment-designer.part.md
    experiment-runner.part.md
    analyst.part.md
    architecture-advisor.part.md
    _role-template.part.md      # copy this to add a new role
  agents/                       # BUILT role files a host loads (regen.py output)
  docs/
    validity-criterion.md       # the four-condition "valid experiment" gate
    honesty-first-scoring.md    # optional asymmetric scoring module
    coordinator-loop.md         # the coordinator meta-role
  tools/                        # reference honesty toolchain (Python 3 stdlib only)
    prereg-freeze.py            # freeze-before-run  -> frozen_sha
    log-append.py               # append-only hash-chained log (+ verify)
    verdict-gen.py              # pure-function verdict generator
    report-gen.py               # render-only reporter
    claims-check.py             # lint load-bearing marker lines
    registry-check.py           # lint registry consistency
    honesty_score.py            # honesty-first scoring (optional)
    _lib.py                     # shared canonical-hash / chain helpers
```

## How the role files are assembled (and the caching trick)

Each role = **frontmatter** + a **shared project-context prefix** + a **role-specific body**
+ a **byte-identical honesty-guard tail**. The prefix and tail live in one place each
(`context/`, `snippets/`) and are inserted VERBATIM into every role by `regen.py`:

```bash
python3 regen.py                 # build agents/ from parts/
python3 regen.py --verify-prefix # assert the shared prefix is byte-identical across roles
python3 regen.py --check         # CI: nonzero exit if agents/ is stale
```

Keeping the shared prefix **byte-identical** across same-model roles is a **prompt-cache
optimisation**: a host that caches prompt prefixes reuses the cached block across every
role's first call. It is not required for correctness — it just makes cold role calls
cheap. Roles that run on a *different* model cache in a separate pool, so the execution
role can keep its own equivalent copy; the advisor is standalone with a bespoke context.

## Using it in your project

1. **Fill in the placeholder.** Edit `context/project-context.md`: replace the
   `<PROJECT CONTEXT: ...>` paragraph with one paragraph on what is under test and where
   results persist. Optionally fill the `<DESIGN CONSTRAINTS>` / `<CONTEXT SOURCES>`
   placeholders in `parts/architecture-advisor.part.md`.
2. **Bind the roles.** Set `tools:` and `model:` in each part's frontmatter to your host's
   values (`<TOOLS>`, `<DESIGN_MODEL>`, `<EXECUTION_MODEL>`). Keep the **auditor on a
   different vendor** from the runner.
3. **Rebuild.** `python3 regen.py`. Load `agents/*.md` into your host's per-role
   system-prompt mechanism (e.g. a `.claude/agents/`-style loader, or any framework that
   loads a system prompt per role).
4. **Wire the toolchain** (optional but recommended) into your run scripts — see below.

## The honesty toolchain (a named contract)

The prompts call these tools **by name**; the `tools/` directory ships runnable reference
implementations (Python 3 **standard library only** — `json`, `hashlib`, `argparse`). Swap
in your own as long as they honour the same contract. End-to-end:

```bash
# 1. designer freezes a draft pre-registration record
python3 tools/prereg-freeze.py --record draft.json --registry ./registry
#    -> registry/experiments/<id>.json with a frozen_sha

# 2. runner appends raw results to an append-only hash-chained log
python3 tools/log-append.py append --log run.jsonl --record <id> \
    --phase final --frozen-sha <sha> --data '{"accuracy":0.83,"coverage":0.61}'
python3 tools/log-append.py verify --log run.jsonl

# 3. runner computes the mechanical verdict (pure function; PASS -> PASS-PENDING-AUDIT)
python3 tools/verdict-gen.py --record registry/experiments/<id>.json \
    --log run.jsonl --out registry/verdicts/<id>.json

# 4. analyst renders a read-only report
python3 tools/report-gen.py --verdict registry/verdicts/<id>.json \
    --record registry/experiments/<id>.json --out report.md

# 5. lints (run in CI)
python3 tools/claims-check.py report.md docs/*.md --register registry/assumptions.jsonl
python3 tools/registry-check.py --registry ./registry
```

`verdict-gen` verifies the chain, checks eligibility (record frozen + finals pin the
`frozen_sha`), checks completeness, evaluates the instrument gates, then the single primary
endpoint — with **zero discretion**. A failed instrument gate returns `INSTRUMENT-INVALID`
(a broken ruler cannot grade); a passing primary returns `PASS-PENDING-AUDIT`, never bare
`PASS`.

### Record schema (minimal)

A pre-registration record is a JSON object with:
`id`, `claim`, `primary_endpoint {metric_key, aggregate, comparator, threshold[, margin]}`,
`arms` (>= 2, i.e. a control exists), `instrument_gates[]`, `kill_criteria` (verbatim),
`extrapolation_envelope` (verbatim), `power`, `required_final_keys`. `prereg-freeze` adds
`frozen`, `frozen_sha`, `frozen_at_utc`.

## Cross-cutting disciplines (all domain-neutral)

- **Four-condition validity gate** — `docs/validity-criterion.md`: (1) validated instrument
  with a demonstrated positive control; (2) powered on the *covered* slice before freeze;
  (3) treatment vs a *budget-matched* control; (4) non-degenerate contrast (guard against
  ratio denominators near zero). The designer satisfies it; the analyst checks it.
- **Four-tag epistemic honesty** — `snippets/honesty-guard.md`: every load-bearing claim is
  tagged MEASURED / LIT-BACKED / STIPULATED / EXTRAPOLATION on a marker line (PREMISE /
  DECISION / LOAD-BEARING + colon + inline tag) so `claims-check.py` can see it. Only
  MEASURED / LIT-BACKED / registered-STIPULATED may be load-bearing; a load-bearing
  EXTRAPOLATION is rejected. Assumptions live in an append-only register
  (`registry/assumptions.jsonl`, sequential never-reused ids).
- **Honesty-first scoring** (optional) — `docs/honesty-first-scoring.md` +
  `tools/honesty_score.py`: abstention = 0, correct = +1, wrong = -W (2..5), so a system is
  rewarded for answering only when sure. Ships with the leaderboard-comparability caveat.

## Dependencies & portability

- **Role files:** zero dependencies — plain Markdown + YAML frontmatter.
- **Toolchain:** Python 3 standard library only. No third-party packages, no network.
- **Host coupling:** the only real coupling is a host that loads a per-role system prompt
  (this kit was extracted from a `.claude/agents/`-style convention). Genericise the
  frontmatter for any framework that does the same.
- **Pluggable, not hard deps:** version control (provenance), an issue tracker
  (coordinator state), and a **second-vendor** LLM/agent for the independent audit stage.
  Any compute/infra references in the prompts are illustrative — drop or abstract them.

## Provenance

Extracted and generalised from a research programme's `.claude/agents/` role set. All
project-specific material (domain artifacts, model/vendor names, repo paths, experiment
ids, infra specifics) has been stripped and replaced with clearly-marked placeholders. The
methodology — the separation-of-duties pipeline, the freeze-before-run tooling, the
four-condition validity gate, and the four-tag honesty discipline — is the reusable core.
