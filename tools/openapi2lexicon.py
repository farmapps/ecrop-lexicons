#!/usr/bin/env python3
"""Convert the schemas of the AgroConnect eCrop OpenAPI document into atproto Lexicons.

Usage: openapi2lexicon.py <ecrop.yaml> <output lexicons dir>

Mapping rules:
- every schema in components/schemas becomes a named def (lowerCamelCase name);
  allOf compositions are flattened into a single object.
- the core business schemas go into <PREFIX>.defs, the geo / OGC API Features
  schemas into <PREFIX>.geo.defs.
- the resources that have their own CRUD operations become record lexicons
  (record = the *Details schema; the server assigned PrimaryId is replaced by the AT-URI).
- floats are not part of the atproto data model: every float becomes an integer
  and the containing object gets an integer `scaleFactor` property, the power of 10
  to apply: realValue = value * 10^scaleFactor.
- nested arrays (GeoJSON coordinates, bbox, interval) are not allowed by every
  Lexicon implementation, so they are wrapped in objects.
"""

import json
import os
import re
import sys

import yaml

PREFIX = "nl.agroconnect.ecrop"
CORE = f"{PREFIX}.defs"
GEO = f"{PREFIX}.geo.defs"

GEO_SCHEMAS = {
    "CoordRefSysType", "JsonFgTimeType", "PositionType", "PointType", "LineStringType",
    "PolygonType", "MultiPolygonType", "PlotGeometryType", "LandingPage",
    "ConformanceDeclaration", "CollectionExtentType", "Collection", "Collections",
    "PlotFeatureProperties", "PlotFeatureTopLevel", "PlotFeature", "PlotFeatureCollection",
}

RECORDS = {  # record lexicon name -> OpenAPI schema used as record body
    "grower": "GrowerDetails",
    "supplier": "SupplierDetails",
    "contractor": "ContractorDetails",
    "productionLocation": "ProductionLocationDetails",
    "crop": "CropDetails",
    "plot": "PlotDetails",
    "task": "TaskDetails",
    "inboundDeliveryByGrower": "InboundDeliveryDetailsByGrower",
    "inboundDeliveryBySupplier": "InboundDeliveryDetails",
    "plotFeature": "PlotFeatureTopLevel",
    "footprintDeclaration": "FootprintDeclaration",
}

# Record properties that are not in the OpenAPI document (record name -> extra properties).
SOURCE_BLOB = {"type": "blob", "accept": ["application/json", "application/xml"], "maxSize": 10000000,
               "description": "Raw remote party response this record was extracted from."}
RECORD_EXTRA_PROPERTIES = {
    "plot": {"source": SOURCE_BLOB},
    "task": {"source": SOURCE_BLOB},
}

# Changes to shared definitions that are not in the OpenAPI document (def name -> change):
# Properties are named as in the OpenAPI document (type, not operationType: the reserved names are renamed later).
# - "after": property -> {name: schema}, extra properties inserted after that property;
# - "optional": properties no longer required;
# - "descriptions": property -> new description.
# The cultural practice hierarchy of farmapps/codelists (docs/proposals/operationtype-lexicon) describes an
# operation by its level-2 practice (CL293) and its technique (CL292); the operation type (CL127) becomes the
# legacy translation of that pair. Readers of older records keep finding operationType; writers may leave it out.
DEF_OVERRIDES = {
    "operationDetails": {
        "after": {"type": {"culturalPracticeDetail": {
            "type": "ref", "ref": "#codeType",
            "description": "What was done: the level-2 cultural practice, e.g. 402 Chemical weed control. Code list: "
                           "nl.agroconnect.codelist.culturalPracticeDetail (CL293), whose entries name their level-1 "
                           "practice (nl.agroconnect.codelist.culturalPractice, CL291). With technique it replaces "
                           "operationType."}}},
        "optional": ["type"],
        "descriptions": {
            "type": "The type of operation. Code list Id for arable farming: nl.agroconnect.codelist.operationType "
                    "(CL127). Legacy: an operation is described by "
                    "culturalPracticeDetail and technique; operationType is the CL127 code of that pair, written "
                    "for systems that still use CL127. Optional, but readers should expect older records to have "
                    "only operationType.",
            "technique": "How the practice was carried out, e.g. 1034 Full field spraying for the practice \"weed control\" "
                         "(spraying, row cultivation, manual hoeing, ...). Code list: "
                         "nl.agroconnect.codelist.operationTechnique (CL292), whose entries name the level-2 practices "
                         "(culturalPracticeDetail) they apply to.",
        },
    },
}


