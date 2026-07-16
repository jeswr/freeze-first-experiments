"""prereg_config — the single configuration surface for the freeze-integrity kit.

Every constant that used to be hard-coded into the source lives here: repository
layout paths, schema-version strings, the ERR-code namespace, the role /
pseudonym set, the account-lint pattern list, the reuse identity-pin axis names,
the optional required-dependent-variable vector, the budget-signoff threshold,
and the record-status enum. A project adopting this kit edits THIS file (or
imports it and overrides attributes at start-up) and touches nothing else.

Stdlib only. No project-specific references — the defaults below are neutral
EXAMPLES clearly marked as such; swap them for your own.
"""

import re

# ---------------------------------------------------------------- ERR namespace
# Every fail-closed check raises a named code. The prefix below documents the
# namespace; the codes themselves are literal strings in the source (grep-able).
ERR_PREFIX = "ERR_"          # freeze-integrity core codes: ERR_CHAIN, ERR_SCHEMA, ...
CLAIM_ERR_PREFIX = "ERR_CLAIM_"   # epistemic-tag lint codes: ERR_CLAIM_BACKING, ...

# ---------------------------------------------------------------- schema versions
# Rebranded from the original programme namespace to a neutral one. These are
# exact-match sentinels written into records/logs; change them only deliberately.
SV_RECORD_1 = "prereg-record/1"        # baseline pre-registration record
SV_RECORD_2 = "prereg-record/2"        # record + optional results-reuse surface
SV_LOG = "prereg-log/1"                # append-only run-log line
SV_AMEND = "prereg-amend/1"            # amendment / JSON-Patch record
SV_CORPUS = "content-pin/1"            # directory-digest content-pin recipe id
SV_PAUSE = "prereg-pause/1"            # non-fatal freeze-time pause flag
SV_REUSE_RATIFY = "prereg-reuse-ratify/1"   # reuse-ruling ratification record
SV_ARTIFACT = "prereg-artifact/2"      # derived artifact-inventory row

# Which schema file backs each record schema_version (relative to SCHEMA_DIR).
SCHEMA_FILES = {SV_RECORD_1: "record-1.json", SV_RECORD_2: "record-2.json"}
LOG_SCHEMA_FILE = "log-1.json"

# ---------------------------------------------------------------- repo layout
# All paths are relative to the project root passed as --root (default: CWD).
SCHEMA_DIR = "registry/schema"
RECORDS_DIR = "registry/experiments"
LOG_DIR = "results-log"
VERDICTS_DIR = "registry/verdicts"
AUDITS_DIR = "registry/audits"
CORRECTIONS_DIR = "registry/corrections"
AMENDMENTS_DIR = "registry/amendments"
FROZEN_INDEX = "registry/frozen-index.json"
ASSUMPTIONS_FILE = "registry/assumptions.jsonl"
PAUSE_FLAGS_FILE = "registry/pause-flags.jsonl"
DATA_DIR = "data"                       # content-pin base: <DATA_DIR>/<corpus>/
DOCS_GLOB = "docs/**/*.md"              # claims-check corpus for registry-check --claims

# Reuse-module layout (optional module; see prereg_reuse.py).
REUSE_RATIFICATION_FILE = "registry/reuse-ratification.json"
REUSE_PLAN_FILE = "docs/reuse-policy.md"     # the ruling text whose bytes are pinned
LEDGER_FILE = "registry/artifact-ledger.jsonl"

# ---------------------------------------------------------------- roles / identity
# The role roster. Identity-bearing fields must be a stable pseudonym
# "<role>-<n>" drawn from this set. Replace with your own roles.
ROLES = ("operator", "auditor", "coordinator", "reviewer", "analyst")
# Fields anywhere in a record/log that MUST be a pseudonym (never a real name).
IDENTITY_FIELDS = ("operator", "author", "auditor", "frozen_by", "agent")
# A maintainer identity may also be the bare word (or "maintainer-<n>").
MAINTAINER_RE = re.compile(r"^maintainer(-[0-9]+)?$")

PSEUDONYM_RE = re.compile(r"^(?:%s)-[0-9]+$" % "|".join(ROLES))
# claims-check owner set = pseudonym OR "maintainer".
OWNER_RE = re.compile(r"^(?:maintainer|(?:%s)-[0-9]+)$" % "|".join(ROLES))

