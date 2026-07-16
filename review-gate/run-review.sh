#!/usr/bin/env bash
# run-review.sh -- cross-model REVIEW GATE.
#
# Sends a fully self-contained brief to an INDEPENDENT reviewer LLM (ideally a
# DIFFERENT model family than whoever authored the work) in a hard-isolated,
# read-only, ephemeral session, and captures the raw findings as auditable
# artifacts BEFORE any commit or spend. See METHODOLOGY.md for the discipline.
#
# Two output modes:
#   (default)     schema/JSON capture -- writes last-message.json (final
#                 reviewer message) + events.jsonl (full event log) + stderr.log
#                 into <out-dir>. The reviewer may read the repo (read-only) for
#                 context the brief references.
#   --freeform    plain-stdout prose review -- writes the review to <out-file>
#                 (+ <out-file>.err for stderr). The reviewer runs in an EMPTY,
#                 out-of-repo sandbox (nothing to read but the brief on stdin).
#
# PORTABLE ISOLATION CONTRACT (vendor-independent invariants; see METHODOLOGY.md):
#   1. fresh per-invocation reviewer HOME (mktemp) + EXIT-trap `rm -rf`
#   2. copy ONLY auth/config into it, chmod 600, never echo or commit secrets
#   3. read-only sandbox; no repo write; no network web-search; no memory /
#      session / rollout carryover; ignore the operator's own user config
#   4. brief fed on stdin as a fully self-contained packet
#   5. raw outputs (final message + event log + stderr) written verbatim, for audit
#   6. foreground / blocking; exit code == reviewer exit code
#
# EVERYTHING vendor-specific lives in reviewer_exec() below. To use a different
# second-vendor reviewer CLI, replace that ONE function; the isolation logic
# does not change. The default reviewer_exec() targets the OpenAI Codex CLI
# (`codex exec`) pulled per-call with npx -- its flag SPELLINGS are Codex-
# specific, but each maps to a portable INTENT documented inline.
#
# Usage:
#   run-review.sh <brief-file> <out-dir>              # schema/JSON capture
#   run-review.sh --freeform <brief-file> <out-file>  # plain-stdout prose
#
# Config (all overridable via env; see the block below for defaults):
#   REVIEWER_MODEL         reviewer model id (REQUIRED; a different family than the author)
#   REVIEWER_EFFORT        reasoning effort (default: xhigh -- max for reviews)
#   REVIEWER_CLI_PKG       reviewer CLI package/command (pin a version for reproducibility)
#   REVIEWER_AUTH_FILE     operator's reviewer-auth file to copy into the isolated home
#   REVIEWER_CONFIG_FILE   optional reviewer config file to copy in
#   REPO_ROOT              read-only context root for schema mode (default: $PWD)
#   REVIEW_HOME_BASE       where ephemeral homes are minted (default: $HOME/.review-gate-homes)
set -u

# ======================================================================
# reviewer_exec -- THE VENDOR ADAPTER. Reference: OpenAI Codex CLI.
# ----------------------------------------------------------------------
# Replace the body to use a different second-vendor reviewer CLI. Preserve the
# behaviour, not the flags: read-only sandbox, NO web-search, NO memory/session/
# rollout carryover, ignore the operator's user config, brief on stdin, raw
# outputs to the given target, foreground, propagate the exit code.
#
#   $1 iso_home  fresh ephemeral reviewer HOME (auth/config already inside it)
#   $2 sandbox   read-only cwd for the reviewer
#   $3 mode      "schema" (capture last-message.json + events.jsonl) | "freeform"
#   $4 target    <out-dir> for schema mode, <out-file> for freeform mode
#   stdin        the self-contained brief
#
# The flag SPELLINGS here are OpenAI-Codex-CLI-specific; the INTENT is portable:
#   -s read-only ..................... invariant 3 (no repo write)
#   --disable standalone_web_search .. invariant 3 (no network web-search)
#   --disable memories ............... invariant 3 (no memory carryover)
#   --ephemeral ...................... invariant 3 (no session/rollout persistence)
#   --ignore-user-config ............. invariant 3 (do not inherit operator config)
#   --skip-git-repo-check ............ run cleanly outside a git repo (freeform)
#   -m / -c model_reasoning_effort ... model + effort selection
#   CODEX_HOME=$iso_home ............. points the CLI at the isolated home
# ======================================================================
reviewer_exec() {
  local iso_home="$1" sandbox="$2" mode="$3" target="$4"
  if [[ "$mode" == "schema" ]]; then
    CODEX_HOME="$iso_home" npx -y "$REVIEWER_CLI_PKG" exec \
      -m "$REVIEWER_MODEL" \
      -c model_reasoning_effort="$REVIEWER_EFFORT" \
      -s read-only \
      --ignore-user-config \
      --skip-git-repo-check \
      --ephemeral \
      --disable memories \
      --disable standalone_web_search \
      -C "$sandbox" \
      --color never \
      --json \
      -o "$target/last-message.json" \
      - \
      > "$target/events.jsonl" 2> "$target/stderr.log"
  else
    CODEX_HOME="$iso_home" npx -y "$REVIEWER_CLI_PKG" exec \
      -m "$REVIEWER_MODEL" \
      -c model_reasoning_effort="$REVIEWER_EFFORT" \
      -s read-only \
      --ignore-user-config \
      --skip-git-repo-check \
      --ephemeral \
      --disable memories \
      --disable standalone_web_search \
      -C "$sandbox" \
      --color never \
      - \
      > "$target" 2> "$target.err"
  fi
}