def apply_def_overrides(defs):
    for name, change in DEF_OVERRIDES.items():
        body = defs[name]
        props = body["properties"]
        for prop in [*change.get("after", {}), *change.get("optional", []), *change.get("descriptions", {})]:
            if prop not in props:
                raise ValueError(f"override of {name}.{prop}: no such property")
        for after, extra in change.get("after", {}).items():
            items = list(props.items())
            i = [k for k, _ in items].index(after) + 1
            if any(k in props for k in extra):
                raise ValueError(f"override of {name}: {list(extra)} clashes with an existing property")
            body["properties"] = props = dict(items[:i] + list(extra.items()) + items[i:])
        body["required"] = [r for r in body.get("required", []) if r not in change.get("optional", [])]
        for prop, desc in change.get("descriptions", {}).items():
            props[prop]["description"] = desc

# ---------------------------------------------------------------- code lists
# The AgroConnect code lists are published as atproto record lexicons, one per list
# (https://github.com/farmapps/codelists). Descriptions refer to the lists by their new NSID instead of the CLnnn ids
# of ecrop.yaml (nl.clNNN, nl.agroconnect.codelist.clNNN, ...). The table is tools/codelists.json (built by
# tools/build_codelists.py); a list without a lexicon keeps its CLnnn id. A CLnnn id that is not in the table fails
# the generation, so a new upstream reference forces an explicit choice.
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "codelists.json")) as _fh:
    _CODELIST_TABLE = json.load(_fh)
CODELISTS = {cl: entry["lexicon"] for cl, entry in _CODELIST_TABLE["lists"].items()}
CODELIST_PREFIX = _CODELIST_TABLE["prefix"]
# nl.cl044, nl.agroconnect.cl127, nl.agroconnect.codelist.cl020, nl.agrconnect.codelist.cl265 (sic), cl902
CODELIST_REF = re.compile(r"\b(?:nl\.(?:agr?o?connect\.)?(?:codelist\.)?)?[cC][lL](\d{3})\b")


def rename_codelists(text):
    def new_name(m):
        cl = f"CL{m.group(1)}"
        if cl not in CODELISTS:
            raise ValueError(f"code list {cl} ({m.group(0)!r}) is not in CODELISTS")
        return f"{CODELIST_PREFIX}.{CODELISTS[cl]} ({cl})" if CODELISTS[cl] else m.group(0)
    return CODELIST_REF.sub(new_name, text)


# ---------------------------------------------------------------- spaces and permission sets
# Proposal, see docs/spaces-proposal.md: a farm is an Atmosphere Group (org.atgrp, https://www.atmospheregroups.org)
# and the space types below are its eCrop modality spaces. Every record type is placed either in a space type or in
# the public repo; generation fails when a (new) record type is not placed, so the choice is always explicit.

PUBLIC_RECORDS = []  # record types for the public repo; none, presence is org.atgrp.about / org.atgrp.declaration

SPACES = {  # space type name -> declaration (collections are record names)
    "farm": {
        "description": "The operational eCrop data of one farm: the grower and the suppliers and contractors the farm "
                       "works with, production locations, plots and their geometry, crops, tasks and inbound "
                       "deliveries. A modality space of the farm's Atmosphere Group (org.atgrp): the space authority "
                       "is the farm's group DID, skey 'self', and access is granted per role by an org.atgrp.policy "
                       "(e.g. contractor read+write, supplier write). Farm-owned records are written by the group "
                       "account; contractors and suppliers write tasks and inbound deliveries into their own repo in "
                       "the space. Without a group host: the grower's own DID with a com.atproto.memberspace.policy.",
        "key": "any",
        "title": "eCrop farm data",
        "title:lang": {"nl": "eCrop bedrijfsgegevens"},
        "collections": ["grower", "supplier", "contractor", "productionLocation", "plot", "plotFeature", "crop", "task",
                        "inboundDeliveryByGrower", "inboundDeliveryBySupplier"],
    },
    "footprint": {
        "description": "Footprint declarations of one farm, shared with chain partners such as buyers and certifiers. "
                       "A modality space of the farm's Atmosphere Group, separate from the farm space because reading "
                       "a space is all-or-nothing: chain partners do not get access to the operational farm data. "
                       "Use skey 'self' for one space shared with all chain partners, or the DID of a recipient for a "
                       "space per recipient (unlisted in the group's space index).",
        "key": "any",
        "title": "eCrop footprint declarations",
        "title:lang": {"nl": "eCrop footprintverklaringen"},
        "collections": ["footprintDeclaration"],
    },
}

