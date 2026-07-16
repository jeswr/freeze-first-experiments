#!/usr/bin/env python3
"""corpus-pin — reference implementation of the content-pin directory-digest recipe.

    python3 corpus-pin.py [--root <project>] <corpus> [<corpus> ...]
    python3 corpus-pin.py [--root <project>] --record <exp-id>

Prints a JSON object {"_recipe": <the recipe string>, "<corpus>": <digest>, ...}
computed over <DATA_DIR>/<corpus>/ exactly as prereg_config.CORPUS_RECIPE
specifies. This tool IS the recipe: a pin it cannot reproduce is wrong by
definition.

With --record, recomputes every non-placeholder pin of the given record's
pins.corpus_hashes and reports match/mismatch per corpus (exit 1 on any
mismatch) — the auditor's one-command pin check.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prereg_config as cfg
import prereg_core as core


def main():
    ap = argparse.ArgumentParser(description="Compute content-pin digests (fail-closed).")
    ap.add_argument("corpora", nargs="*", help="corpus directory names under <DATA_DIR>/")
    ap.add_argument("--root", default=None)
    ap.add_argument("--record", default=None, help="verify pins of <RECORDS_DIR>/<id>.json instead")
    args = ap.parse_args()
    root = args.root or os.getcwd()

    try:
        if args.record:
            rec_path = os.path.join(root, cfg.RECORDS_DIR, "%s.json" % args.record)
            with open(rec_path, "r", encoding="utf-8") as f:
                record = json.load(f)
            pins = record.get("pins", {}).get("corpus_hashes", {})
            recipe = pins.get("_recipe")
            out = {"experiment": args.record, "recipe_is_current": recipe == core.CORPUS_RECIPE}
            bad = 0
            for name, want in sorted(pins.items()):
                if name == "_recipe":
                    continue
                if isinstance(want, str) and want.startswith(core.PINNED_AT_INPUTS_PREFIX):
                    out[name] = {"state": "pinned-at-inputs (placeholder, amendment required)"}
                    continue
                got = core.corpus_hash(root, name)
                match = got == want
                out[name] = {"pinned": want, "recomputed": got, "match": match}
                if not match:
                    bad += 1
            print(json.dumps(out, indent=2, sort_keys=True))
            sys.exit(1 if (bad or not out["recipe_is_current"]) else 0)

        if not args.corpora:
            ap.error("name at least one corpus, or use --record")
        out = {"_recipe": core.CORPUS_RECIPE}
        for name in args.corpora:
            out[name] = core.corpus_hash(root, name)
        print(json.dumps(out, indent=2, sort_keys=True))
    except core.PreregError as e:
        print("%s: %s" % (e.code, str(e).split(": ", 1)[1]), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
