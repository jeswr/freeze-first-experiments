#!/usr/bin/env python3
"""claims-check: lint load-bearing marker lines.

Enforces the honesty-guard marking convention so a load-bearing claim cannot ship without
a trace. A line that OPENS with a marker word + colon (PREMISE:/DECISION:/LOAD-BEARING:)
must carry exactly one inline epistemic tag: [MEASURED: ...], [LIT-BACKED: ...],
[STIPULATED: ...], or [EXTRAPOLATION: ...]. A load-bearing EXTRAPOLATION is a contradiction
and is rejected. STIPULATED claims must cite an ASM-id; with --register the id must exist.

There is no code-span escape, by design: only lines that START with the bare marker+colon
are treated as load-bearing (quoted/indented examples are ignored).

Stdlib only. Usage:
    python3 claims-check.py file1.md file2.md [--register registry/assumptions.jsonl]
Exit code 0 = clean, 1 = violations.
"""
import argparse
import json
import pathlib
import re
import sys

MARKER = re.compile(r"^(PREMISE|DECISION|LOAD-BEARING):")
TAG = re.compile(r"\[(MEASURED|LIT-BACKED|STIPULATED|EXTRAPOLATION):[^\]]*\]")
ASM = re.compile(r"ASM-\d+")


def load_register(path) -> set:
    ids = set()
    if path and pathlib.Path(path).exists():
        for line in pathlib.Path(path).read_text().splitlines():
            line = line.strip()
            if line:
                ids.add(json.loads(line).get("id"))
    return ids


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--register", default=None)
    args = ap.parse_args()
    known = load_register(args.register)

    violations = []
    for f in args.files:
        for n, raw in enumerate(pathlib.Path(f).read_text().splitlines(), 1):
            if not MARKER.match(raw.strip()):
                continue
            line = raw.strip()
            tags = TAG.findall(line)
            if not tags:
                violations.append((f, n, "UNTAGGED load-bearing line"))
                continue
            if len(set(tags)) > 1:
                violations.append((f, n, f"MULTIPLE_TAGS {sorted(set(tags))}"))
            if "EXTRAPOLATION" in tags:
                violations.append((f, n, "LOAD_BEARING_EXTRAPOLATION (resolve or demote to a fork)"))
            if "STIPULATED" in tags:
                ids = ASM.findall(line)
                if not ids:
                    violations.append((f, n, "STIPULATED without an ASM-id"))
                elif known and any(i not in known for i in ids):
                    miss = [i for i in ids if i not in known]
                    violations.append((f, n, f"UNKNOWN_ASM {miss}"))

    for f, n, m in violations:
        print(f"{f}:{n}: {m}", file=sys.stderr)
    if violations:
        print(f"claims-check: {len(violations)} violation(s)", file=sys.stderr)
        return 1
    print("claims-check: clean")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