# Permission sets. Collections are record names, spaceType a SPACES name. Group membership itself is managed with the
# org.atgrp permission sets (e.g. org.atgrp.authManageMembers), which an app requests next to these.
PERMISSION_SETS = {
    "authGrower": {
        "title": "eCrop farm",
        "title:lang": {"nl": "eCrop bedrijf"},
        "detail": "Manage the farm's eCrop data and footprint declarations, create their spaces and set which roles "
                  "can access them.",
        "detail:lang": {"nl": "Beheer de eCrop-gegevens en footprintverklaringen van het bedrijf, maak de ruimtes "
                               "ervoor aan en bepaal welke rollen er toegang toe hebben."},
        "permissions": [
            {"resource": "space", "spaceType": "farm", "authority": "self", "manage": ["create", "update"]},
            {"resource": "space", "spaceType": "footprint", "authority": "self", "manage": ["create", "update"]},
        ],
    },
    "authFootprintReader": {
        "title": "eCrop footprint declarations (read only)",
        "title:lang": {"nl": "eCrop footprintverklaringen (alleen lezen)"},
        "detail": "Read the footprint declarations farms have shared with you.",
        "detail:lang": {"nl": "Lees de footprintverklaringen die bedrijven met je hebben gedeeld."},
        "permissions": [
            {"resource": "space", "spaceType": "footprint", "authority": "*", "action": ["read"]},
        ],
    },
}


def space_lexicons():
    """Space type declarations and permission sets as Lexicon documents."""
    placed = PUBLIC_RECORDS + [c for s in SPACES.values() for c in s["collections"]]
    missing = [r for r in RECORDS if r not in placed]
    double = {r for r in placed if placed.count(r) > 1}
    unknown = [r for r in placed if r not in RECORDS]
    if missing or double or unknown:
        raise ValueError(f"place every record type exactly once in PUBLIC_RECORDS or SPACES: missing={missing} "
                         f"double={sorted(double)} unknown={unknown}")
    docs = []
    for name, space in SPACES.items():
        main_def = {"type": "space", **space, "collections": [f"{PREFIX}.{c}" for c in space["collections"]]}
        docs.append(lexicon(f"{PREFIX}.{name}", {"main": main_def}))
    for name, pset in PERMISSION_SETS.items():
        permissions = []
        for p in pset["permissions"]:
            p = {"type": "permission", **p}
            if "spaceType" in p:
                p["spaceType"] = f"{PREFIX}.{p['spaceType']}"
            if "collection" in p:
                p["collection"] = [f"{PREFIX}.{c}" for c in p["collection"]]
            permissions.append(p)
        docs.append(lexicon(f"{PREFIX}.{name}", {"main": {"type": "permission-set", **pset,
                                                           "permissions": permissions}}))
    return docs


SCALE_FACTOR = {
    "type": "integer",
    "description": "Power of 10 exponent to apply to the integer value(s) of this object: "
                   "realValue = value * 10^scaleFactor. E.g. value 125 with scaleFactor -2 is 1.25.",
}


def def_name(schema_name):
    return schema_name[0].lower() + schema_name[1:]


def ref_name(schema_name):
    return def_name(schema_name)


