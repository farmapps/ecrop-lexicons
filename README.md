# eCrop atproto Lexicons

atproto Lexicons for the [AgroConnect eCrop API](https://github.com/AgroConnectNL/eCrop/blob/main/openapi/ecrop.yaml)
(OpenAPI 1.1.0, eCrop standard 1.0.2; upstream `main` as of 2026-11-06), generated from `openapi/ecrop.yaml`.

| Lexicon | Contents |
|---|---|
| `nl.agroconnect.ecrop.defs` | All business / shared schemas as named defs (ids, code, measure, characteristic, address, party, crop, plot, task, operation, allocation, product, substance, nutrient, equipment, worker, footprint declaration sections, problem details, link, JSON Patch, …) |
| `nl.agroconnect.ecrop.geo.defs` | GeoJSON / JSON-FG / OGC API Features schemas (position, point, lineString, polygon, multiPolygon, plot feature (collection), collection, extent, …) |
| `nl.agroconnect.ecrop.grower` `.supplier` `.contractor` `.productionLocation` `.crop` `.plot` `.task` `.inboundDeliveryByGrower` `.inboundDeliveryBySupplier` `.plotFeature` `.footprintDeclaration` | Record types (`key: tid`) for the API resources. The record body is the `*Details` schema (`FootprintDeclaration` as is); the server-assigned `PrimaryId` is replaced by the record's AT-URI. |
| `nl.agroconnect.ecrop.farm` `.footprint` | Space type declarations (proposal). |
| `nl.agroconnect.ecrop.authGrower` `.authFootprintReader` | Permission sets (proposal). |

The space types and permission sets are a proposal, see [docs/spaces-proposal.md](docs/spaces-proposal.md): a farm
is an [Atmosphere Group](https://www.atmospheregroups.org) and these are its eCrop spaces.

Def names are the OpenAPI schema names in lowerCamelCase (`MeasureType` → `#measureType`).

## Mapping rules

**Floats → integers + `scaleFactor`.** The atproto data model has no floats. Each float property becomes an
integer, and the object that contains it gets an integer `scaleFactor`: the exponent of a power of 10,
so `realValue = value × 10^scaleFactor`.

| Schema | Scaled fields | `scaleFactor` |
|---|---|---|
| `measureType` | `content` | required |
| `plantSpecies` | `percentageInMix` | optional, default 0 |
| `pointType`, `lineStringType`, `polygonType`, `multiPolygonType` | every coordinate | required, one per geometry |
| `bboxType` | `values` | required |

Example: `{"content": 0.9, "unitCode": …}` → `{"content": 9, "scaleFactor": -1, "unitCode": …}`.

**No nested arrays.** Not every Lexicon implementation supports nested arrays, so they are wrapped in objects:

| OpenAPI | Lexicon |
|---|---|
| position `[x, y, z?]` | `positionType {x, y, z?}` |
| Polygon `coordinates: [[pos]]` | `coordinates: [linearRingType {positions: [positionType]}]` |
| MultiPolygon `coordinates: [[[pos]]]` | `coordinates: [polygonCoordinatesType {rings: [linearRingType]}]` |
| extent `bbox: [[n]]` | `bbox: [bboxType {values: [int], scaleFactor}]` |
| `interval: [start\|null, end\|null]` | `timeIntervalType {start?, end?}` |

**oneOf / unions.**
- `PlotGeometryType` (Polygon | MultiPolygon) becomes an inline closed `union` on `place` and `geometry`, with `$type` as the discriminator. Lexicon does not allow a union as a named def.
- `CharacteristicType` value `oneOf` becomes optional `stringValue` … `measureValue` fields. "Exactly one of them" is stated in the description, because Lexicon cannot enforce it.
- Feature `id` (string | number) becomes a string. `featureType` (string | string[]) becomes string[].

**Reserved field names.** The goat linter flags `type` and `id`, so they are renamed. The original name is noted in
each field's description ("OpenAPI property name: …"):

| OpenAPI | Lexicon |
|---|---|
| `id` (PrimaryId) | `primaryId` |
| `FootprintDeclaration.id` / `Collection.id` / feature `id` | `declarationId` / `collectionId` / `featureId` |
| GeoJSON `type` (`Point`, `Feature`, …) | `geoJsonType` (`const`) |
| `type` of plot / operation / allocation / equipment / problem / link | `plotType` / `operationType` / `allocationType` / `equipmentType` / `problemType` / `mediaType` |
| `type` of fertilizer application / energy production and consumption / water consumption / additional product application | `fertilizerType` / `energyType` / `waterConsumptionType` / `additionalProductType` |

**Other.**
- `allOf` is flattened.
- `enum` becomes `knownValues`, or `const` when there is a single value.
- `date-time` becomes `format: datetime`, `uri` becomes `format: uri`, and `NsidType` becomes `format: nsid`.
- Formats and patterns Lexicon has no equivalent for (date, time, uuid, year pattern) are kept in the description.
- Primitive and enum schemas (`dateType`, `plotType`, …) are named `string` / `integer` defs, referenced with `ref`.
- `nullable` is kept only on required fields (`plotFeature.geometry`). Optional + nullable is redundant in Lexicon.
- `uniqueItems` and string `pattern` cannot be expressed in Lexicon.
- Record properties that are not in the OpenAPI document are added through `RECORD_EXTRA_PROPERTIES` in the
  generator: `plot.source` and `task.source`, an optional blob with the raw remote party response the record was extracted from.
- **The cultural practice of an operation.** `DEF_OVERRIDES` in the generator changes `operationDetails`: an optional
  `culturalPracticeDetail` (the level-2 practice, CL293) is added after `operationType`, `technique` is documented as
  the operation technique (CL292), and `operationType` (CL127) is no longer required. Following the operation type
  proposal of [farmapps/codelists](https://github.com/farmapps/codelists), an operation is described by its practice
  and technique; CL127 is their legacy translation, which writers may still add. Readers must accept operations
  without `operationType`, and should expect older records to have only that.
- **Code lists.** The AgroConnect code lists are referred to by their lexicon NSID from
  [farmapps/codelists](https://github.com/farmapps/codelists), not by the CLnnn ids of `ecrop.yaml`. The table is
  [tools/codelists.json](tools/codelists.json), built from a codelists checkout by `tools/build_codelists.py`:
  - descriptions: `nl.cl405` becomes `nl.agroconnect.codelist.soilTextureClass (CL405)`;
  - records (`openapi2record.py`): `listId` and `schemeId` become the lexicon NSID, and the code becomes the
    record key of the entry: `{"listId": "nl.agroconnect.codelist.cl020", "content": "MTK"}` becomes
    `{"listId": "nl.agroconnect.codelist.unit", "content": "m2"}`. Only the unit (CL020) and nutrient (CL363)
    lists have record keys that differ from their codes;
  - CL962 (equipment type) is not in farmapps/codelists yet and keeps its id.

## Relations

The API paths nest resources (`/growers/{grower}/plots/{plot}/tasks`). The generator turns that hierarchy into
explicit relation properties on the records. Each one holds the AT-URI (`format: at-uri`) of the related record:

| Record | Relation | Kind |
|---|---|---|
| `plot`, `crop`, `productionLocation`, `inboundDeliveryByGrower` | `grower` | required |
| `inboundDeliveryBySupplier` | `supplier`, `grower` | required |
| `task` | `grower` | required |
| `task` | `plot`, `crop`, `productionLocation`, `contractor` | optional, depending on the path the task was registered through |
| `plotFeature` | `plot` | optional, declared by hand (see below) |

Derivation rules (`derive_relations` in the generator):
- **Which parents count.** Write operations (POST/PUT/PATCH) relate the resource to every ancestor in the path. A GET
  only relates it to the immediate parent, because a GET through a longer path is a filtered view.
  `GET /contractors/{c}/growers/{g}/plots` therefore does not give a plot a contractor.
- **Single or array.** When the child also has its own root collection (`/growers`), the relation is an association
  between independent parties: an optional array named after the parent in the plural. Otherwise it is a single
  AT-URI named after the parent.
- **Required or optional.** A single relation is required when the parent appears in every path of the resource.
- Each relation's description lists the paths it was derived from. New upstream paths are picked up on regeneration.
- **Excluded.** `EXCLUDED_RELATIONS` leaves derived relations out. `grower.suppliers` and `grower.contractors`
  (from `/suppliers/{s}/growers` and `/contractors/{c}/growers`) are excluded: in the
  [spaces proposal](docs/spaces-proposal.md) these associations are `org.atgrp.membership` records with a supplier or
  contractor role in the farm's Atmosphere Group.

`plotFeature.plot` is not derived from a nested path. It replaces the OpenAPI `properties.plotId`, the plot's
server-assigned id, which does not exist in the records (a plot is identified by its AT-URI). As upstream, the
reference runs one way only: the features of a plot are found by a backlink query on `plotFeature.plot` (OpenAPI:
`GET /collections/plots/items?plotSchemeId=…&plotId=…`). Hand-declared relations live in `EXTRA_RELATIONS` in the
generator. `plotId` is therefore removed from `geo.defs#plotFeatureProperties`.

Not covered, because no path nests them: `footprintDeclaration`, `supplier` and `contractor`.

## Tools

```sh
# regenerate the lexicons
python3 tools/openapi2lexicon.py openapi/ecrop.yaml lexicons

# convert an eCrop JSON payload into a record (scales floats, reshapes geometry, renames fields, maps code lists)
python3 tools/openapi2record.py lexicons nl.agroconnect.ecrop.plot payload.json \
  grower=at://did:plc:.../nl.agroconnect.ecrop.grower/3k...

# rebuild tools/codelists.json from a checkout of https://github.com/farmapps/codelists
python3 tools/build_codelists.py ../codelists

# test: goat lint + parse, validate all OpenAPI examples as records, negative tests
GOAT=/path/to/goat tests/run.sh
```

`tests/run.sh` needs [goat](https://github.com/bluesky-social/goat), `jq` and Python 3 with PyYAML.
`examples/openapi/` holds the examples taken from the OpenAPI document. `examples/records/` holds them converted to
records, and `examples/map.tsv` says which record type each example is validated against and which relation
URIs (placeholders in `did:example:farm`) are added to it.

The examples in `ecrop.yaml` use placeholder or invented codes (`"string"`, `CLAY`, `SPRAYING`). The records use real
codes from the code lists instead: [examples/codes.json](examples/codes.json) maps each one to a record key, or to a
code in another list when the example put it in the wrong one (`RAINWATER` in CL271 becomes `waterType/RAIN`). It is
applied with `openapi2record.py --codes`; `examples/openapi/` stays as upstream. Six codes have no equivalent in the
code lists and are kept: the footprint question codes (`GREENHOUSE_AREA`, `GROWING_PERIOD`, `GROWING_SYSTEM`,
`TRANSPORT_DISTANCE`, `WASTE_TREATMENT`) and the additional product type `PACKAGING` (see `notMapped`).
