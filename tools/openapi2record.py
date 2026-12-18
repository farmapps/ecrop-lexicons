#!/usr/bin/env python3
"""Convert an eCrop OpenAPI JSON instance into an atproto record of the generated Lexicons.

Usage: openapi2record.py [--codes codes.json] <lexicons dir> <record nsid> <instance.json|-> [relation=at-uri ...]

--codes replaces codes after the code list mapping (examples/codes.json: real codes for the invented
codes of the ecrop.yaml examples): {"codes": {<list>: {<code>: <record key> | <list>/<record key>}}}.

Relations (e.g. grower=at://did:plc:.../nl.agroconnect.ecrop.grower/3k...) are not part of the
eCrop payload, they come from the API path; pass them as extra arguments. A relation that is an
array (e.g. suppliers) can be given more than once.

The conversion is driven by the Lexicon schema:
- floats in integer fields are scaled; the containing object gets the smallest
  `scaleFactor` (power of 10 exponent) that represents all its values exactly;
- GeoJSON coordinate arrays become position / ring objects;
- renamed properties (see "OpenAPI property name" in the descriptions) are mapped back;
- the server assigned `id` (PrimaryId) of the top level resource is dropped,
  in atproto the AT-URI of the record identifies it;
- code list references use the code list lexicons of farmapps/codelists (tools/codelists.json): an AgroConnect
  listId or schemeId (nl.agroconnect.codelist.cl020, nl.cl405, ...) becomes the lexicon NSID
  (nl.agroconnect.codelist.unit) and the code its record key (MTK -> m2).
"""

import json
import os
import re
import sys
from decimal import Decimal

RENAME_NOTE = re.compile(r"\(OpenAPI property name: '([^']+)'\)")

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "codelists.json")) as _fh:
    CODELISTS = json.load(_fh)
# nl.agroconnect.codelist.cl020, nl.agroconnect.cl127, nl.cl405, cl902, and the typo nl.agroconnect.codelist.c300
OLD_CODELIST_ID = re.compile(r"(?:nl\.(?:agr?o?connect\.)?(?:codelist\.)?)?[cC][lL]?(\d{3})")


CODES = {}  # --codes table


def map_codelists(data):
    """Rewrite AgroConnect code list references (listId / schemeId + content) to the code list lexicons."""
    if isinstance(data, list):
        return [map_codelists(d) for d in data]
    if not isinstance(data, dict):
        return data
    data = {k: map_codelists(v) for k, v in data.items()}
    for field in ("listId", "schemeId"):
        m = OLD_CODELIST_ID.fullmatch(data.get(field) or "")
        if not m:
            if re.fullmatch(r"nl\.agroconnect\.codelist\.cl\w+", data.get(field) or ""):
                print(f"note: unknown code list {data[field]!r} kept", file=sys.stderr)
            continue
        cl = f"CL{m.group(1)}"
        if cl not in CODELISTS["lists"]:
            sys.exit(f"code list {cl} ({data[field]}) is not in tools/codelists.json")
        entry = CODELISTS["lists"][cl]
        if entry["lexicon"]:
            data[field] = f"{CODELISTS['prefix']}.{entry['lexicon']}"
            if isinstance(data.get("content"), str):
                data["content"] = entry.get("keys", {}).get(data["content"], data["content"])
    return data


class Catalog:
    def __init__(self, root):
        self.docs = {}
        for dirpath, _, files in os.walk(root):
            for f in files:
                if f.endswith(".json"):
                    with open(os.path.join(dirpath, f)) as fh:
                        doc = json.load(fh)
                    self.docs[doc["id"]] = doc

    def resolve(self, ref, current):
        nsid, _, name = ref.partition("#")
        nsid = nsid or current
        return self.docs[nsid]["defs"][name or "main"], nsid, name or "main"


def decimals(value):
    exp = Decimal(repr(value)).normalize().as_tuple().exponent
    return max(0, -exp)


def scale(value, dec):
    return int((Decimal(repr(value)) * (Decimal(10) ** dec)).to_integral_value())


def numbers(data):
    if isinstance(data, (int, float)) and not isinstance(data, bool):
        yield data
    elif isinstance(data, list):
        for d in data:
            yield from numbers(d)