class Converter:
    def __init__(self, spec):
        self.schemas = spec["components"]["schemas"]

    # ---------------------------------------------------------------- helpers
    def file_of(self, schema_name):
        return GEO if schema_name in GEO_SCHEMAS or schema_name in GEO_EXTRA else CORE

    def ref(self, schema_name, current_file, description=None):
        target = self.file_of(schema_name)
        r = f"#{ref_name(schema_name)}" if target == current_file else f"{target}#{ref_name(schema_name)}"
        out = {"type": "ref", "ref": r}
        if description:
            out["description"] = description
        return out

    @staticmethod
    def describe(schema):
        d = schema.get("description") or schema.get("title")
        return rename_codelists(d.replace("\r\n", "\n").strip()) if isinstance(d, str) else None

    @staticmethod
    def ref_target(schema):
        """Return the schema name for {$ref} or {allOf: [{$ref}]} shapes, else None."""
        if "$ref" in schema:
            return schema["$ref"].split("/")[-1]
        all_of = schema.get("allOf")
        if all_of and len(all_of) == 1 and "$ref" in all_of[0]:
            return all_of[0]["$ref"].split("/")[-1]
        return None

    def flatten(self, schema):
        """Merge allOf parts (recursively resolving $refs) into one object schema."""
        props, required, nullable = {}, [], []
        parts = [schema]
        while parts:
            part = parts.pop(0)
            if "$ref" in part:
                parts.insert(0, self.schemas[part["$ref"].split("/")[-1]])
                continue
            if "allOf" in part:
                parts[0:0] = part["allOf"]
            for k, v in part.get("properties", {}).items():
                props[k] = v
                if isinstance(v, dict) and v.get("nullable"):
                    nullable.append(k)
            required += [r for r in part.get("required", []) if r not in required]
        return props, required, nullable

    # ------------------------------------------------------------ conversion
    def field(self, schema, current_file):
        """Convert a property / items schema to a Lexicon field type."""
        desc = self.describe(schema) if "$ref" not in schema else None
        target = self.ref_target(schema)
        if target:
            return self.ref(target, current_file, desc)
        if "oneOf" in schema:
            raise ValueError(f"unhandled oneOf: {schema}")
        t = schema.get("type")
        if t is None and "enum" in schema:
            t = "string"
        if t is None and not schema.get("properties"):
            out = {"type": "unknown"}
        elif t == "object" or "properties" in schema:
            out = self.object(schema, current_file)
        elif t == "array":
            out = {"type": "array", "items": self.field(schema["items"], current_file)}
            if "minItems" in schema:
                out["minLength"] = schema["minItems"]
            if "maxItems" in schema:
                out["maxLength"] = schema["maxItems"]
        elif t == "boolean":
            out = {"type": "boolean"}
        elif t == "integer" or (t == "number" and schema.get("format") in ("int32", "int64")):
            out = {"type": "integer"}
            for k in ("minimum", "maximum"):
                if k in schema:
                    out[k] = schema[k]
        elif t == "number":
            # Floats are handled by the containing object (see object()).
            out = {"type": "integer"}
        elif t == "string":
            out = {"type": "string"}
            fmt = schema.get("format")
            if fmt == "date-time":
                out["format"] = "datetime"
            elif fmt == "uri":
                out["format"] = "uri"
            if "enum" in schema:
                if len(schema["enum"]) == 1:
                    out["const"] = schema["enum"][0]
                else:
                    out["knownValues"] = schema["enum"]
            if "minLength" in schema:
                out["minLength"] = schema["minLength"]
            if "default" in schema:
                out["default"] = schema["default"]
            notes = []
            if fmt and fmt not in ("date-time", "uri"):
                notes.append(f"Format: {fmt}.")
            if schema.get("pattern") and "format" not in out:
                notes.append(f"Pattern: {schema['pattern']}")
            if notes:
                desc = " ".join(([desc] if desc else []) + notes)
        else:
            raise ValueError(f"unhandled schema type {t}: {schema}")
        if desc and "description" not in out:
            out = {"type": out.pop("type"), "description": desc, **out}
        return out

    def object(self, schema, current_file):
        props, required, nullable = self.flatten(schema)
        out = {"type": "object"}
        desc = self.describe(schema)
        if desc:
            out["description"] = desc
        properties = {}
        floats = []
        for name, p in props.items():
            if isinstance(p, dict) and p.get("type") == "number" and p.get("format") not in ("int32", "int64"):
                floats.append(name)
                f = self.field(p, current_file)
                f["description"] = ((f.get("description", "") + " ").lstrip() +
                                    "Integer mantissa, scaled by scaleFactor (originally a float).")
                properties[name] = f
            else:
                properties[name] = self.field(p, current_file)
        if floats:
            # scaleFactor is required when a scaled value is required, otherwise it defaults to 0.
            if any(f in required for f in floats):
                properties["scaleFactor"] = dict(SCALE_FACTOR)
                required = required + ["scaleFactor"]
            else:
                properties["scaleFactor"] = dict(SCALE_FACTOR, default=0)
        # Optional + nullable is redundant in Lexicon: absence already means "no value".
        nullable = [n for n in nullable if n in required]
        if required:
            out["required"] = required
        if nullable:
            out["nullable"] = nullable
        out["properties"] = properties
        return out

    def named(self, name, current_file):
        """Convert a component schema into a named def."""
        s = self.schemas[name]
        if name in OVERRIDES:
            return OVERRIDES[name](self, s, current_file)
        if s.get("type") == "array":
            return self.field(s, current_file)
        if "properties" in s or "allOf" in s or s.get("type") == "object":
            return self.object(s, current_file)
        return self.field(s, current_file)


# ------------------------------------------------------------------ overrides
# Schemas whose OpenAPI shape cannot be expressed 1:1 in Lexicon.

def _characteristic(conv, s, f):
    """allOf + oneOf of value properties -> one object with optional value fields."""
    base, value_options = s["allOf"]
    merged = {"properties": dict(base["properties"]), "required": base["required"]}
    names = []
    for option in value_options["oneOf"]:
        merged["properties"].update(option["properties"])
        names += list(option["properties"])
    obj = conv.object(merged, f)
    obj["description"] = (conv.describe(s) or "") + \
        f". Exactly one of {', '.join(names)} must be present."
    return obj


