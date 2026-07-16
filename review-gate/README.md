# review-gate

A cross-model **review gate**: a non-interactive harness that sends a
self-contained design/interpretation/code brief to an **independent reviewer LLM
from a different vendor than the author**, in a **hard-isolated, read-only,
ephemeral session** (no shared memory, context, or config), and captures the raw
findings as auditable artifacts **before any commit or spend**.

Two things ship here:

1. **A ~130-line pure-bash isolation wrapper** (`run-review.sh`) around a
   second-vendor model CLI.
2. **The discipline** around it (`METHODOLOGY.md`): every substantive frozen
   artifact gets an adversarially-independent second-model review; findings are
   advisory and adjudicated (never auto-applied); reviewer citations are
   confidence-flagged and verified; and the review must not inherit the author's
   context.

Read `METHODOLOGY.md` first — the tool is the easy part.

## Files

| File | What it is |
|---|---|
| `run-review.sh` | Canonical **isolated reviewer**. Fresh ephemeral home per call, read-only sandbox, max reasoning effort, raw outputs captured. Default mode = `--json` + last-message capture into an out-dir; `--freeform` mode = plain-stdout prose in an empty out-of-repo sandbox. |
| `run-warm.sh` | The deliberate **counter-example**: a persistent warm-context lane for **non-review** overflow work. **Forbidden for reviews/audits** — a reviewer must never inherit context. Shipped to document the boundary in code. |
| `METHODOLOGY.md` | The discipline as prose: when to gate, why a different model family, advisory/adjudicated findings, citation verification, raw-artifact capture, the neutral-framing rule, and the portable isolation contract. |
| `templates/reviewer-framing.md` | The REVIEWER-FRAMING block to paste atop every brief. |
| `templates/self-contained-packet.md` | A domain-free brief skeleton (self-contained packet) with the neutral-framing lint baked in. |
| `templates/example-brief.md` | A worked, correctly-framed example brief (code-patch review). |

## Requirements

The **wrapper** is stdlib-only: `bash` + coreutils (`mktemp`, `cp`, `chmod`,
`mkdir`, `trap`, `dirname`). No language runtime of its own.

The **subsystem** is inherently not self-contained: it requires an external
**second-vendor reviewer LLM reachable non-interactively via a CLI**, plus that
vendor's auth and network egress at call time. The reference adapter uses the
**OpenAI Codex CLI** pulled per-call with `npx` (which adds Node.js/npm as a
transitive dependency). Treat the specific CLI/model as **pluggable**, not a hard
dependency — see "Using a different reviewer vendor" below.

Declared dependency, generically: *bash, coreutils, and one non-interactive
second-vendor LLM CLI + its auth.*

## Configuration (env vars, with defaults)

| Var | Default | Meaning |
|---|---|---|
| `REVIEWER_MODEL` | *(required)* | Reviewer model id — pick a **different family than the author**. |
| `REVIEWER_EFFORT` | `xhigh` | Reasoning effort; max it for reviews. |
| `REVIEWER_CLI_PKG` | `@openai/codex` | Reviewer CLI package/command. **Pin a version** (e.g. `@openai/codex@X.Y.Z`) for reproducibility. |
| `REVIEWER_AUTH_FILE` | `$HOME/.codex/auth.json` | Operator's reviewer-auth file, copied into the isolated home. |
| `REVIEWER_CONFIG_FILE` | `$HOME/.codex/config.toml` | Optional reviewer config, copied in if present. |
| `REPO_ROOT` | `$PWD` | Read-only context root the brief may reference (schema mode). |
| `REVIEW_HOME_BASE` | `$HOME/.review-gate-homes` | Where ephemeral homes are minted. |

## Usage

```bash
# 1. Write a self-contained brief (start from the templates).
#    Paste templates/reviewer-framing.md atop templates/self-contained-packet.md,
#    fill in the placeholders, and quote your accept/kill criteria VERBATIM.

# 2. Point the harness at your reviewer model + auth, then run.

# Schema/JSON capture (default): raw findings land in ./out/
REVIEWER_MODEL="<your-reviewer-model-id>" \
REVIEWER_CLI_PKG="@openai/codex@X.Y.Z" \
  ./run-review.sh my-brief.md ./out
# -> ./out/last-message.json  (final reviewer message)
#    ./out/events.jsonl       (full event log)
#    ./out/stderr.log

# Freeform prose review into a single file:
REVIEWER_MODEL="<your-reviewer-model-id>" \
  ./run-review.sh --freeform my-brief.md ./review.md
# -> ./review.md  (+ ./review.md.err)
```

Then **adjudicate**: read the raw findings, verify each citation at its source,
decide adopt/reject/defer per finding with recorded reasoning, and only then
commit or spend. See `METHODOLOGY.md` §Adjudication.

## Using a different reviewer vendor

Everything vendor-specific is confined to the `reviewer_exec()` function at the
top of `run-review.sh`. To drop in a different second-vendor CLI, replace that
one function and preserve the **behaviour** (not the flag spellings):

- read-only sandbox, no repo write;
- no network web-search;
- no memory / session / rollout carryover;
- ignore the operator's own user config;
- brief on stdin; raw outputs to the given target; foreground; propagate exit code.

The six invariants above are the portable contract (`METHODOLOGY.md` §The
portable isolation contract); the reference `reviewer_exec()` spells them with
OpenAI Codex CLI flags, documented inline against their intent.

## The one hard rule

**Reviews and audits use `run-review.sh` (isolated, ephemeral, no carryover).
Only non-review overflow work may use `run-warm.sh` (warm, persistent context).**
Context carryover is disqualifying for a review — the absence of it is what makes
the second opinion independent.
