#!/usr/bin/env python3
"""Assemble role files from parts + shared snippets.

Each role's SOURCE lives in parts/<role>.part.md as:

    <frontmatter>
    <!-- @@PROJECT_CONTEXT@@ -->   (optional: expands to context/project-context.md)
    <role-specific body>
    <!-- @@HONESTY_GUARD@@ -->     (expands to snippets/honesty-guard.md)

This script replaces each marker line with the referenced snippet VERBATIM and writes the
result to agents/<role>.md. Because the shared prefix is inserted byte-for-byte, every
role that includes @@PROJECT_CONTEXT@@ carries an identical leading block, which lets a
host with prompt caching reuse the cached prefix across roles. Edit the shared block ONCE
(in context/project-context.md or snippets/honesty-guard.md), then re-run this script.

Stdlib only. Usage:
    python3 regen.py            # build all roles into agents/
    python3 regen.py --check    # verify agents/ is up to date (nonzero exit if not)
    python3 regen.py --verify-prefix   # assert the shared prefix is byte-identical
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent
PARTS = ROOT / "parts"
AGENTS = ROOT / "agents"
CONTEXT = ROOT / "context" / "project-context.md"
GUARD = ROOT / "snippets" / "honesty-guard.md"

MARKERS = {
    "<!-- @@PROJECT_CONTEXT@@ -->": CONTEXT,
    "<!-- @@HONESTY_GUARD@@ -->": GUARD,
}


def render(part_path: pathlib.Path) -> str:
    out_lines = []
    for line in part_path.read_text().splitlines():
        key = line.strip()
        if key in MARKERS:
            out_lines.append(MARKERS[key].read_text().rstrip("\n"))
        else:
            out_lines.append(line)
    return "\n".join(out_lines).rstrip("\n") + "\n"


def target_for(part_path: pathlib.Path) -> pathlib.Path:
    name = part_path.name[: -len(".part.md")]
    return AGENTS / f"{name}.md"


def build() -> list[pathlib.Path]:
    AGENTS.mkdir(exist_ok=True)
    written = []
    for part in sorted(PARTS.glob("*.part.md")):
        target_for(part).write_text(render(part))
        written.append(target_for(part))
    return written


def check() -> int:
    stale = []
    for part in sorted(PARTS.glob("*.part.md")):
        tgt = target_for(part)
        if not tgt.exists() or tgt.read_text() != render(part):
            stale.append(tgt.name)
    if stale:
        print("STALE (run regen.py): " + ", ".join(stale), file=sys.stderr)
        return 1
    print("agents/ up to date")
    return 0


def verify_prefix() -> int:
    """All built roles that embed the shared prefix must carry it byte-identically."""
    block = CONTEXT.read_text().rstrip("\n")
    bad = []
    for part in sorted(PARTS.glob("*.part.md")):
        if "<!-- @@PROJECT_CONTEXT@@ -->" not in part.read_text():
            continue
        text = target_for(part).read_text() if target_for(part).exists() else render(part)
        if block not in text:
            bad.append(target_for(part).name)
    if bad:
        print("PREFIX NOT BYTE-IDENTICAL in: " + ", ".join(bad), file=sys.stderr)
        return 1
    print("shared prefix byte-identical across all embedding roles")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true", help="verify agents/ is up to date")
    ap.add_argument("--verify-prefix", action="store_true",
                    help="assert the shared prefix is byte-identical across roles")
    args = ap.parse_args()
    if args.check:
        return check()
    if args.verify_prefix:
        return verify_prefix()
    written = build()
    for w in written:
        print(f"wrote {w.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