def _position(conv, s, f):
    return {
        "type": "object",
        "description": "A position (GeoJSON [x, y] or [x, y, z]) as integers. The order and meaning of the axes "
                       "depend on the CRS (CRS84: x=lon, y=lat; EPSG:28992: x, y in meters). The real coordinate "
                       "value is value * 10^scaleFactor, where scaleFactor is set on the enclosing geometry.",
        "required": ["x", "y"],
        "properties": {
            "x": {"type": "integer", "description": "First axis, scaled by scaleFactor of the geometry."},
            "y": {"type": "integer", "description": "Second axis, scaled by scaleFactor of the geometry."},
            "z": {"type": "integer", "description": "Optional third axis, scaled by scaleFactor of the geometry."},
        },
    }


def _geometry(kind, coordinates, description):
    def build(conv, s, f):
        return {
            "type": "object",
            "description": description,
            "required": ["type", "scaleFactor", "coordinates"],
            "properties": {
                "type": {"type": "string", "const": kind},
                "scaleFactor": dict(SCALE_FACTOR, description=SCALE_FACTOR["description"] +
                                    " Applies to every coordinate of this geometry, e.g. -7 for CRS84 degrees."),
                "coordinates": coordinates,
            },
        }
    return build


def plot_geometry_union(conv, f, description):
    """PlotGeometryType (oneOf + discriminator) as an inline union: Lexicon does not allow named union defs."""
    return {
        "type": "union",
        "description": description,
        "refs": [conv.ref("PolygonType", f)["ref"], conv.ref("MultiPolygonType", f)["ref"]],
        "closed": True,
    }


def _json_fg_time(conv, s, f):
    return {
        "type": "object",
        "description": "JSON-FG time: an instant (date or timestamp) and/or an interval.",
        "properties": {
            "date": conv.ref("DateType", f),
            "timestamp": conv.ref("DateTimeType", f),
            "interval": {"type": "ref", "ref": "#timeIntervalType"},
        },
    }


def _collection_extent(conv, s, f):
    return {
        "type": "object",
        "properties": {
            "spatial": {
                "type": "object",
                "properties": {
                    "bbox": {"type": "array", "items": {"type": "ref", "ref": "#bboxType"}},
                    "crs": {"type": "string", "format": "uri",
                            "default": "http://www.opengis.net/def/crs/OGC/1.3/CRS84"},
                },
            },
            "temporal": {
                "type": "object",
                "properties": {
                    "interval": {"type": "array", "items": {"type": "ref", "ref": "#timeIntervalType"}},
                    "trs": {"type": "string", "format": "uri",
                            "default": "http://www.opengis.net/def/crs/OGC/0/GregorianDateTime"},
                },
            },
        },
    }


def _plot_feature_properties(conv, s, f):
    """Without plotId: the server assigned PrimaryId of the plot is replaced by the plotFeature.plot relation."""
    obj = conv.object({"properties": {k: v for k, v in s["properties"].items() if k != "plotId"},
                       "required": [r for r in s.get("required", []) if r != "plotId"]}, f)
    obj["description"] = ("The \"properties\" member of a plot feature: essential plot business attributes (name, area) "
                          "plus the flat entryPoint and abLine geometries. The OpenAPI plotId is not included: the plot is "
                          "referenced by the AT-URI in the plot property of the plotFeature record.")
    return obj


def _feature(conv, s, f):
    """id: string|number -> string; featureType: string|string[] -> string[]; place/geometry -> union."""
    obj = conv.object({"allOf": [{"properties": {k: v for k, v in s["allOf"][0]["properties"].items()
                                                 if k not in ("id", "featureType", "place", "geometry")},
                                  "required": s["allOf"][0]["required"]},
                                 s["allOf"][1]]}, f)
    props = s["allOf"][0]["properties"]
    new = {}
    for k in props:
        if k == "id":
            new[k] = {"type": "string", "description": "Feature id (a number id is represented as its decimal string)."}
        elif k == "featureType":
            new[k] = {"type": "array", "items": {"type": "string"},
                      "description": "Feature type(s); a single type is a one element array."}
        elif k in ("place", "geometry"):
            new[k] = plot_geometry_union(conv, f, conv.describe(props[k]) +
                                          " Plot geometry types: Polygon or MultiPolygon.")
        else:
            new[k] = obj["properties"][k]
    new.update({k: v for k, v in obj["properties"].items() if k not in new})
    obj["properties"] = new
    obj["nullable"] = ["geometry"]
    return obj


