#!/usr/bin/env python3
"""Reference validator + integrity CLI for the exp-* experiment-record schemas.

Stdlib only (json, hashlib, re, argparse, pathlib). No third-party deps and no
imports of any host-programme code. A full JSON-Schema library (e.g. `jsonschema`)
is an OPTIONAL convenience, not required: the built-in validator below implements
exactly the draft-2020-12 keyword subset these four schemas use
(type, required, properties, additionalProperties:false, items, enum, const,
pattern, minLength/maxLength, minItems/maxItems, minimum/maximum, if/then/else,
and the empty schema {} that accepts anything).

Subcommands
-----------
  validate <record.json> [--schema NAME]
        Validate a record. Schema is auto-selected from its schema_version
        const (exp-reg/1, exp-reg/2, exp-log/1, exp-amend/1) unless --schema
        is given. A .jsonl file is validated line by line.

  freeze-hash <reg.json>
        Print the reference freeze hash of a pre-registration record (sha256
        over canonical JSON with the volatile lifecycle fields removed). See
        SPEC.md 'Freeze semantics'.

  verify-chain <log.jsonl>
        Verify the append-only hash chain: seq increments by 1 from 0, and each
        line's prev_sha256 equals the sha256 of the previous line's exact bytes
        (including its trailing newline); the genesis prev_sha256 is 64 zeros.

  verify-artifacts <log.jsonl> [--base DIR]
        Re-verify, fail-closed, the sha256 of every artifact referenced by a run
        row that carries role:'rows' or role:'sidecar' (and any other artifacts
        entry). Paths resolve against --base (default: the log file's directory).

  row-hash <log.jsonl> --seq N
        Print the row identity hash (sha256 of that line's exact bytes incl.
        newline) used by `supersedes` and `reuse.row_hashes`.

  selfcheck
        Validate every record under examples/ against its schema and verify the
        example log's chain. Exit 0 iff all pass.

Exit code is 0 on success, 1 on any validation/verification failure.
"""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
GENESIS = "0" * 64

SCHEMA_BY_VERSION = {
    "exp-reg/1": "exp-reg-1.json",
    "exp-reg/2": "exp-reg-2.json",
    "exp-log/1": "exp-log-1.json",
    "exp-amend/1": "exp-amend-1.json",
}

# Volatile lifecycle fields excluded from the freeze hash (see SPEC.md).
FREEZE_VOLATILE = ("status", "frozen_sha256", "frozen_at", "frozen_by")


# --------------------------------------------------------------------------- #
# Minimal draft-2020-12 validator (subset used by the exp-* schemas)
# --------------------------------------------------------------------------- #
def _is_type(value, t):
    if t == "object":
        return isinstance(value, dict)
    if t == "array":
        return isinstance(value, list)
    if t == "string":
        return isinstance(value, str)
    if t == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if t == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if t == "boolean":
        return isinstance(value, bool)
    if t == "null":
        return value is None
    raise ValueError("unknown type in schema: %r" % (t,))


def _json_equal(a, b):
    # Structural equality with int/float coalesced (1 == 1.0) and bools distinct.
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(_json_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_json_equal(a[k], b[k]) for k in a)
    return a == b


def _validate(schema, value, path, errors):
    if schema is True or schema == {}:
        return
    if schema is False:
        errors.append("%s: schema forbids any value" % (path or "<root>",))
        return

    # const
    if "const" in schema and not _json_equal(value, schema["const"]):
        errors.append("%s: must equal const %r" % (path, schema["const"]))

    # enum
    if "enum" in schema:
        if not any(_json_equal(value, opt) for opt in schema["enum"]):
            errors.append("%s: %r not in enum %r" % (path, value, schema["enum"]))

    # type
    if "type" in schema:
        types = schema["type"]
        types = [types] if isinstance(types, str) else types
        if not any(_is_type(value, t) for t in types):
            errors.append("%s: %r is not of type %s" % (path, value, "/".join(types)))
            # keep going for other keywords that may still apply

    # strings
    if isinstance(value, str):
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            errors.append("%s: %r does not match /%s/" % (path, value, schema["pattern"]))
        if "minLength" in schema and len(value) < schema["minLength"]:
            errors.append("%s: shorter than minLength %d" % (path, schema["minLength"]))
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errors.append("%s: longer than maxLength %d" % (path, schema["maxLength"]))

    # numbers
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append("%s: %r < minimum %r" % (path, value, schema["minimum"]))
        if "maximum" in schema and value > schema["maximum"]:
            errors.append("%s: %r > maximum %r" % (path, value, schema["maximum"]))

    # arrays
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append("%s: fewer than minItems %d" % (path, schema["minItems"]))
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append("%s: more than maxItems %d" % (path, schema["maxItems"]))
        if "items" in schema:
            for i, item in enumerate(value):
                _validate(schema["items"], item, "%s[%d]" % (path, i), errors)

    # objects
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for req in schema.get("required", []):
            if req not in value:
                errors.append("%s: missing required property '%s'" % (path or "<root>", req))
        addl = schema.get("additionalProperties", True)
        for k, v in value.items():
            sub_path = "%s/%s" % (path, k)
            if k in props:
                _validate(props[k], v, sub_path, errors)
            elif addl is False:
                errors.append("%s: additional property '%s' is not allowed" % (path or "<root>", k))
            elif isinstance(addl, dict):
                _validate(addl, v, sub_path, errors)

    # if / then / else
    if "if" in schema:
        cond_errs = []
        _validate(schema["if"], value, path, cond_errs)
        branch = "then" if not cond_errs else "else"
        if branch in schema:
            _validate(schema[branch], value, path, errors)