# ---- arg parse ----
MODE="schema"
if [[ "${1:-}" == "--freeform" ]]; then MODE="freeform"; shift; fi
BRIEF="${1:-}"; OUT="${2:-}"
if [[ -z "$BRIEF" || -z "$OUT" ]]; then
  echo "usage: $0 [--freeform] <brief-file> <out-dir|out-file>" >&2; exit 2
fi
[[ -f "$BRIEF" ]] || { echo "ERR: brief not found: $BRIEF" >&2; exit 2; }

# ---- configuration (all overridable via env) ----
REVIEWER_MODEL="${REVIEWER_MODEL:-}"                       # e.g. an OpenAI Codex model id
REVIEWER_EFFORT="${REVIEWER_EFFORT:-xhigh}"               # reviews use max reasoning effort
REVIEWER_CLI_PKG="${REVIEWER_CLI_PKG:-@openai/codex}"     # pin a version for reproducibility, e.g. @openai/codex@X.Y.Z
REVIEWER_AUTH_FILE="${REVIEWER_AUTH_FILE:-$HOME/.codex/auth.json}"
REVIEWER_CONFIG_FILE="${REVIEWER_CONFIG_FILE:-$HOME/.codex/config.toml}"
REPO_ROOT="${REPO_ROOT:-$PWD}"                            # read-only context root (schema mode)
HOME_BASE="${REVIEW_HOME_BASE:-$HOME/.review-gate-homes}"

if [[ -z "$REVIEWER_MODEL" ]]; then
  echo "ERR: set REVIEWER_MODEL to your reviewer model id (choose a DIFFERENT model family than the author)." >&2
  exit 3
fi
if [[ ! -f "$REVIEWER_AUTH_FILE" ]]; then
  echo "ERR: reviewer auth file not found: $REVIEWER_AUTH_FILE (set REVIEWER_AUTH_FILE)" >&2
  exit 3
fi

# ---- invariant 1: fresh, ephemeral reviewer HOME, cleaned on exit ----
mkdir -p "$HOME_BASE"
ISO_HOME="$(mktemp -d "$HOME_BASE/home.XXXXXX")"
WORKDIR=""
cleanup() { rm -rf "$ISO_HOME" ${WORKDIR:+"$WORKDIR"} 2>/dev/null; }
trap cleanup EXIT

# ---- invariant 2: carry ONLY auth/config; chmod 600; never printed ----
# NOTE: the destination filenames below (auth.json / config.toml) are what the
# reference Codex CLI expects inside CODEX_HOME. A different reviewer vendor may
# expect different names -- adjust here and in reviewer_exec() together.
cp "$REVIEWER_AUTH_FILE" "$ISO_HOME/auth.json"
chmod 600 "$ISO_HOME/auth.json"
if [[ -f "$REVIEWER_CONFIG_FILE" ]]; then
  cp "$REVIEWER_CONFIG_FILE" "$ISO_HOME/config.toml"
  chmod 600 "$ISO_HOME/config.toml"
fi

# ---- pick sandbox root + output target per mode ----
if [[ "$MODE" == "schema" ]]; then
  OUT_DIR="$OUT"; mkdir -p "$OUT_DIR"
  SANDBOX_ROOT="$REPO_ROOT"          # read-only context the brief may reference
else
  OUT_FILE="$OUT"; mkdir -p "$(dirname "$OUT_FILE")"
  WORKDIR="$(mktemp -d "$HOME_BASE/workdir.XXXXXX")"   # empty, out-of-repo sandbox
  SANDBOX_ROOT="$WORKDIR"
fi

echo "run-review: mode=$MODE model=$REVIEWER_MODEL effort=$REVIEWER_EFFORT cli=$REVIEWER_CLI_PKG home(ephemeral)=$ISO_HOME sandbox=$SANDBOX_ROOT" >&2

# ---- invariant 4+5+6: brief on stdin, raw outputs captured, foreground ----
reviewer_exec "$ISO_HOME" "$SANDBOX_ROOT" "$MODE" "$OUT" < "$BRIEF"
RC=$?
echo "run-review: exit=$RC (ephemeral home $ISO_HOME removed on exit)" >&2
exit $RC
