#!/usr/bin/env bash
# run-warm.sh -- context-CACHING (warm/persistent-context) runner for OVERFLOW
# design/analysis/interpretation work.
#
# ####################################################################
# # THE ONE HARD RULE OF THIS SUBSYSTEM:                             #
# #   REVIEWS AND AUDITS MUST NEVER USE THIS SCRIPT.                 #
# #   Use run-review.sh (fresh, ephemeral, no context carryover).   #
# #                                                                  #
# # An independent reviewer must NOT inherit the author's context --  #
# # that is the entire point of the gate. This warm lane deliberately #
# # KEEPS context across calls, so it is disqualifying for any        #
# # independence-critical task. It exists ONLY to save cost/latency  #
# # on NON-review overflow work where carryover is a feature.        #
# ####################################################################
#
# This is the deliberate COUNTER-EXAMPLE to run-review.sh, shipped so the
# distinction is documented in code. Why it exists at all:
#   - run-review.sh uses a throwaway HOME per call + no session persistence, so
#     every call re-reads its whole context from scratch (that isolation is the
#     point of a review -- but it costs tokens/time).
#   - This runner keeps a PERSISTENT per-topic HOME so auth/config stay warm and
#     the vendor's automatic prompt cache stays warm across calls on one topic,
#     cutting cost/latency on batched, related, NON-review questions.
# Batch related questions onto ONE topic key; start a --fresh topic only when the
# subject changes.
#
# Still safe by construction on secrets + write: auth copied in chmod 600 and
# never printed/committed; read-only sandbox. It just does NOT isolate context.
#
# Usage: run-warm.sh <topic-key> <brief-file> <out-dir> [--fresh]
#   <topic-key>  stable slug for the conversation to reuse (e.g. "design-thread-a")
#   --fresh      start a NEW conversation for this topic (ignore any prior session)
#
# Config (env, same names/defaults as run-review.sh where they overlap):
#   REVIEWER_MODEL, REVIEWER_EFFORT, REVIEWER_CLI_PKG,
#   REVIEWER_AUTH_FILE, REVIEWER_CONFIG_FILE, REPO_ROOT,
#   WARM_HOME_BASE  (default: $HOME/.warm-lane-homes)
set -u

KEY="${1:-}"; BRIEF="${2:-}"; OUT_DIR="${3:-}"; FRESH="${4:-}"
if [[ -z "$KEY" || -z "$BRIEF" || -z "$OUT_DIR" ]]; then
  echo "usage: $0 <topic-key> <brief-file> <out-dir> [--fresh]" >&2; exit 2
fi
[[ -f "$BRIEF" ]] || { echo "ERR: brief not found: $BRIEF" >&2; exit 2; }
mkdir -p "$OUT_DIR"

MODEL="${REVIEWER_MODEL:-}"
EFFORT="${REVIEWER_EFFORT:-xhigh}"
CLI_PKG="${REVIEWER_CLI_PKG:-@openai/codex}"
AUTH_FILE="${REVIEWER_AUTH_FILE:-$HOME/.codex/auth.json}"
CONFIG_FILE="${REVIEWER_CONFIG_FILE:-$HOME/.codex/config.toml}"
REPO="${REPO_ROOT:-$PWD}"
BASE="${WARM_HOME_BASE:-$HOME/.warm-lane-homes}"

[[ -n "$MODEL" ]] || { echo "ERR: set REVIEWER_MODEL to your model id" >&2; exit 3; }
[[ -f "$AUTH_FILE" ]] || { echo "ERR: auth file missing: $AUTH_FILE" >&2; exit 3; }

# PERSISTENT per-topic HOME (NOT cleaned up -- that is the point of the warm lane).
HOME_DIR="$BASE/topic.$KEY"
[[ "$FRESH" == "--fresh" ]] && rm -rf "$HOME_DIR" 2>/dev/null
mkdir -p "$HOME_DIR"
cp "$AUTH_FILE" "$HOME_DIR/auth.json"; chmod 600 "$HOME_DIR/auth.json"
[[ -f "$CONFIG_FILE" ]] && { cp "$CONFIG_FILE" "$HOME_DIR/config.toml"; chmod 600 "$HOME_DIR/config.toml"; }

# NOTE: some CLIs reject -s/-m/-c flags after an `exec resume` subcommand, so an
# explicit session-RESUME can be unavailable; the vendor's automatic prompt cache
# over the shared prefix + the persistent home still keeps things warm across
# calls. Always plain `exec` here; the persistent home carries the warmth.
echo "run-warm: topic=$KEY persistent-home=$HOME_DIR model=$MODEL effort=$EFFORT (NOT for reviews/audits)" >&2

# ---- vendor adapter (reference: OpenAI Codex CLI). NOTE: NO --ephemeral and NO
#      --disable memories here on purpose -- warmth is the goal. Still read-only
#      + no web-search. Swap this block to use a different vendor CLI. ----
CODEX_HOME="$HOME_DIR" npx -y "$CLI_PKG" exec \
  -m "$MODEL" \
  -c model_reasoning_effort="$EFFORT" \
  -s read-only \
  --skip-git-repo-check \
  --disable standalone_web_search \
  -C "$REPO" \
  --color never \
  --json \
  -o "$OUT_DIR/last-message.json" \
  - < "$BRIEF" \
  > "$OUT_DIR/events.jsonl" 2> "$OUT_DIR/stderr.log"
RC=$?
echo "run-warm: exit=$RC (home persisted at $HOME_DIR for the next warm call)" >&2
exit $RC