def _feature_collection(conv, s, f):
    obj = conv.object({"allOf": [{"properties": {k: v for k, v in s["allOf"][0]["properties"].items()
                                                 if k != "featureType"},
                                  "required": s["allOf"][0]["required"]},
                                 s["allOf"][1]]}, f)
    obj["properties"]["featureType"] = {"type": "array", "items": {"type": "string"},
                                        "description": "Feature type(s); a single type is a one element array."}
    return obj


def _json_patch(conv, s, f):
    return {
        "type": "array",
        "description": conv.describe(s),
        "minLength": 1,
        "items": {"type": "ref", "ref": "#jsonPatchOperation"},
    }


# Schemas that cannot be a named def and are inlined where they are used.
INLINED = {"PlotGeometryType"}

OVERRIDES = {
    "CharacteristicType": _characteristic,
    "PositionType": _position,
    "PointType": _geometry("Point", {"type": "ref", "ref": "#positionType"}, "GeoJSON Point."),
    "LineStringType": _geometry("LineString",
                                {"type": "array", "minLength": 2, "items": {"type": "ref", "ref": "#positionType"}},
                                "GeoJSON LineString."),
    "PolygonType": _geometry("Polygon",
                             {"type": "array", "minLength": 1, "items": {"type": "ref", "ref": "#linearRingType"}},
                             "GeoJSON Polygon. The first ring is the exterior boundary (counterclockwise), "
                             "every following ring is a hole (clockwise)."),
    "MultiPolygonType": _geometry("MultiPolygon",
                                  {"type": "array", "items": {"type": "ref", "ref": "#polygonCoordinatesType"}},
                                  "GeoJSON MultiPolygon."),
    "JsonFgTimeType": _json_fg_time,
    "CollectionExtentType": _collection_extent,
    "PlotFeatureProperties": _plot_feature_properties,
    "PlotFeatureTopLevel": _feature,
    "PlotFeature": _feature,
    "PlotFeatureCollection": _feature_collection,
    "JsonPatch": _json_patch,
}

# Helper defs that do not exist in the OpenAPI document (needed to avoid nested arrays / null items).
GEO_EXTRA = {
    "linearRingType": {
        "type": "object",
        "description": "A closed LineString with four or more positions; the first and last position are identical.",
        "required": ["positions"],
        "properties": {"positions": {"type": "array", "minLength": 4, "items": {"type": "ref", "ref": "#positionType"}}},
    },
    "polygonCoordinatesType": {
        "type": "object",
        "description": "The rings of one polygon of a MultiPolygon: exterior ring first, then the holes.",
        "required": ["rings"],
        "properties": {"rings": {"type": "array", "minLength": 1, "items": {"type": "ref", "ref": "#linearRingType"}}},
    },
    "bboxType": {
        "type": "object",
        "description": "Bounding box [minx, miny, maxx, maxy] or [minx, miny, minz, maxx, maxy, maxz] as integers; "
                       "real value = value * 10^scaleFactor.",
        "required": ["values", "scaleFactor"],
        "properties": {
            "values": {"type": "array", "minLength": 4, "maxLength": 6, "items": {"type": "integer"}},
            "scaleFactor": dict(SCALE_FACTOR),
        },
    },
    "timeIntervalType": {
        "type": "object",
        "description": "Time interval; an absent start or end means the interval is open at that side "
                       "(null in the OpenAPI [start, end] array).",
        "properties": {
            "start": {"type": "string", "description": "Date or datetime of the start of the interval."},
            "end": {"type": "string", "description": "Date or datetime of the end of the interval."},
        },
    },
}

CORE_EXTRA = {
    "jsonPatchOperation": {
        "type": "object",
        "description": "One RFC 6902 JSON Patch operation. 'value' is required for add, replace and test; "
                       "'from' is required for move and copy.",
        "required": ["op", "path"],
        "properties": {
            "op": {"type": "string", "knownValues": ["add", "remove", "replace", "move", "copy", "test"]},
            "path": {"type": "string"},
            "from": {"type": "string"},
            "value": {"type": "unknown"},
        },
    },
}


