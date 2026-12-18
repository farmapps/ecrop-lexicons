#!/usr/bin/env bash
# Regenerate the lexicons from openapi/ecrop.yaml and test them with goat:
#  1. goat lex lint   - schema syntax, best practices and style
#  2. goat lex parse  - schema parsing
#  3. goat lex validate - every OpenAPI example, converted to a record, must be valid
#  4. negative tests  - records that violate the data model must be rejected
# Usage: GOAT=/path/to/goat tests/run.sh
set -uo pipefail
cd "$(dirname "$0")/.."
GOAT=${GOAT:-goat}
LEX=lexicons
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
fail=0
ok()  { echo "PASS $*"; }
bad() { echo "FAIL $*"; fail=1; }

rm -rf "$LEX"
python3 -I tools/openapi2lexicon.py openapi/ecrop.yaml "$LEX" >/dev/null || { echo "generation failed"; exit 1; }

"$GOAT" lex lint "$LEX" >"$TMP/lint" 2>&1 && ok "goat lex lint" || { cat "$TMP/lint"; bad "goat lex lint"; }
"$GOAT" lex parse $(find "$LEX" -name '*.json') >"$TMP/parse" 2>&1 && ok "goat lex parse" || { cat "$TMP/parse"; bad "goat lex parse"; }

# Positive: converted OpenAPI examples (list examples are split into their items).
mkdir -p examples/records
while IFS=$'\t' read -r ex nsid rels; do
  src=examples/openapi/$ex.json
  if [ "$(jq -r type "$src")" = array ]; then
    n=$(jq length "$src")
    for i in $(seq 0 $((n - 1))); do
      jq ".[$i]" "$src" >"$TMP/item.json"
      python3 -I tools/openapi2record.py --codes examples/codes.json "$LEX" "$nsid" "$TMP/item.json" $rels >"examples/records/${ex}_$i.json" 2>/dev/null
      "$GOAT" lex validate -c "$LEX" "examples/records/${ex}_$i.json" >/dev/null 2>&1 \
        && ok "validate $ex[$i] as $nsid" || bad "validate $ex[$i] as $nsid"
    done
  else
    python3 -I tools/openapi2record.py --codes examples/codes.json "$LEX" "$nsid" "$src" $rels >"examples/records/$ex.json" 2>/dev/null
    "$GOAT" lex validate -c "$LEX" "examples/records/$ex.json" >/dev/null 2>&1 \
      && ok "validate $ex as $nsid" || bad "validate $ex as $nsid"
  fi
done <examples/map.tsv

# Positive: an operation described by its practice (CL293) and technique (CL292), without the legacy CL127 type.
positive() {  # name, base record, jq filter
  jq "$3" "examples/records/$2.json" >"$TMP/pos.json"
  "$GOAT" lex validate -c "$LEX" "$TMP/pos.json" >"$TMP/pos.out" 2>&1 && ok "accepts $1" || { cat "$TMP/pos.out"; bad "accepts $1"; }
}
positive "operation without operationType" taskRequest '.operations[0] |= (del(.operationType)
  | .culturalPracticeDetail = {content: "499", listId: "nl.agroconnect.codelist.culturalPracticeDetail"}
  | .technique = {content: "1034", listId: "nl.agroconnect.codelist.operationTechnique"})'

# Negative: must be rejected.
negative() {  # name, base record, jq filter
  jq "$3" "examples/records/$2.json" >"$TMP/neg.json"
  if "$GOAT" lex validate -c "$LEX" "$TMP/neg.json" >"$TMP/neg.out" 2>&1; then
    bad "accepted $1"
  else
    ok "rejects $1: $(grep '^error' "$TMP/neg.out")"
  fi
}
negative "float value"           plot_200 '.area.content = 1.5'
negative "missing scaleFactor"   plot_200 'del(.area.scaleFactor)'
negative "wrong field type"      plot_200 '.plotType = 5'
negative "missing required"      grower_200 'del(.name)'
negative "invalid datetime"      taskRequest '.startDateTime = "12-03-2025"'
negative "practice not a code"   taskRequest '.operations[0].culturalPracticeDetail = "499"'
negative "wrong geometry union"  plotFeatureTopLevel_200_rfc7946 '.geometry["$type"] = "nl.agroconnect.ecrop.geo.defs#pointType"'
negative "ring too short"        plotFeatureTopLevel_200_rfc7946 '.geometry.coordinates[0].positions |= .[0:3]'
negative "missing required relation" plot_200 'del(.grower)'
negative "relation not an AT-URI"     taskRequest '.plot = "https://example.com/plots/1"'
negative "relation as array"          plot_200 '.grower = [.grower]'
negative "feature plot not an AT-URI" plotFeatureTopLevel_200_rfc7946 '.plot = "e7f8a9b0-1c2d-3e4f-5a6b-7c8d9e0f1a2b"'

# Negative: invalid space / permission set lexicons must be rejected by goat lex lint.
negative_lexicon() {  # name, lexicon file, jq filter
  mkdir -p "$TMP/neglex" && jq "$3" "$LEX/nl/agroconnect/ecrop/$2.json" >"$TMP/neglex/$2.json"
  if "$GOAT" lex lint "$TMP/neglex/$2.json" >"$TMP/neglex.out" 2>&1; then
    bad "accepted lexicon $1"
  else
    ok "rejects lexicon $1: $(grep -o '\[lexicon-schema\].*' "$TMP/neglex.out")"
  fi
}
negative_lexicon "wildcard spaceType in permission set" authGrower '.defs.main.permissions[0].spaceType = "*"'
negative_lexicon "unknown space action"                 authFootprintReader '.defs.main.permissions[0].action = ["read", "write"]'
negative_lexicon "space without collections"            farm 'del(.defs.main.collections)'

[ $fail = 0 ] && echo "ALL TESTS PASSED" || echo "SOME TESTS FAILED"
exit $fail
