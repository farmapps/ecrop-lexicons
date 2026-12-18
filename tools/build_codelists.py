#!/usr/bin/env python3
"""Build tools/codelists.json from a checkout of https://github.com/farmapps/codelists.

Usage: build_codelists.py <codelists checkout> [<codelists.json>]

tools/codelists.json maps the AgroConnect code list ids that ecrop.yaml uses (CLnnn) to the record lexicons of
farmapps/codelists, for the generator (descriptions) and openapi2record.py (listId, schemeId and code values):

- "lexicon": the code list lexicon name (NSID nl.agroconnect.codelist.<lexicon>), or null when the list is not
  converted (yet); references to it keep their CLnnn id;
- "keys": the codes whose record key differs from the AgroConnect code (CLnnn code -> record key), e.g. the
  readable keys of the unit (CL020) and nutrient (CL363) lists. Codes not in "keys" are their own record key.

The set of lists is the "lists" of the existing codelists.json: add a list there (with "lexicon": null) and rerun to
fill it in.
"""

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def main(checkout, out=os.path.join(HERE, "codelists.json")):
    current = json.load(open(out))
    source = json.load(open(os.path.join(checkout, "tools", "codelists.json")))["lists"]
    commit = subprocess.run(["git", "-C", checkout, "rev-parse", "--short", "HEAD"],
                            capture_output=True, text=True).stdout.strip() or "unknown"
    lists = {}
    for cl in sorted(current["lists"]):
        lexicon = source.get(cl, {}).get("lexicon")
        records = os.path.join(checkout, "records", lexicon) if lexicon else None
        if not records or not os.path.isdir(records):
            lists[cl] = {"lexicon": None}
            print(f"{cl}: not in farmapps/codelists, keeps its CLnnn id", file=sys.stderr)
            continue
        keys = {}
        for f in sorted(os.listdir(records)):
            entry = json.load(open(os.path.join(records, f)))["listEntry"]
            for tpi in entry.get("thirdPartyIds", []):
                if tpi.get("schemeId") == cl.lower() and tpi["content"] != entry["entryId"]:
                    keys[tpi["content"]] = entry["entryId"]
        lists[cl] = {"lexicon": lexicon, **({"keys": dict(sorted(keys.items()))} if keys else {})}
    doc = {
        "description": current["description"],
        "source": f"https://github.com/farmapps/codelists commit {commit}",
        "prefix": current["prefix"],
        "lists": lists,
    }
    with open(out, "w") as fh:
        json.dump(doc, fh, indent=1, ensure_ascii=False)
        fh.write("\n")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(*sys.argv[1:])