def renamed(owner, name, field):
    """Lexicon style: avoid the reserved field names `type` and `id`. Returns the new name or None."""
    if name == "id":
        if field.get("ref", "").endswith("#primaryIdType"):
            return "primaryId"
        for key, new in (("worker", "workerId"), ("collection", "collectionId"), ("eature", "featureId"),
                         ("footprint", "declarationId")):
            if key in owner:
                return new
    if name == "type":
        if "const" in field:
            return "geoJsonType"
        for key, new in (("problemDetails", "problemType"), ("link", "mediaType"), ("plot", "plotType"),
                         ("operation", "operationType"), ("llocation", "allocationType"),
                         ("equipment", "equipmentType"), ("fertilizer", "fertilizerType"),
                         ("energy", "energyType"), ("waterConsumption", "waterConsumptionType"),
                         ("additionalProduct", "additionalProductType")):
            if key in owner:
                return new
    if name in ("id", "type"):
        raise ValueError(f"no rename rule for {owner}.{name}")
    return None


def rename_reserved(owner, schema):
    """Recursively rename reserved field names in an object schema (and nested objects/arrays)."""
    if schema.get("type") == "array":
        rename_reserved(owner, schema["items"])
    if schema.get("type") == "record":
        rename_reserved(owner, schema["record"])
    if schema.get("type") != "object":
        return
    new_props = {}
    for name, field in schema["properties"].items():
        rename_reserved(owner, field)
        new = renamed(owner, name, field)
        if new:
            note = f"(OpenAPI property name: '{name}')"
            field["description"] = f"{field['description']} {note}" if field.get("description") else note
            for key in ("required", "nullable"):
                if key in schema:
                    schema[key] = [new if n == name else n for n in schema[key]]
        new_props[new or name] = field
    schema["properties"] = new_props


def lexicon(nsid, defs, description=None):
    for name, d in defs.items():
        rename_reserved(nsid.split(".")[-1] if name == "main" else name, d)
    doc = {"lexicon": 1, "id": nsid}
    if description:
        doc["description"] = description
    doc["defs"] = defs
    return doc