class Converter:
    def __init__(self, catalog):
        self.cat = catalog

    def convert(self, data, schema, nsid, name=None, dec=0):
        t = schema["type"]
        if t == "ref":
            target, tnsid, tname = self.cat.resolve(schema["ref"], nsid)
            return self.convert(data, target, tnsid, tname, dec)
        if data is None:
            return None
        if t == "union":
            for ref in schema["refs"]:
                target, tnsid, tname = self.cat.resolve(ref, nsid)
                const = target["properties"].get("geoJsonType", {}).get("const")
                if const == data.get("type"):
                    out = self.convert(data, target, tnsid, tname)
                    return {"$type": f"{tnsid}#{tname}", **out}
            raise ValueError(f"no union member for {data.get('type')}")
        if t == "object":
            return self.object(data, schema, nsid, name, dec)
        if t == "array":
            if not isinstance(data, list):
                data = [data]
            return [self.convert(d, schema["items"], nsid, None, dec) for d in data]
        if t == "integer":
            return scale(data, dec) if dec else int(data)
        if t == "string" and not isinstance(data, str):
            return str(data)
        return data

    def object(self, data, schema, nsid, name, dec):
        props = schema["properties"]
        # Wrapper objects for GeoJSON arrays.
        if name == "positionType":
            return {k: scale(v, dec) for k, v in zip(("x", "y", "z"), data)}
        if name == "linearRingType":
            return {"positions": [self.convert(p, props["positions"]["items"], nsid, None, dec) for p in data]}
        if name == "polygonCoordinatesType":
            return {"rings": [self.convert(r, props["rings"]["items"], nsid, None, dec) for r in data]}
        if name == "bboxType":
            d = max(map(decimals, data))
            return {"values": [scale(v, d) for v in data], "scaleFactor": -d}
        if name == "timeIntervalType":
            return {k: v for k, v in zip(("start", "end"), data) if v is not None}

        source = {}
        for prop, field in props.items():
            m = RENAME_NOTE.search(field.get("description", ""))
            source[prop] = m.group(1) if m else prop

        out = {}
        if "scaleFactor" in props and "scaleFactor" not in data:
            if "coordinates" in props:
                dec = max(map(decimals, numbers(data["coordinates"])), default=0)
            else:
                dec = max((decimals(data[source[p]]) for p, f in props.items()
                           if f["type"] == "integer" and p != "scaleFactor" and source[p] in data), default=0)
            out["scaleFactor"] = -dec
        for prop, field in props.items():
            if source[prop] in data and prop != "scaleFactor":
                out[prop] = self.convert(data[source[prop]], field, nsid, None, dec)
        unknown = set(data) - set(source.values()) - {"scaleFactor"}
        if unknown:
            print(f"note: dropping properties not in the lexicon ({name or 'object'}): {sorted(unknown)}",
                  file=sys.stderr)
        return out


def replace_codes(data, table):
    """Replace codes of code list references (list = last NSID segment) by the table; a value list/key moves it."""
    if isinstance(data, list):
        return [replace_codes(d, table) for d in data]
    if not isinstance(data, dict):
        return data
    data = {k: replace_codes(v, table) for k, v in data.items()}
    for field in ("listId", "schemeId"):
        nsid = data.get(field)
        if isinstance(nsid, str) and nsid.startswith(CODELISTS["prefix"] + "."):
            new = table.get(nsid.rsplit(".", 1)[1], {}).get(data.get("content"))
            if new:
                lst, _, key = new.rpartition("/")
                if lst:
                    data[field] = f"{CODELISTS['prefix']}.{lst}"
                data["content"] = key
    return data


def main(lex_dir, record_nsid, path, *relations):
    catalog = Catalog(lex_dir)
    data = json.load(sys.stdin if path == "-" else open(path))
    record_schema = catalog.docs[record_nsid]["defs"]["main"]["record"]
    keeps_id = any(RENAME_NOTE.search(f.get("description", "")) and
                   RENAME_NOTE.search(f["description"]).group(1) == "id"
                   for f in record_schema["properties"].values())
    if isinstance(data.get("id"), dict) and not keeps_id:  # server assigned PrimaryId
        data.pop("id")
    data = map_codelists(data)
    if CODES:
        data = replace_codes(data, CODES)
    record = {"$type": record_nsid, **Converter(catalog).convert(data, record_schema, record_nsid)}
    for rel in relations:
        prop, _, uri = rel.partition("=")
        field = record_schema["properties"].get(prop)
        if not field or "at-uri" not in (field.get("format"), field.get("items", {}).get("format")):
            sys.exit(f"{prop} is not a relation of {record_nsid}")
        if field["type"] == "array":
            record.setdefault(prop, []).append(uri)
        else:
            record[prop] = uri
    json.dump(record, sys.stdout, indent=2, ensure_ascii=False)
    print()


if __name__ == "__main__":
    args = sys.argv[1:]
    CODES = {}
    if args[:1] == ["--codes"]:
        with open(args[1]) as fh:
            CODES = json.load(fh)["codes"]
        args = args[2:]
    if len(args) < 3:
        sys.exit(__doc__)
    main(*args)
