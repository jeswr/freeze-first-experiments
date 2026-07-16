"""prereg_core — domain-agnostic primitives for pre-registration integrity.

A stdlib-only, fail-closed toolkit: you cannot silently mutate a frozen
pre-registration, and you cannot silently earn a conclusion you did not
pre-register. Every check raises a named ERR_* code (see prereg_config);
there are no silent fallbacks.

What lives here (all research-domain-independent):
  * Canonical JSON + content hashing + a DRAFT->FROZEN freeze hash that makes a
    record tamper-evident (canonical_dumps / frozen_hash / write_canonical_json).
  * A Merkle-style hash-chained append-only JSONL log (read_log / log_tail_sha256).
  * A self-contained minimal JSON-Schema validator that FAILS CLOSED on any
    unsupported keyword (validate_schema).
  * Content pins: a recursive directory-digest recipe for pinning datasets
    (corpus_hash), and per-file sha256 helpers.
  * A closed, arithmetic-free verdict-expression grammar evaluated as a pure
    function (resolve_pointer / eval_expr / collect_metric_pointers).
  * An RFC-6902 patch overlay for amendments as a pure function (json_patch_apply).
  * Discipline lints: account/PII strings over hashed byte ranges
    (account_lint / require_no_account_strings), pseudonymity of identity fields
    (check_identity_fields / require_pseudonym), a raw-metrics-only rule
    (find_forbidden_metric_keys), and a Wilson-lower-bound decidability check
    (wilson_lower_bound / check_wilson_gate).

Canonicalisation note ("RFC-8785-ish"): UTF-8, sorted keys, no insignificant
whitespace, ensure_ascii=False, NaN/Infinity forbidden. Python's float repr is
used for non-integer numbers; full RFC 8785 ECMAScript number formatting is NOT
implemented — keep record numbers to integers and short decimals, where the two
coincide.

Chain-byte convention: the hashed unit is the full line INCLUDING its
terminating newline (the exact byte range the line occupies). Genesis
prev_sha256 = 64 zeros.
"""

import copy
import hashlib
import json
import os
import re

import prereg_config as cfg

GENESIS = "0" * 64
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
_REV_PIN_RE = re.compile(r"@([0-9a-f]{40}|[0-9a-f]{64})$")

# Re-exported config values used across the kit.
CORPUS_RECIPE = cfg.CORPUS_RECIPE
PINNED_AT_INPUTS_PREFIX = cfg.PINNED_AT_INPUTS_PREFIX


class PreregError(Exception):
    """Fail-closed error with a named ERR_* code."""

    def __init__(self, code, msg):
        self.code = code
        super().__init__("%s: %s" % (code, msg))


# ---------------------------------------------------------------- canonical JSON

def canonical_dumps(obj):
    """Canonical JSON string: sorted keys, no whitespace, UTF-8-ready."""
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def canonical_bytes(obj):
    return canonical_dumps(obj).encode("utf-8")


def sha256_hex(data):
    return hashlib.sha256(data).hexdigest()


def canonical_sha256(obj):
    return sha256_hex(canonical_bytes(obj))


def frozen_hash(record):
    """sha256 over canonical bytes with `status` + `frozen_sha256` excluded.

    Excluding those two fields is what lets a DRAFT become FROZEN (flipping
    `status` and stamping the hash) without changing the hashed portion. Any
    later byte change to the hashed portion is detected as drift.
    """
    stripped = {k: v for k, v in record.items() if k not in ("status", "frozen_sha256")}
    return canonical_sha256(stripped)


def write_canonical_json(path, obj):
    """Committed-file convention: canonical JSON, newline-terminated."""
    with open(path, "w", encoding="utf-8") as f:
        f.write(canonical_dumps(obj) + "\n")


def _file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- content pins