def write(out_dir, doc):
    path = os.path.join(out_dir, *doc["id"].split(".")) + ".json"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        json.dump(doc, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    return path


PATH_OPERATIONS = ("get", "post", "put", "patch")  # DELETE has no body schema to identify the resource


def operation_records(spec, op, schema_records):
    """The record types an operation reads or writes, found through its request / 2xx response schemas."""
    comps = spec["components"]
    found, todo = set(), [op.get("requestBody", {}),
                          {k: v for k, v in op.get("responses", {}).items() if str(k).startswith("2")}]
    while todo:
        o = todo.pop()
        if isinstance(o, list):
            todo += o
        elif isinstance(o, dict):
            ref = o.get("$ref", "")
            if "/schemas/" in ref:
                name = ref.split("/")[-1]
                if name in schema_records:
                    found.add(schema_records[name])
            elif ref:
                _, _, kind, name = ref.split("/")
                todo.append(comps[kind][name])
            else:
                todo += o.values()
    return found


def derive_relations(spec):
    """Derive the relations between the record types from the hierarchy in the API paths.

    A path /growers/{growerSchemeId}/{growerId}/plots/... makes `grower` a parent of `plot`:
    - write operations (POST/PUT/PATCH) relate the resource to every ancestor in the path;
      GET operations only to the immediate parent (a GET through a longer path is a filtered view);
    - when the child also has a root collection (e.g. /growers) the relation is an association:
      an optional array of AT-URIs (`suppliers`); otherwise a single AT-URI (`grower`);
    - a single relation is required when the parent is in every path of the resource.
    Returns {record: {property: (parent record, is_array, required, [path patterns])}}.
    """
    schemas = spec["components"]["schemas"]
    schema_records = {details: rec for rec, details in RECORDS.items()}
    for name, s in schemas.items():  # wrappers: allOf [PrimaryId, <Details>]
        refs = [p.get("$ref", "").split("/")[-1] for p in s.get("allOf", [])]
        if "PrimaryId" in refs:
            for r in refs:
                if r in schema_records:
                    schema_records[name] = schema_records[r]

    paths_of = {}    # record -> [(parents, path)]
    has_root = set()
    for path, ops in spec["paths"].items():
        segments = path.strip("/").split("/")
        last_collection = max(i for i, s in enumerate(segments) if not s.startswith("{"))
        ancestors = [s[1:-3] for s in segments[:last_collection] if s.startswith("{") and s.endswith("Id}")
                     and not s.endswith("SchemeId}")]
        ancestors = [a for a in ancestors if a in RECORDS]
        for method, op in ops.items():
            if method not in PATH_OPERATIONS:
                continue
            for rec in operation_records(spec, op, schema_records):
                parents = ancestors if method != "get" else ancestors[-1:]
                if not ancestors:
                    has_root.add(rec)
                collection = "/".join(segments[:last_collection + 1])
                pattern = "/" + re.sub(r"\{(\w+)SchemeId\}/\{\1Id\}", r"{\1}", collection)
                paths_of.setdefault(rec, []).append((parents, pattern))

    relations = {}
    for rec, entries in paths_of.items():
        for parent in dict.fromkeys(p for parents, _ in entries for p in parents):
            used = [path for parents, path in entries if parent in parents]
            is_array = rec in has_root
            required = not is_array and len(used) == len(entries)
            prop = parent + "s" if is_array else parent
            relations.setdefault(rec, {})[prop] = (parent, is_array, required, used)
    return relations


# Derived relations that are left out, with the reason (record, property).
EXCLUDED_RELATIONS = {
    # The supplier-grower and contractor-grower associations (/suppliers/{s}/growers, /contractors/{c}/growers) are
    # represented by org.atgrp.membership records with a supplier or contractor role in the farm group, see
    # docs/spaces-proposal.md. Keeping them as relations too would give two sources of truth.
    ("grower", "suppliers"): "org.atgrp.membership with the supplier role",
    ("grower", "contractors"): "org.atgrp.membership with the contractor role",
}

# Relations that are not expressed by nested API paths: record -> {property: (parent, is_array, required, description)}.
EXTRA_RELATIONS = {
    "plotFeature": {
        "plot": ("plot", False, False,
                 f"AT-URI of the {PREFIX}.plot record this feature belongs to. Replaces the OpenAPI properties.plotId "
                 "(the plot's server assigned id). The reference runs from feature to plot only: the features of a "
                 "plot are found by a backlink query on this property (OpenAPI: GET /collections/plots/items with the "
                 "plotSchemeId and plotId query parameters)."),
    },
}


def relation_field(parent, is_array, paths, description=None):
    uri = {"type": "string", "format": "at-uri"}
    what = f"{PREFIX}.{parent} record"
    desc = description or (
        f"AT-URI{'s' if is_array else ''} of the {what}{'s' if is_array else ''} "
        f"{'this record is associated with' if is_array else 'that is the parent of this record'} "
        f"in the API path hierarchy. "
        f"Derived from the API paths: {'; '.join(dict.fromkeys(paths))}.")
    if is_array:
        return {"type": "array", "description": desc, "items": uri}
    return {**uri, "description": desc}


def main(spec_path, out_dir):
    with open(spec_path) as fh:
        spec = yaml.safe_load(fh)
    conv = Converter(spec)
    version = spec["info"]["version"]

    core, geo = {}, {}
    for name in conv.schemas:
        if name in INLINED:
            continue
        target = core if conv.file_of(name) == CORE else geo
        target[def_name(name)] = conv.named(name, conv.file_of(name))
    core.update(CORE_EXTRA)
    geo.update(GEO_EXTRA)
    apply_def_overrides(core)

    written = [
        write(out_dir, lexicon(CORE, core, f"Shared types of the AgroConnect eCrop API {version} (converted from OpenAPI).")),
        write(out_dir, lexicon(GEO, geo, f"Geo (GeoJSON / JSON-FG / OGC API Features) types of the AgroConnect eCrop API {version}.")),
    ]
    relations = derive_relations(spec)
    for rec, schema_name in RECORDS.items():
        nsid = f"{PREFIX}.{rec}"
        body = conv.named(schema_name, nsid)
        desc = body.pop("description", None) or conv.describe(conv.schemas[schema_name]) or \
            f"A {rec} record (OpenAPI schema {schema_name})."
        body["properties"].update(RECORD_EXTRA_PROPERTIES.get(rec, {}))
        rec_relations = {prop: (parent, is_array, required, paths, None)
                         for prop, (parent, is_array, required, paths) in relations.get(rec, {}).items()
                         if (rec, prop) not in EXCLUDED_RELATIONS}
        rec_relations.update({prop: (parent, is_array, required, [], desc)
                              for prop, (parent, is_array, required, desc) in EXTRA_RELATIONS.get(rec, {}).items()})
        for prop, (parent, is_array, required, paths, rel_desc) in rec_relations.items():
            if prop in body["properties"]:
                raise ValueError(f"relation property {rec}.{prop} clashes with an existing property")
            body["properties"][prop] = relation_field(parent, is_array, paths, rel_desc)
            if required:
                body["required"] = body.get("required", []) + [prop]
        main_def = {"type": "record", "description": desc, "key": "tid", "record": body}
        written.append(write(out_dir, lexicon(nsid, {"main": main_def})))
    for doc in space_lexicons():
        written.append(write(out_dir, doc))
    for p in written:
        print(p)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
