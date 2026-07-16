"""config — the domain-neutral knobs for the grading + provenance kit.

Nothing in here changes the ALGORITHMS. It only renames the vocabulary and the
paths so the same fail-closed grading spine can wrap any domain's experiments.
The four tools (log_append, verdict_gen, report_gen, audit_status) and the
shared module (grading_common) read every domain-shaped value from this file.

To rebrand a deployment, edit the constants below (and, when you change ROLES,
the matching role patterns embedded in the JSON schemas under schema/ — they
are noted there).
"""

import re

# --------------------------------------------------------------- error codes
# Every fail-closed refusal carries a named code beginning with this prefix,
# e.g. "ERR_GRADE_CHAIN". grading_common.errc(suffix) builds them from here, so
# changing this constant rebrands every code the tools emit.
ERR_PREFIX = "ERR_GRADE"

# --------------------------------------------------------------- identities
# In-record identities are stable PSEUDONYMS of the form <role>-<n>
# (e.g. "runner-1"). Anything else in an identity field is refused, so a raw
# account name / email / handle can never enter the tamper-evident bytes.
#
# NOTE: the JSON schemas embed this same role list in their `pattern` strings
# (grep the schema/ files for "runner|auditor"); keep the two in sync.
ROLES = ("runner", "auditor", "reviewer", "coordinator", "writer")
PSEUDONYM_RE = re.compile(r"^(?:%s)-[0-9]+$" % "|".join(ROLES))

# Roles that may sign a budget / design-freeze off (adds an out-of-band role).
SIGNOFF_ROLES = ROLES + ("maintainer",)

# Record fields that must hold a pseudonym wherever they appear at any depth.
IDENTITY_FIELDS = ("runner", "author", "auditor", "frozen_by", "agent")

# --------------------------------------------------------------- PII denylist
# Scanned over the exact bytes that enter the hash chain. Deliberately blunt: a
# false positive just means "rewrite the record"; a false negative bakes an
# identity into an immutable log. The default set is generic (email + an
# account-bearing GitHub URL). Append your own org/handle literals as
# (compiled-bytes-pattern, human-label) tuples to harden a specific deployment.
PII_PATTERNS = [
    (re.compile(rb"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "email address"),
    (re.compile(rb"github\.com/[A-Za-z0-9_.-]+"), "account-bearing github URL"),
]

# --------------------------------------------------------------- pins
# The frozen record pins its inputs by content. `named_pins` is a generic
# {name -> hex-digest | placeholder} map — one open map in place of any set of
# per-domain input-pin fields (dataset / model / tooling digests, etc.);
# `analysis_script` pins the grader's analysis code by sha256. A pin value
# PROVES identity iff it is a bare 40- or 64-char
# lowercase hex digest; anything else (notably a placeholder) is deferred.
NAMED_PINS_FIELD = "named_pins"
PIN_VALUE_RE = re.compile(r"^([0-9a-f]{40}|[0-9a-f]{64})$")

# A pre-declared input that does not exist at freeze time is written as this
# placeholder and filled by a later ops amendment before any final-phase run.
PINNED_AT_INPUTS_PREFIX = "PINNED-AT-INPUTS:"

# --------------------------------------------------------------- directory layout
# All paths are tuples joined under the working ROOT at runtime (os.path.join).
EXPERIMENTS_DIR = ("registry", "experiments")     # frozen records: <id>.json
FROZEN_INDEX = ("registry", "frozen-index.json")  # {id -> frozen_sha256}
FREEZE_SIGNOFF = ("registry", "freeze-signoff.json")  # {"frozen_records": {id: ...}}
AMENDMENTS_DIR = ("registry", "amendments")       # <id>/<seq>-<slug>.json
VERDICTS_DIR = ("registry", "verdicts")           # <id>.json
AUDITS_DIR = ("registry", "audits")               # <id>/*.json
RESULTS_LOG_DIR = ("results-log",)                # <id>.jsonl
REPORTS_AUTO_DIR = ("reports", "auto")            # <id>/analysis-output.json, verdict-<id>.md
AUDIT_LEDGER = ("registry", "audit-status.jsonl")

# --------------------------------------------------------------- schemas
# Shipped as package data next to the code (resolved relative to this module),
# so the schema location is decoupled from the working data ROOT.
SCHEMA_DIR = "schema"
LOG_SCHEMA = "grade-log-1.json"
AMEND_SCHEMA = "grade-amend-1.json"
REG_SCHEMA = "grade-reg-1.json"
LOG_SCHEMA_VERSION = "grade-log/1"
AMEND_SCHEMA_VERSION = "grade-amend/1"
REG_SCHEMA_VERSION = "grade-reg/1"
# schema_version -> schema filename (single reg schema in this release).
REG_SCHEMA_FILES = {REG_SCHEMA_VERSION: REG_SCHEMA}

# --------------------------------------------------------------- analysis subprocess
# Prefix the pinned-analysis subprocess with `nice` when the binary is present
# (POSIX). Set False to always run at normal priority (portable / Windows).
NICE_ANALYSIS = True
NICE_ARGS = ("nice", "-n", "10")