def validate_record(schema, record):
    errors = []
    _validate(schema, record, "", errors)
    return errors


def load_schema(name_or_path):
    p = Path(name_or_path)
    if not p.exists():
        p = HERE / name_or_path
    return json.loads(p.read_text(encoding="utf-8"))


def schema_for_record(record):
    ver = record.get("schema_version")
    if ver not in SCHEMA_BY_VERSION:
        raise SystemExit(
            "cannot auto-select schema: schema_version=%r (expected one of %s)"
            % (ver, ", ".join(sorted(SCHEMA_BY_VERSION)))
        )
    return load_schema(SCHEMA_BY_VERSION[ver])


# --------------------------------------------------------------------------- #
# Integrity helpers
# --------------------------------------------------------------------------- #
def canonical_bytes(obj):
    """Canonical JSON: sorted keys, tight separators, UTF-8, no trailing space."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def freeze_hash(reg_record):
    core = {k: v for k, v in reg_record.items() if k not in FREEZE_VOLATILE}
    return hashlib.sha256(canonical_bytes(core)).hexdigest()


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def read_jsonl_lines(path):
    """Yield (index, raw_bytes_including_newline, parsed_obj) for each non-empty line."""
    raw = Path(path).read_bytes()
    # Split keeping the exact byte layout: each logical line ends in "\n".
    start = 0
    idx = 0
    for i, ch in enumerate(raw):
        if ch == 0x0A:  # newline
            chunk = raw[start:i + 1]
            if chunk.strip():
                yield idx, chunk, json.loads(chunk.decode("utf-8"))
                idx += 1
            start = i + 1
    tail = raw[start:]
    if tail.strip():
        # Final line without a trailing newline.
        yield idx, tail, json.loads(tail.decode("utf-8"))


# --------------------------------------------------------------------------- #
# Subcommands
# --------------------------------------------------------------------------- #
def cmd_validate(args):
    path = Path(args.record)
    schema = load_schema(args.schema) if args.schema else None
    ok = True
    if path.suffix == ".jsonl":
        for idx, _raw, obj in read_jsonl_lines(path):
            sch = schema or schema_for_record(obj)
            errs = validate_record(sch, obj)
            if errs:
                ok = False
                for e in errs:
                    print("line %d: %s" % (idx, e))
        if ok:
            print("OK: all lines in %s valid" % path)
    else:
        obj = json.loads(path.read_text(encoding="utf-8"))
        sch = schema or schema_for_record(obj)
        errs = validate_record(sch, obj)
        if errs:
            ok = False
            for e in errs:
                print(e)
        else:
            print("OK: %s valid against %s" % (path, sch.get("$id", "schema")))
    return 0 if ok else 1


def cmd_freeze_hash(args):
    obj = json.loads(Path(args.record).read_text(encoding="utf-8"))
    print(freeze_hash(obj))
    return 0


def cmd_verify_chain(args):
    prev = GENESIS
    ok = True
    for idx, raw, obj in read_jsonl_lines(args.log):
        seq = obj.get("seq")
        if seq != idx:
            ok = False
            print("line %d: seq=%r expected %d" % (idx, seq, idx))
        if obj.get("prev_sha256") != prev:
            ok = False
            print("line %d: prev_sha256=%r expected %s" % (idx, obj.get("prev_sha256"), prev))
        prev = sha256_bytes(raw)
    if ok:
        print("OK: chain verified (%s)" % args.log)
    return 0 if ok else 1


def cmd_verify_artifacts(args):
    base = Path(args.base) if args.base else Path(args.log).resolve().parent
    ok = True
    seen_rows = set()
    for idx, _raw, obj in read_jsonl_lines(args.log):
        for a in obj.get("artifacts", []) or []:
            ap = (base / a["path"]).resolve()
            role = a.get("role")
            if not ap.exists():
                ok = False
                print("line %d: artifact missing (fail-closed): %s" % (idx, ap))
                continue
            digest = sha256_bytes(ap.read_bytes())
            if digest != a["sha256"]:
                ok = False
                print("line %d: sha256 drift on %s: got %s want %s" % (idx, ap, digest, a["sha256"]))
            if role in ("rows", "sidecar"):
                key = (a["path"], a["sha256"])
                if role == "rows" and key in seen_rows:
                    ok = False
                    print("line %d: rows artifact reused across records (fail-closed): %s" % (idx, a["path"]))
                seen_rows.add(key)
                if role == "rows":
                    # every expanded row must be a strict finite JSON object
                    for ln, line in enumerate(ap.read_text(encoding="utf-8").splitlines()):
                        if not line.strip():
                            continue
                        try:
                            row = json.loads(line)
                        except json.JSONDecodeError:
                            ok = False
                            print("line %d: rows file %s line %d not JSON" % (idx, a["path"], ln))
                            continue
                        if not isinstance(row, dict):
                            ok = False
                            print("line %d: rows file %s line %d is not an object" % (idx, a["path"], ln))
    if ok:
        print("OK: artifacts verified (%s)" % args.log)
    return 0 if ok else 1


def cmd_row_hash(args):
    for idx, raw, _obj in read_jsonl_lines(args.log):
        if idx == args.seq:
            print(sha256_bytes(raw))
            return 0
    print("seq %d not found" % args.seq, file=sys.stderr)
    return 1


def cmd_selfcheck(args):
    ex = HERE / "examples"
    ok = True
    if not ex.exists():
        print("no examples/ directory next to %s" % HERE)
        return 1
    for f in sorted(ex.glob("*.json")):
        obj = json.loads(f.read_text(encoding="utf-8"))
        sch = schema_for_record(obj)
        errs = validate_record(sch, obj)
        if errs:
            ok = False
            print("FAIL %s:" % f.name)
            for e in errs:
                print("  " + e)
        else:
            print("ok   %s (%s)" % (f.name, obj["schema_version"]))
    for f in sorted(ex.glob("*.jsonl")):
        # Skip data sidecars (e.g. rows files) that are not record logs.
        first = next(read_jsonl_lines(f), None)
        if first is None or "schema_version" not in first[2]:
            print("skip %s (data sidecar, not a record log)" % f.name)
            continue
        bad = False
        for idx, _raw, obj in read_jsonl_lines(f):
            sch = schema_for_record(obj)
            errs = validate_record(sch, obj)
            if errs:
                bad = True
                ok = False
                print("FAIL %s line %d:" % (f.name, idx))
                for e in errs:
                    print("  " + e)
        # chain check
        prev = GENESIS
        for idx, raw, obj in read_jsonl_lines(f):
            if obj.get("seq") != idx or obj.get("prev_sha256") != prev:
                bad = True
                ok = False
                print("FAIL %s: chain broken at line %d" % (f.name, idx))
            prev = sha256_bytes(raw)
        if not bad:
            print("ok   %s (records valid + chain verified)" % f.name)
    print("\n%s" % ("ALL SELFCHECKS PASSED" if ok else "SELFCHECK FAILURES"))
    return 0 if ok else 1


def main(argv=None):
    p = argparse.ArgumentParser(description="exp-* experiment-record validator + integrity CLI")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("validate", help="validate a record (.json or .jsonl)")
    sp.add_argument("record")
    sp.add_argument("--schema", help="schema name or path (default: auto by schema_version)")
    sp.set_defaults(func=cmd_validate)

    sp = sub.add_parser("freeze-hash", help="print the reference freeze hash of a prereg record")
    sp.add_argument("record")
    sp.set_defaults(func=cmd_freeze_hash)

    sp = sub.add_parser("verify-chain", help="verify a log's append-only hash chain")
    sp.add_argument("log")
    sp.set_defaults(func=cmd_verify_chain)

    sp = sub.add_parser("verify-artifacts", help="fail-closed sha256 re-verify of run artifacts")
    sp.add_argument("log")
    sp.add_argument("--base", help="base dir for artifact paths (default: log dir)")
    sp.set_defaults(func=cmd_verify_artifacts)

    sp = sub.add_parser("row-hash", help="print a line's row identity hash")
    sp.add_argument("log")
    sp.add_argument("--seq", type=int, required=True)
    sp.set_defaults(func=cmd_row_hash)

    sp = sub.add_parser("selfcheck", help="validate bundled examples + example chain")
    sp.set_defaults(func=cmd_selfcheck)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