def corpus_hash(root, corpus):
    """Directory-digest pin for <DATA_DIR>/<corpus>/ under repo root.

    Raises PreregError(ERR_CORPUS_PIN) when the corpus directory is missing or
    empty — a pin over nothing is meaningless and fails closed.
    """
    base = os.path.join(root, cfg.DATA_DIR, corpus)
    if not os.path.isdir(base):
        raise PreregError("ERR_CORPUS_PIN", "corpus directory %s/%s/ does not exist" % (cfg.DATA_DIR, corpus))
    lines = []
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames.sort()
        for name in filenames:
            full = os.path.join(dirpath, name)
            if os.path.islink(full) or not os.path.isfile(full):
                continue
            h = hashlib.sha256()
            with open(full, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            rel = os.path.relpath(full, base).replace(os.sep, "/")
            lines.append((rel.encode("utf-8"), h.hexdigest()))
    if not lines:
        raise PreregError("ERR_CORPUS_PIN", "corpus directory %s/%s/ contains no regular files" % (cfg.DATA_DIR, corpus))
    lines.sort(key=lambda t: t[0])
    payload = b"".join(digest.encode("ascii") + b"  " + rel + b"\n" for rel, digest in lines)
    return hashlib.sha256(payload).hexdigest()


def is_real_pin(value):
    """A pin value that PROVES identity: bare 40/64-hex, or <name>@<40/64-hex>.

    Placeholders (PINNED-AT-INPUTS:* and anything else) are indeterminate —
    fail-closed for identity comparisons.
    """
    if not isinstance(value, str):
        return False
    return bool(SHA256_RE.match(value) or _HEX40_RE.match(value) or _REV_PIN_RE.search(value))


# ---------------------------------------------------------------- account / PII lint

def account_lint(data):
    """Return [(pattern-description, matched-text), ...] found in `data` bytes."""
    findings = []
    for pattern, desc in cfg.ACCOUNT_PATTERNS:
        m = pattern.search(data)
        if m:
            findings.append((desc, m.group(0).decode("utf-8", "replace")))
    return findings


def require_no_account_strings(data, where):
    findings = account_lint(data)
    if findings:
        detail = "; ".join("%s (%r)" % (d, t) for d, t in findings)
        raise PreregError("ERR_ACCOUNT_IN_RECORD", "account-identifying material in %s: %s" % (where, detail))


def require_pseudonym(value, field):
    if not isinstance(value, str) or not cfg.PSEUDONYM_RE.match(value):
        raise PreregError(
            "ERR_ACCOUNT_IN_RECORD",
            "%s=%r is not a pseudonym of the form <role>-<n>" % (field, value),
        )


def check_identity_fields(obj, path=""):
    """Recursively require every identity-bearing field to be a pseudonym."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = "%s/%s" % (path, k)
            if k in cfg.IDENTITY_FIELDS and isinstance(v, str):
                require_pseudonym(v, p)
            check_identity_fields(v, p)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            check_identity_fields(v, "%s/%d" % (path, i))


# ---------------------------------------------------------------- raw-metrics rule

def find_forbidden_metric_keys(metrics, path="/metrics"):
    """Derived/verdict-adjacent statistics may not appear in raw logged metrics."""
    found = []
    if isinstance(metrics, dict):
        for k, v in metrics.items():
            p = "%s/%s" % (path, k)
            if isinstance(k, str) and k.lower() in cfg.FORBIDDEN_METRIC_KEYS:
                found.append(p)
            found.extend(find_forbidden_metric_keys(v, p))
    elif isinstance(metrics, list):
        for i, v in enumerate(metrics):
            found.extend(find_forbidden_metric_keys(v, "%s/%d" % (path, i)))
    return found


# ---------------------------------------------------------------- minimal JSON-Schema validator

_SUPPORTED_KEYWORDS = {
    "$schema", "$id", "title", "description",  # annotations, ignored
    "type", "const", "enum", "pattern", "minLength",
    "minItems", "maxItems", "minimum", "maximum",
    "required", "properties", "additionalProperties", "items",
    # draft-2020-12 conditional application. The fail-closed property is
    # unchanged: an unsupported keyword ANYWHERE, including inside an
    # if/then/else subschema, still raises.
    "if", "then", "else",
}

_TYPES = {
    "object": dict,
    "array": list,
    "string": str,
    "number": (int, float),
    "integer": int,
    "boolean": bool,
    "null": type(None),
}


def _type_ok(value, tname):
    py = _TYPES[tname]
    if tname in ("number", "integer") and isinstance(value, bool):
        return False  # bool is not a JSON number
    return isinstance(value, py)


def validate_schema(instance, schema, path=""):
    """Minimal JSON-Schema (draft-2020-12 subset) validator.

    Fails closed: an unsupported keyword in the schema is an error, so a schema
    cannot silently promise more than this validator checks. Returns a list of
    violation strings (empty = valid).
    """
    for kw in schema:
        if kw not in _SUPPORTED_KEYWORDS:
            raise PreregError("ERR_SCHEMA_KEYWORD", "unsupported schema keyword %r at %s" % (kw, path or "/"))

    errs = []
    if "type" in schema:
        types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_type_ok(instance, t) for t in types):
            errs.append("%s: expected type %s, got %s" % (path or "/", types, type(instance).__name__))
            return errs
    if "const" in schema and instance != schema["const"]:
        errs.append("%s: expected const %r" % (path or "/", schema["const"]))
    if "enum" in schema and instance not in schema["enum"]:
        errs.append("%s: %r not in enum %s" % (path or "/", instance, schema["enum"]))
    if isinstance(instance, str):
        if "pattern" in schema and not re.search(schema["pattern"], instance):
            errs.append("%s: %r does not match pattern %r" % (path or "/", instance, schema["pattern"]))
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errs.append("%s: shorter than minLength %d" % (path or "/", schema["minLength"]))
    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errs.append("%s: %s < minimum %s" % (path or "/", instance, schema["minimum"]))
        if "maximum" in schema and instance > schema["maximum"]:
            errs.append("%s: %s > maximum %s" % (path or "/", instance, schema["maximum"]))
    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errs.append("%s: fewer than minItems %d" % (path or "/", schema["minItems"]))
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            errs.append("%s: more than maxItems %d" % (path or "/", schema["maxItems"]))
        if "items" in schema:
            for i, item in enumerate(instance):
                errs.extend(validate_schema(item, schema["items"], "%s/%d" % (path, i)))
    if isinstance(instance, dict):
        for req in schema.get("required", ()):
            if req not in instance:
                errs.append("%s: missing required field %r" % (path or "/", req))
        props = schema.get("properties", {})
        for k, v in instance.items():
            if k in props:
                errs.extend(validate_schema(v, props[k], "%s/%s" % (path, k)))
            elif schema.get("additionalProperties", True) is False:
                errs.append("%s: additional property %r not allowed" % (path or "/", k))
    if "if" in schema:
        # draft-2020-12 semantics: the `if` subschema's VALIDITY (its errors are
        # never reported) selects `then` or `else`; the selected branch's errors
        # are real. BOTH branches are still walked so an unsupported keyword in
        # the UNTAKEN branch raises too (fail closed); only the selected
        # branch's violations are reported.
        branch = "then" if not validate_schema(instance, schema["if"], path) else "else"
        for b in ("then", "else"):
            if b in schema:
                b_errs = validate_schema(instance, schema[b], path)
                if b == branch:
                    errs.extend(b_errs)
    return errs


# ---------------------------------------------------------------- hash-chained log

class ChainError(PreregError):
    def __init__(self, msg):
        super().__init__("ERR_CHAIN", msg)


def read_log(path):
    """Read and chain-verify an append-only JSONL log file.

    Returns (records, raw_lines) where raw_lines are the exact byte lines
    (including trailing newline). Raises ChainError on any violation.
    """
    try:
        with open(path, "rb") as f:
            data = f.read()
    except FileNotFoundError:
        return [], []
    if not data:
        return [], []
    if not data.endswith(b"\n"):
        raise ChainError("%s: file is not newline-terminated" % path)
    raw_lines = [line + b"\n" for line in data[:-1].split(b"\n")]
    records = []
    prev = GENESIS
    for i, raw in enumerate(raw_lines):
        try:
            rec = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            raise ChainError("%s line %d: unparseable (%s)" % (path, i, e))
        if rec.get("seq") != i:
            raise ChainError("%s line %d: seq=%r, expected %d" % (path, i, rec.get("seq"), i))
        if rec.get("prev_sha256") != prev:
            raise ChainError(
                "%s line %d (seq %d): prev_sha256 mismatch — chain broken (edit or deletion upstream)"
                % (path, i, i)
            )
        records.append(rec)
        prev = sha256_hex(raw)
    return records, raw_lines


def log_tail_sha256(raw_lines):
    return sha256_hex(raw_lines[-1]) if raw_lines else GENESIS


# ---------------------------------------------------------------- JSON pointer + verdict grammar

class MissingMetric(PreregError):
    def __init__(self, pointer):
        self.pointer = pointer
        super().__init__("ERR_MISSING_METRIC", "pointer %r missing/null in analysis output" % pointer)


_MISSING = object()


def resolve_pointer(doc, pointer):
    """RFC-6901 JSON pointer; returns the _MISSING sentinel when absent."""
    if pointer == "":
        return doc
    if not pointer.startswith("/"):
        return _MISSING
    node = doc
    for token in pointer[1:].split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict):
            if token not in node:
                return _MISSING
            node = node[token]
        elif isinstance(node, list):
            if not re.match(r"^(0|[1-9][0-9]*)$", token) or int(token) >= len(node):
                return _MISSING
            node = node[int(token)]
        else:
            return _MISSING
    return node


def _eval_val(val, doc):
    if isinstance(val, dict) and "metric" in val:
        v = resolve_pointer(doc, val["metric"])
        if v is _MISSING or v is None:
            raise MissingMetric(val["metric"])
        return v
    if isinstance(val, dict) and "const" in val:
        return val["const"]
    raise PreregError("ERR_GRAMMAR", "invalid value node %r (must be {metric} or {const})" % (val,))


def eval_expr(expr, doc):
    """Evaluate a closed verdict expression over an analysis-output document.

    Grammar (the entirety of it — no arithmetic, no strings, no quantifiers):
      expr := {"op":"and"|"or","a":expr,"b":expr} | {"op":"not","a":expr}
            | {"op":"gt"|"gte"|"lt"|"lte"|"eq","a":val,"b":val} | val
      val  := {"metric": <json-pointer>} | {"const": number|boolean}

    Because the rule is fixed BEFORE data exists and evaluated as a pure
    function of the analysis output, a pass/fail decision cannot be reverse-
    engineered from the numbers.
    """
    if not isinstance(expr, dict):
        raise PreregError("ERR_GRAMMAR", "expression must be an object, got %r" % (expr,))
    op = expr.get("op")
    if op is None:
        v = _eval_val(expr, doc)
        if not isinstance(v, bool):
            raise PreregError("ERR_GRAMMAR", "non-boolean value %r used as a bare expression" % (v,))
        return v
    if op in ("and", "or"):
        a = eval_expr(expr["a"], doc)
        b = eval_expr(expr["b"], doc)
        return (a and b) if op == "and" else (a or b)
    if op == "not":
        return not eval_expr(expr["a"], doc)
    if op in ("gt", "gte", "lt", "lte", "eq"):
        a = _eval_val(expr["a"], doc)
        b = _eval_val(expr["b"], doc)
        if op == "eq":
            return a == b
        for side, v in (("a", a), ("b", b)):
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise PreregError("ERR_GRAMMAR", "comparison operand %r (%r) is not a number" % (side, v))
        return {"gt": a > b, "gte": a >= b, "lt": a < b, "lte": a <= b}[op]
    raise PreregError("ERR_GRAMMAR", "unknown op %r" % op)


def collect_metric_pointers(expr, out=None):
    """Every {"metric": ptr} leaf in an expression (freeze-time exhaustiveness)."""
    if out is None:
        out = []
    if isinstance(expr, dict):
        if "metric" in expr and isinstance(expr["metric"], str):
            out.append(expr["metric"])
        for v in expr.values():
            collect_metric_pointers(v, out)
    return out


# ---------------------------------------------------------------- RFC-6902 patch (amendment overlay)

_ARRAY_INDEX_RE = re.compile(r"^(0|[1-9][0-9]*)$")


def _pointer_tokens(pointer, op_index):
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        raise PreregError("ERR_BAD_AMENDMENT",
                          "patch op %d: path %r is not a JSON pointer starting with '/'" % (op_index, pointer))
    return [t.replace("~1", "/").replace("~0", "~") for t in pointer[1:].split("/")]


def _patch_step(node, token, pointer, op_index):
    if isinstance(node, dict):
        if token not in node:
            raise PreregError("ERR_BAD_AMENDMENT",
                              "patch op %d: path %r: member %r does not exist" % (op_index, pointer, token))
        return node[token]
    if isinstance(node, list):
        if not _ARRAY_INDEX_RE.match(token) or int(token) >= len(node):
            raise PreregError("ERR_BAD_AMENDMENT",
                              "patch op %d: path %r: bad array index %r" % (op_index, pointer, token))
        return node[int(token)]
    raise PreregError("ERR_BAD_AMENDMENT",
                      "patch op %d: path %r traverses a non-container" % (op_index, pointer))


def json_patch_apply(doc, patch):
    """Minimal RFC-6902 JSON Patch — the amendment-overlay mechanics.

    Supports add / replace / remove only (the amendment schema forbids the
    rest). Returns a NEW document (the input is never mutated), so the overlay
    is a pure function of (frozen record, amendment list) and its result is
    deterministic. Fails closed with ERR_BAD_AMENDMENT on any unsupported op,
    unresolvable path, or replace/remove of a nonexistent member — never a
    silent no-op. Per RFC 6902 §4.1 an `add` on an existing object member
    replaces it; higher-level POLICY (e.g. amendments may only fill
    placeholders) belongs in the caller, not here.
    """
    out = copy.deepcopy(doc)
    for i, op in enumerate(patch):
        if not isinstance(op, dict) or "op" not in op or "path" not in op:
            raise PreregError("ERR_BAD_AMENDMENT", "patch op %d is not an {op, path, ...} object" % i)
        action = op["op"]
        if action not in ("add", "replace", "remove"):
            raise PreregError("ERR_BAD_AMENDMENT",
                              "patch op %d: unsupported op %r (add/replace/remove only)" % (i, action))
        if action in ("add", "replace") and "value" not in op:
            raise PreregError("ERR_BAD_AMENDMENT", "patch op %d (%s): missing value" % (i, action))
        tokens = _pointer_tokens(op["path"], i)
        parent = out
        for token in tokens[:-1]:
            parent = _patch_step(parent, token, op["path"], i)
        last = tokens[-1]
        if isinstance(parent, dict):
            if action == "replace" and last not in parent:
                raise PreregError("ERR_BAD_AMENDMENT",
                                  "patch op %d: replace target %r does not exist" % (i, op["path"]))
            if action == "remove":
                if last not in parent:
                    raise PreregError("ERR_BAD_AMENDMENT",
                                      "patch op %d: remove target %r does not exist" % (i, op["path"]))
                del parent[last]
            else:
                parent[last] = op["value"]
        elif isinstance(parent, list):
            if action == "add" and last == "-":
                parent.append(op["value"])
                continue
            if not _ARRAY_INDEX_RE.match(last):
                raise PreregError("ERR_BAD_AMENDMENT",
                                  "patch op %d: path %r: bad array index %r" % (i, op["path"], last))
            idx = int(last)
            if action == "add":
                if idx > len(parent):
                    raise PreregError("ERR_BAD_AMENDMENT",
                                      "patch op %d: add index %d out of range" % (i, idx))
                parent.insert(idx, op["value"])
            else:
                if idx >= len(parent):
                    raise PreregError("ERR_BAD_AMENDMENT",
                                      "patch op %d: %s index %d out of range" % (i, action, idx))
                if action == "remove":
                    del parent[idx]
                else:
                    parent[idx] = op["value"]
        else:
            raise PreregError("ERR_BAD_AMENDMENT",
                              "patch op %d: path %r targets inside a non-container" % (i, op["path"]))
    return out


# ---------------------------------------------------------------- Wilson decidability

def wilson_lower_bound(p, n, z=1.645):
    """One-sided Wilson score lower bound at the given z (default z=1.645, alpha=0.05)."""
    if n <= 0:
        return 0.0
    z2 = z * z
    centre = p + z2 / (2 * n)
    spread = z * ((p * (1 - p) / n + z2 / (4 * n * n)) ** 0.5)
    return (centre - spread) / (1 + z2 / n)


def check_wilson_gate(gate, where):
    """A Wilson-bound gate must be powered for its threshold at the planned n
    under the EXPECTED rate — else the gate is undecidable and the freeze is
    refused (a pre-registered pass line that cannot be reached at the planned n
    is not a real gate)."""
    for field in ("threshold", "n_planned", "expected_rate"):
        if field not in gate:
            raise PreregError("ERR_UNPOWERED_GATE", "%s: wilson_gate missing %r" % (where, field))
    lb = wilson_lower_bound(float(gate["expected_rate"]), int(gate["n_planned"]))
    if lb <= float(gate["threshold"]):
        raise PreregError(
            "ERR_UNPOWERED_GATE",
            "%s: Wilson lower bound at expected_rate=%s, n=%s is %.5f <= threshold %s — "
            "gate undecidable at the planned n"
            % (where, gate["expected_rate"], gate["n_planned"], lb, gate["threshold"]),
        )
    return lb
