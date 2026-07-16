# schemas — freeze-first experiment records

A reusable **research-integrity data model**: four JSON Schema (draft 2020-12)
documents that let any empirical or computational study keep a machine-checkable,
tamper-evident record of an experiment's full lifecycle — *pre-register, freeze
by content hash, log immutably with a verifiable chain, and reuse or amend only
through explicit, auditable records.*

The schemas are **domain-agnostic** (nothing about any particular research
programme) and have **zero runtime dependencies**.

## Files

| File | What it is |
| --- | --- |
| `exp-reg-1.json` | Pre-registration record: hypotheses, design, pinned analysis script + declared outputs, endpoints with pre-declared tests/gates, verbatim kill criterion, budget, status/freeze lifecycle. |
| `exp-reg-2.json` | `exp-reg/1` **plus** the cross-experiment result-reuse surface (`reused_from`, `reuse_overrides`, `pins.artifact_hashes`). |
| `exp-log-1.json` | One line of an append-only, hash-chained run log; links to the frozen prereg by hash; records config/metrics/cost/exit and auditable events. |
| `exp-amend-1.json` | Amendment record: JSON-Patch overlay applied onto a frozen prereg in `seq` order, never mutating the frozen file. |
| `SPEC.md` | The full contract — every cross-field rule the schema titles used to describe (freeze semantics, retry supersession, rows/sidecar externalization, reuse discipline, amendment overlay). Read this. |
| `expreg.py` | Stdlib-only reference validator + integrity CLI. |
| `examples/` | Valid example records (a neutral cache-policy A/B), a hash-chained log, a rows sidecar, and the generator that builds them. |
| `CHANGELOG.md` | De-branding history relative to the original internal schemas. |

## Quick start

```bash
# Validate a record (schema auto-selected from its schema_version):
python3 expreg.py validate examples/reg-2-example.json
python3 expreg.py validate examples/log-example.jsonl      # .jsonl: line by line

# Compute a record's reference freeze hash (goes in frozen_sha256):
python3 expreg.py freeze-hash examples/reg-1-example.json

# Verify a log's append-only hash chain:
python3 expreg.py verify-chain examples/log-example.jsonl

# Re-verify (fail-closed) the sha256 of a run's rows/sidecar artifacts:
python3 expreg.py verify-artifacts examples/log-example.jsonl

# Print a line's row-identity hash (used by supersedes / reuse.row_hashes):
python3 expreg.py row-hash examples/log-example.jsonl --seq 2

# Validate every bundled example + verify the example chain:
python3 expreg.py selfcheck

# Regenerate the examples with consistent hashes:
python3 examples/_build_examples.py
```

`expreg.py` needs **only the Python standard library** (`json`, `hashlib`, `re`,
`argparse`, `pathlib`). It contains a compact validator implementing exactly the
draft-2020-12 keyword subset these schemas use. If you prefer a full validator,
any draft-2020-12 library works too — e.g.:

```python
import json, jsonschema           # pip install jsonschema  (optional)
schema = json.load(open("exp-reg-2.json"))
jsonschema.Draft202012Validator(schema).validate(json.load(open("rec.json")))
```

## How to adopt

1. Write a pre-registration as `exp-reg/1` (or `exp-reg/2` if you'll reuse other
   experiments' results). Pin your analysis script, corpus, and models by
   sha256. Fill `endpoints`, `verdict_rules`, `kill_criterion_verbatim`, budget.
2. **Freeze** it: compute `freeze-hash`, store it in `frozen_sha256`, set
   `status: FROZEN`. Treat the file as immutable thereafter.
3. Append run rows to `results-log/<id>.jsonl`, each pinning `prereg_hash` and
   chaining via `prev_sha256`. Keep `metrics` raw; externalize per-item rows via
   a `role:'rows'` artifact when they are large.
4. Need to change a frozen prereg? Write an `exp-amend/1` record — never edit the
   frozen file.
5. Build the cross-field enforcement your study needs on top of the mechanical
   checks in `expreg.py`, following **SPEC.md → "What the schemas do not check"**.

## Design notes

- `additionalProperties: false` is set everywhere and is **load-bearing** for the
  tamper-evidence guarantee — do not relax it.
- Actor fields (`runner`, `frozen_by`, `maintainer_signoff.by`, `author`) are
  free-form strings so no team's role names are baked in; tighten them with a
  pattern in your own copy if you want a controlled vocabulary (see SPEC.md →
  "Actor identities").
- Scaling / extrapolation fields are optional; include them only for studies that
  vary a size/scale dimension.