# ---------------------------------------------------------------- account lint
# Scanned over the exact bytes that enter a hash range. Deliberately blunt:
# false positives are cheap (rewrite the record), false negatives are not.
# Keep only generic person/account shapes; add your own (compiled bytes regex,
# description) tuples for organisation-specific handles.
ACCOUNT_PATTERNS = (
    (re.compile(rb"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "email address"),
    (re.compile(rb"github\.com/[A-Za-z0-9_.-]+"), "account-bearing github URL"),
    # EXAMPLE of a project-specific extension (commented out):
    # (re.compile(rb"acme-corp[/#]"), "account-bearing org reference"),
)

# ---------------------------------------------------------------- raw-metrics rule
# A run-log line's "metrics" block is RAW only; these derived/verdict-adjacent
# keys may never appear at any depth (matched case-insensitively).
FORBIDDEN_METRIC_KEYS = frozenset({
    "p", "p_value", "pvalue", "p_holm", "q_value",
    "effect_size", "cohens_d", "cohen_d", "cohens_h",
    "ci", "ci_low", "ci_high", "ci95", "confidence_interval",
    "tost", "tost_pass", "tost_equivalence_pass",
    "holm", "fdr", "reject", "primary_reject",
    "verdict", "pareto", "hull", "wilson_lb", "wilson_bound",
    "significance", "significant", "z_stat", "t_stat",
})

# ---------------------------------------------------------------- verdict vocab
RULE_VERDICTS = ("PASS", "FAIL", "NULL", "INCONCLUSIVE", "INSTRUMENT-INVALID", "CONSTRUCTION-ANOMALY")
TOOL_VERDICTS = RULE_VERDICTS + ("PASS-PENDING-AUDIT", "INCOMPLETE-DATA", "BUDGET-HALT")

# ---------------------------------------------------------------- record status
RECORD_STATUSES = ("DRAFT", "FROZEN", "RUNNING", "READOUT", "BUDGET-HALT", "CLOSED")
# Statuses that count as "at or past FROZEN" for the drift check.
FROZEN_STATUSES = ("FROZEN", "RUNNING", "READOUT", "BUDGET-HALT", "CLOSED")

# ---------------------------------------------------------------- content pins
# A pre-declared placeholder pin: an input that does not exist at freeze time and
# is completed by amendment before any final-phase run. Any string with this
# prefix is treated as a placeholder (identity-indeterminate, exempt from the
# reproduce-at-freeze check).
PINNED_AT_INPUTS_PREFIX = "PINNED-AT-INPUTS:"

# The content-pin recipe: a precise, self-describing spec of the directory-digest
# algorithm, kept VERBATIM (it is itself a reusable asset) with only the base
# directory parametrised. This exact string is stored in a record's
# pins.corpus_hashes._recipe and re-checked at freeze / on every push.
CORPUS_RECIPE = (
    "%s: digest = sha256 over the UTF-8 concatenation of one line per regular "
    "file under %s/<corpus>/ (recursive; symlinks and directories excluded), "
    "each line '<sha256-of-file-bytes-hex>  <relpath>\\n' with exactly two "
    "spaces, relpath POSIX-style ('/'-separated) relative to %s/<corpus>/, "
    "lines sorted by the UTF-8 byte order of relpath; reference implementation "
    "corpus-pin.py"
) % (SV_CORPUS, DATA_DIR, DATA_DIR)

# ---------------------------------------------------------------- optional freeze plugins
# Constraint 5 (required dependent-variable vector). Empty => the check is a
# no-op. To enforce, set REQUIRED_DEPENDENT_VARS to the DV names that MUST be
# present whenever a record carries a truthy REQUIRED_DV_FLAG field, and add
# that field to your record schema. EXAMPLE:
#   REQUIRED_DEPENDENT_VARS = ("accuracy", "latency_ms", "peak_mem_mb")
#   REQUIRED_DV_FLAG = "benchmark_relevant"
REQUIRED_DEPENDENT_VARS = ()
REQUIRED_DV_FLAG = "required_dv_relevant"

# Constraint 6 (minimum replicates). If a record's design.n_planned carries the
# key REPLICATE_TRIGGER_KEY, at least MIN_REPLICATES seeds must be declared.
# REPLICATE_TRIGGER_KEY=None => no-op. EXAMPLE: ("seeds_per_condition", 5).
REPLICATE_TRIGGER_KEY = None
MIN_REPLICATES = 5

# Constraint (mandatory baselines). When True, design.arms_mandatory_baselines
# must be non-empty at freeze. Off by default (the field is optional).
REQUIRE_MANDATORY_BASELINES = False

# Budget signoff interlock: a record whose budget[BUDGET_CAP_FIELD] exceeds this
# threshold must carry budget[BUDGET_SIGNOFF_FIELD]. Set to None to disable.
BUDGET_CAP_FIELD = "usd_cap"
BUDGET_SIGNOFF_FIELD = "maintainer_signoff"
BUDGET_SIGNOFF_THRESHOLD = 900

# ---------------------------------------------------------------- assumption lint
# The epistemic-tag vocabulary (generic; keep). A load-bearing EXTRAPOLATION is
# always a violation.
CLAIM_TAGS = ("MEASURED", "LIT-BACKED", "STIPULATED", "EXTRAPOLATION")
# The assumption-id grammar (an EXAMPLE convention: ASM-0001). Configurable.
ASSUMPTION_ID_RE = re.compile(r"^ASM-\d{4}$")
ASSUMPTION_CITE_RE = re.compile(r"\bASM-\d{4}\b")

# ---------------------------------------------------------------- reuse module
# The reuse machinery is an OPTIONAL, heavy anti-double-counting block. When
# False, prereg-freeze skips both the reuse-block checks and the collision
# refusal. The identity axes below name the pin fields the reuse machinery uses
# to decide whether two logged rows are the same experiment cell.
REUSE_ENABLED = True
# Map-valued identity axes (name -> pin). ALL must prove identical for two rows
# to be classed "identical". Generalise/rename per project.
REUSE_MAP_AXES = ("corpus_hashes", "model_revisions")
# The primary map axis: at consumption time at least one shared name here must
# prove identity real-vs-real (identity must be affirmed, not merely
# un-contradicted). Must be one of REUSE_MAP_AXES, or None to disable that rule.
REUSE_PRIMARY_MAP_AXIS = "corpus_hashes"
# Scalar identity axes (single pin value). Compared, but a shared scalar alone
# never proves cell identity (e.g. an encoder every record pins).
REUSE_SCALAR_AXES = ("encoder_hash",)
# The factorial-grid factor names used for cell collision detection.
GRID_ARM_FACTOR = "arm"                # the primary experimental factor
GRID_RUNG_FACTOR = "rung"              # the secondary (e.g. scale) factor
GRID_SCALE_LEVELS_FIELD = "scale_rungs"    # design field listing rung levels
# Config keys that identify a cell (display order in reuse-check).
CELL_KEYS = ("arm", "rung", "seed")
# Metric fields whose length gives a row's item count (first match wins); empty
# => fall back to the first per-item list-valued metric.
ROW_COUNT_FIELDS = ()
