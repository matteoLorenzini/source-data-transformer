#!/usr/bin/env bash
# Run dataset pipelines end to end: spreadsheets or XML -> (entities, person reconciliation) -> RDF -> extra steps.
#
# Each dataset has a config file in config/pipelines/<dataset>.conf. config/pipelines/all.txt lists the
# datasets run by --all, in order; config/pipelines/common.conf holds the settings of all of them, such as
# OUTPUT_DIR. Re-run whenever a spreadsheet, the entities, a reconciliation file or a mapping changes:
# every run writes a new dated folder <OUTPUT_DIR>/<dataset>/<date_time>/ and <dataset>/latest points to it.
#
# Usage (from any directory):
#   script/run_pipeline.sh person                        one dataset (config/pipelines/person.conf)
#   script/run_pipeline.sh person us_sabaudia            several datasets, in this order
#   script/run_pipeline.sh --all                         every dataset in config/pipelines/all.txt
#   script/run_pipeline.sh path/to/other.conf            a config file outside config/pipelines
#   script/run_pipeline.sh --list                        list the datasets and their sources
#
# Options (override the config file):
#   --source PATH      source to process instead of SOURCES; repeatable. .xlsx and .csv are exported first
#                      (PATH.xlsx::Sheet for one worksheet), a .xml is used as it is. Globs are allowed.
#   --extract          run entity-extraction on .xlsx sources first (needs ENTITY_EXTRACTION_DIR)
#   --format FMT       RDF format: xml, turtle, trig, nt, nquads
#   --output-dir DIR   output folder of all the datasets: DIR/<dataset>/... (default: OUTPUT_DIR in
#                      common.conf, $PIPELINE_OUTPUT_DIR, or script/output_data)
#   --out DIR          output folder of one dataset (instead of <output-dir>/<dataset>)
#   --publish DIR      also copy the RDF files to DIR (e.g. a new lynx_dataset/processed_data/.../vX.Y)
#   --offline          person enrichment without network: only the authority registry and the cache
#   --dry-run          print the commands without running them
#   -h, --help         this help

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SELF="$SCRIPT_DIR/$(basename "${BASH_SOURCE[0]}")"
PIPELINES_DIR="$SCRIPT_DIR/config/pipelines"
info() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m%s\033[0m\n' "$*"; }
fail() { printf '\n\033[1;31mERROR: %s\033[0m\n' "$*" >&2; exit 1; }
usage() { sed -n 2,29p "$SELF"; }
abspath() { local p="${1/#\~/$HOME}"; [[ "$p" = /* ]] && echo "$p" || echo "$PWD/$p"; }

find_config() {
  local name="$1"
  for candidate in "$name" "$PIPELINES_DIR/$name" "$PIPELINES_DIR/$name.conf"; do
    [[ -f "$candidate" ]] && { abspath "$candidate"; return 0; }
  done
  fail "Pipeline config not found: $name (looked in $PIPELINES_DIR)"
}

# --- arguments ---------------------------------------------------------------------------------
CONFIGS=()
OPTIONS=()          # forwarded when several configs are run
CLI_SOURCES=()
CLI_FORMAT="" CLI_OUT="" CLI_PUBLISH="" CLI_OUTPUT_DIR=""
EXTRACT=0 DRY_RUN=0 ALL=0 LIST=0 OFFLINE=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --source) CLI_SOURCES+=("$(abspath "$2")"); OPTIONS+=("$1" "$2"); shift 2 ;;
    --extract) EXTRACT=1; OPTIONS+=("$1"); shift ;;
    --format) CLI_FORMAT="$2"; OPTIONS+=("$1" "$2"); shift 2 ;;
    --out) CLI_OUT="$(abspath "$2")"; OPTIONS+=("$1" "$2"); shift 2 ;;
    --output-dir) CLI_OUTPUT_DIR="$(abspath "$2")"; OPTIONS+=("--output-dir" "$CLI_OUTPUT_DIR"); shift 2 ;;
    --publish) CLI_PUBLISH="$(abspath "$2")"; OPTIONS+=("$1" "$2"); shift 2 ;;
    --dry-run) DRY_RUN=1; OPTIONS+=("$1"); shift ;;
    --offline) OFFLINE=1; OPTIONS+=("$1"); shift ;;
    --all) ALL=1; shift ;;
    --list) LIST=1; shift ;;
    -h|--help) usage; exit 0 ;;
    -*) fail "Unknown option: $1 (see --help)" ;;
    *) CONFIGS+=("$1"); shift ;;
  esac
done

if [[ $ALL -eq 1 || $LIST -eq 1 ]]; then
  [[ ${#CONFIGS[@]} -eq 0 ]] || fail "--all/--list cannot be combined with dataset names"
  [[ -f "$PIPELINES_DIR/all.txt" ]] || fail "Missing $PIPELINES_DIR/all.txt"
  mapfile -t CONFIGS < <(sed -e 's/#.*//' -e 's/[[:space:]]*$//' -e '/^$/d' "$PIPELINES_DIR/all.txt")
fi
[[ ${#CONFIGS[@]} -gt 0 ]] || { usage; exit 1; }

if [[ $LIST -eq 1 ]]; then
  for name in "${CONFIGS[@]}"; do
    (
      SOURCES=() MAPPINGS=()
      # shellcheck source=/dev/null
      source "$(find_config "$name")"
      printf '%-18s %s\n' "$name" "mappings: ${MAPPINGS[*]:-none}"
      for s in "${SOURCES[@]}"; do printf '%-18s   source: %s\n' "" "$s"; done
      [[ ${#SOURCES[@]} -gt 0 ]] || printf '%-18s   source: (none, pass --source)\n' ""
    )
  done
  exit 0
fi

# Several datasets: run each one in its own process, stop at the first failure.
if [[ ${#CONFIGS[@]} -gt 1 ]]; then
  [[ ${#CLI_SOURCES[@]} -eq 0 ]] || fail "--source can only be used with one dataset"
  [[ -z "$CLI_OUT" && -z "$CLI_PUBLISH" ]] || fail "--out/--publish can only be used with one dataset"
  done_list=() skipped=()
  for name in "${CONFIGS[@]}"; do
    set +e; "$SELF" "$name" "${OPTIONS[@]}"; status=$?; set -e
    case $status in
      0) done_list+=("$name") ;;
      3) skipped+=("$name") ;;
      *) fail "Pipeline '$name' failed; completed so far: ${done_list[*]:-none}" ;;
    esac
  done
  info "Completed: ${done_list[*]:-none}"
  [[ ${#skipped[@]} -eq 0 ]] || warn "Skipped (no sources): ${skipped[*]}"
  exit 0
fi

# --- one dataset: configuration -----------------------------------------------------------------
CONFIG="$(find_config "${CONFIGS[0]}")"
CONFIG_DIR="$(dirname "$CONFIG")"

DATASET="$(basename "$CONFIG" .conf)"
SOURCES=()
SHEET_NAME=""
STYLESHEET=""
ENTITY_EXTRACTION_DIR=""
EXTRACT_FIELDS=()
ENTITIES_JSON=""
TIMELINE_XML=""
PERSONS_XML=""
EXTRA_PERSONS=()
PERSON_IDS=""
ENRICH_SOURCES=""
ENRICH_LANGUAGES="it,en,de"
ENRICH_CONTACT=""
PERSON_AUTHORITIES=""
RECONCILE_PERSONS=""
MAPPINGS=()
RDF_FORMAT="xml"
OUT_ROOT=""
PUBLISH_DIR=""

# Relative paths in the config file are relative to the config file; ~ is the home directory.
rel() {
  local path="${1/#\~/$HOME}"
  [[ -z "$path" ]] && return 0
  [[ "$path" = /* ]] || path="$CONFIG_DIR/$path"
  realpath -m "$path"
}

if [[ -n "${PIPELINE_PYTHON:-}" ]]; then read -r -a PY <<< "$PIPELINE_PYTHON"   # e.g. PIPELINE_PYTHON=python3
elif command -v uv >/dev/null 2>&1; then PY=(uv run python)
else PY=(python3); warn "uv not found, using python3"; fi

run() {
  printf '   $ %s\n' "$*"
  [[ $DRY_RUN -eq 1 ]] || "$@"
}

# Helpers for after_mappings() hooks in config files.
rdf_of() { echo "$UNIT_DIR/$1.$EXT"; }                       # output of mapping <name>.yaml
add_output() { UNIT_OUTPUTS+=("$1"); }                       # extra file to list and publish

# Output folder of all the datasets: --output-dir, else $PIPELINE_OUTPUT_DIR, else OUTPUT_DIR in
# common.conf (relative to config/pipelines), else script/output_data. Known before the dataset config
# is read, so a config can refer to another dataset's results ($OUTPUT_DIR/person/latest/...).
OUTPUT_DIR=""
if [[ -f "$PIPELINES_DIR/common.conf" ]]; then
  # shellcheck source=/dev/null
  source "$PIPELINES_DIR/common.conf"
  if [[ -n "$OUTPUT_DIR" ]]; then
    OUTPUT_DIR="${OUTPUT_DIR/#\~/$HOME}"
    [[ "$OUTPUT_DIR" = /* ]] || OUTPUT_DIR="$PIPELINES_DIR/$OUTPUT_DIR"
  fi
fi
[[ -n "${PIPELINE_OUTPUT_DIR:-}" ]] && OUTPUT_DIR="$(abspath "$PIPELINE_OUTPUT_DIR")"
[[ -n "$CLI_OUTPUT_DIR" ]] && OUTPUT_DIR="$CLI_OUTPUT_DIR"
OUTPUT_DIR="$(realpath -m "${OUTPUT_DIR:-$SCRIPT_DIR/output_data}")"

# shellcheck source=/dev/null
source "$CONFIG"

[[ ${#CLI_SOURCES[@]} -gt 0 ]] && SOURCES=("${CLI_SOURCES[@]}")
[[ -n "$CLI_FORMAT" ]] && RDF_FORMAT="$CLI_FORMAT"
[[ -n "$CLI_OUT" ]] && OUT_ROOT="$CLI_OUT"
[[ -n "$CLI_PUBLISH" ]] && PUBLISH_DIR="$CLI_PUBLISH"
STYLESHEET="$(rel "$STYLESHEET")"; RECONCILE_PERSONS="$(rel "$RECONCILE_PERSONS")"; PERSON_IDS="$(rel "$PERSON_IDS")"
ENTITY_EXTRACTION_DIR="$(rel "$ENTITY_EXTRACTION_DIR")"; PUBLISH_DIR="$(rel "$PUBLISH_DIR")"
OUT_ROOT="$(rel "${OUT_ROOT:-$OUTPUT_DIR/$DATASET}")"

case "$RDF_FORMAT" in xml) EXT=rdf ;; turtle) EXT=ttl ;; trig) EXT=trig ;; nt) EXT=nt ;; nquads) EXT=nq ;;
  *) fail "Unknown RDF format: $RDF_FORMAT" ;; esac
[[ ${#MAPPINGS[@]} -gt 0 ]] || fail "MAPPINGS is empty in $CONFIG"
for entry in "${MAPPINGS[@]}"; do
  [[ "$entry" == *:* ]] || fail "MAPPINGS entry '$entry' must be <mapping.yaml>:<input>"
  [[ -f "$SCRIPT_DIR/mappings/${entry%%:*}" ]] || fail "Mapping not found: mappings/${entry%%:*}"
done

# Expand sources: config-relative paths, globs, and an optional ::Sheet suffix for workbooks.
EXPANDED=()
for spec in "${SOURCES[@]}"; do
  path="${spec%%::*}"; sheet=""; [[ "$spec" == *::* ]] && sheet="${spec#*::}"
  path="$(rel "$path")"
  if [[ "$path" == *[*?[]* ]]; then
    # Globs skip the files written next to a main XML (relations, sample, entities, timeline).
    mapfile -t matches < <(compgen -G "$path" | grep -Ev '_(relations|sample|entities|entities_timeline|timeline)[^/]*\.xml$' | sort)
    [[ ${#matches[@]} -gt 0 ]] || fail "No file matches $path"
  else
    [[ -f "$path" ]] || fail "Source not found: $path"
    matches=("$path")
  fi
  for match in "${matches[@]}"; do EXPANDED+=("$match${sheet:+::$sheet}"); done
done
if [[ ${#EXPANDED[@]} -eq 0 ]]; then
  warn "Pipeline '$DATASET': no sources in $CONFIG; pass --source PATH"
  exit 3
fi

# {dir} and {stem} in ENTITIES_JSON / TIMELINE_XML are the directory and name of the source file.
pattern() { local p="${1//\{dir\}/$2}"; p="${p//\{stem\}/$3}"; rel "$p"; }

RUN_DIR="$OUT_ROOT/$(date +%Y-%m-%d_%H%M%S)"
info "Pipeline '$DATASET' (${#EXPANDED[@]} source(s)) -> $RUN_DIR"
[[ $DRY_RUN -eq 1 ]] || mkdir -p "$RUN_DIR"
cd "$SCRIPT_DIR"

ALL_OUTPUTS=()
UNIT_COUNT=0

# Process one main XML: person reconciliation, mappings, after_mappings hook.
process_unit() {
  local main_xml="$1" timeline="$2" persons="${3:-}"
  STEM="$(basename "$main_xml" .xml)"; MAIN_XML="$main_xml"; XML_DIR="$(dirname "$main_xml")"
  UNIT_DIR="$RUN_DIR/$STEM"; UNIT_OUTPUTS=(); UNIT_COUNT=$((UNIT_COUNT + 1))
  [[ $DRY_RUN -eq 1 ]] || mkdir -p "$UNIT_DIR"
  info "[$STEM] main XML: $main_xml"

  local reconciled=""
  if [[ -n "$timeline" ]]; then
    if [[ $DRY_RUN -eq 1 || -f "$timeline" ]]; then
      reconciled="$UNIT_DIR/${STEM}_timeline_reconciled.xml"
      local args=(--main "$main_xml" --xml "$timeline" --out "$reconciled"
                  --candidates "$UNIT_DIR/${STEM}_timeline_person_candidates.csv")
      [[ -n "$RECONCILE_PERSONS" ]] && args+=(--reconcile "$RECONCILE_PERSONS")
      [[ -n "$PERSON_IDS" ]] && args+=(--ids "$PERSON_IDS")
      info "[$STEM] person reconciliation of the timeline"
      run "${PY[@]}" reconcile_persons.py "${args[@]}"
    else
      warn "   timeline not found, timeline mappings skipped: $timeline"
    fi
  fi

  # One persons XML from the sheet, persons.xml of entity-extraction and EXTRA_PERSONS (e.g. artwork authors).
  local persons_merged=""
  if [[ -n "$persons" || ${#EXTRA_PERSONS[@]} -gt 0 ]]; then
    persons_merged="$UNIT_DIR/persons_merged.xml"
    local args=(--sheet "$main_xml" --out "$persons_merged"
                --candidates "$UNIT_DIR/persons_merged_person_candidates.csv"
                --conflicts "$UNIT_DIR/persons_merged_conflicts.csv")
    local list
    for list in "$persons" "${EXTRA_PERSONS[@]}"; do
      [[ -z "$list" ]] && continue
      list="$(rel "$list")"
      if [[ $DRY_RUN -eq 1 || -f "$list" ]]; then args+=(--persons "$list")
      else warn "   person list not found, not merged: $list"; fi
    done
    [[ -n "$RECONCILE_PERSONS" ]] && args+=(--reconcile "$RECONCILE_PERSONS")
    [[ -n "$PERSON_IDS" ]] && args+=(--ids "$PERSON_IDS")
    info "[$STEM] merge persons (sheet + texts + other lists)"
    run "${PY[@]}" merge_persons.py "${args[@]}"

    # Missing data from the GND / Wikidata (ENRICH_SOURCES, e.g. "gnd,wikidata").
    if [[ -n "$ENRICH_SOURCES" ]]; then
      local enriched="$UNIT_DIR/persons_enriched.xml"
      args=(--xml "$persons_merged" --out "$enriched" --sources "$ENRICH_SOURCES" --languages "$ENRICH_LANGUAGES"
            --cache "$OUT_ROOT/cache/authorities.json"
            --candidates "$UNIT_DIR/persons_authority_candidates.csv"
            --conflicts "$UNIT_DIR/persons_enriched_conflicts.csv")
      [[ -n "$PERSON_AUTHORITIES" ]] && args+=(--authorities "$(rel "$PERSON_AUTHORITIES")")
      [[ $OFFLINE -eq 1 ]] && args+=(--offline)
      [[ -n "$ENRICH_CONTACT" ]] && args+=(--contact "$ENRICH_CONTACT")
      info "[$STEM] enrich persons from $ENRICH_SOURCES$([[ $OFFLINE -eq 1 ]] && echo ' (offline)')"
      run "${PY[@]}" enrich_persons.py "${args[@]}"
      persons_merged="$enriched"
    fi
  fi

  info "[$STEM] XML -> RDF ($RDF_FORMAT)"
  local entry mapping input xml out
  for entry in "${MAPPINGS[@]}"; do
    mapping="${entry%%:*}"; input="${entry#*:}"
    case "$input" in
      main) xml="$main_xml" ;;
      relations) xml="$XML_DIR/${STEM}_relations.xml" ;;
      entities) xml="$XML_DIR/${STEM}_entities.xml" ;;
      timeline) xml="$reconciled"; [[ -n "$xml" ]] || { warn "   skipped $mapping: no timeline"; continue; } ;;
      persons) xml="$persons_merged"; [[ -n "$xml" ]] || { warn "   skipped $mapping: no PERSONS_XML/EXTRA_PERSONS"; continue; } ;;
      *) xml="$(rel "$input")" ;;
    esac
    if [[ $DRY_RUN -eq 0 && ! -f "$xml" ]]; then
      warn "   skipped $mapping: input not found ($xml)"; continue
    fi
    out="$UNIT_DIR/$(basename "$mapping" .yaml).$EXT"
    run "${PY[@]}" xml_to_rdf.py --mapping "mappings/$mapping" --xml "$xml" --format "$RDF_FORMAT" --out "$out"
    UNIT_OUTPUTS+=("$out")
  done

  if declare -F after_mappings >/dev/null; then
    info "[$STEM] extra steps (after_mappings in $(basename "$CONFIG"))"
    after_mappings
  fi
  ALL_OUTPUTS+=("${UNIT_OUTPUTS[@]}")
}

for spec in "${EXPANDED[@]}"; do
  path="${spec%%::*}"; sheet=""; [[ "$spec" == *::* ]] && sheet="${spec#*::}"
  src_dir="$(dirname "$path")"; src_stem="$(basename "${path%.*}")"
  entities=""; timeline=""; persons=""
  [[ -n "$ENTITIES_JSON" ]] && entities="$(pattern "$ENTITIES_JSON" "$src_dir" "$src_stem")"
  [[ -n "$TIMELINE_XML" ]] && timeline="$(pattern "$TIMELINE_XML" "$src_dir" "$src_stem")"
  [[ -n "$PERSONS_XML" ]] && persons="$(pattern "$PERSONS_XML" "$src_dir" "$src_stem")"

  case "${path,,}" in
    *.xml)
      process_unit "$path" "$timeline" "$persons"
      ;;
    *.xlsx|*.csv)
      if [[ "${path,,}" == *.csv && -n "$sheet$SHEET_NAME" ]]; then
        fail "A CSV source does not have worksheets: $path"
      fi
      if [[ $EXTRACT -eq 1 ]]; then
        [[ "${path,,}" == *.xlsx ]] || fail "--extract requires an .xlsx source: $path"
        [[ -d "$ENTITY_EXTRACTION_DIR" ]] || fail "--extract: ENTITY_EXTRACTION_DIR is not a directory: $ENTITY_EXTRACTION_DIR"
        [[ ${#EXTRACT_FIELDS[@]} -gt 0 ]] || fail "--extract: EXTRACT_FIELDS is empty in $CONFIG"
        entities="${entities:-$src_dir/${src_stem}_entities.json}"
        timeline="${timeline:-$src_dir/${src_stem}_entities_timeline.xml}"
        info "[$src_stem] entity extraction (cached cells are not extracted again)"
        args=(--file "$path" --fields "${EXTRACT_FIELDS[@]}" --output "$entities" --xml-output "$timeline")
        [[ -n "$sheet$SHEET_NAME" ]] && args+=(--sheet-name "${sheet:-$SHEET_NAME}")
        (cd "$ENTITY_EXTRACTION_DIR" && run "${PY[@]}" extract_entities.py "${args[@]}")
      fi
      info "[$src_stem] spreadsheet -> XML"
      export_dir="$RUN_DIR/xml"
      args=(--file "$path" --output-dir "$export_dir" --base-name "$src_stem")
      [[ -n "$sheet$SHEET_NAME" ]] && args+=(--sheet-name "${sheet:-$SHEET_NAME}")
      [[ -n "$STYLESHEET" ]] && args+=(--stylesheet-map "$STYLESHEET")
      if [[ -n "$entities" && ( $DRY_RUN -eq 1 || -f "$entities" ) ]]; then
        args+=(--entities "$entities")
        [[ -n "$RECONCILE_PERSONS" ]] && args+=(--reconcile-persons "$RECONCILE_PERSONS")
      elif [[ -n "$entities" ]]; then
        warn "   entity extraction cache not found, entities skipped: $entities"
      fi
      run "${PY[@]}" download_drive_excel.py "${args[@]}"
      if [[ $DRY_RUN -eq 1 ]]; then
        process_unit "$export_dir/$src_stem/<sheet>.xml" "$timeline" "$persons"
      else
        # One CSV per exported worksheet; its XML is the main XML of that sheet.
        mapfile -t sheets < <(find "$export_dir/$src_stem" -maxdepth 1 -name '*.csv' ! -name '*_person_candidates.csv' | sort)
        [[ ${#sheets[@]} -gt 0 ]] || fail "No worksheet exported from $path"
        for csv in "${sheets[@]}"; do process_unit "${csv%.csv}.xml" "$timeline" "$persons"; done
      fi
      ;;
    *) fail "Unsupported source (use .xlsx, .csv or .xml): $path" ;;
  esac
done

# --- publish ------------------------------------------------------------------------------------
if [[ -n "$PUBLISH_DIR" && ${#ALL_OUTPUTS[@]} -gt 0 ]]; then
  info "Copy RDF to $PUBLISH_DIR"
  for file in "${ALL_OUTPUTS[@]}"; do
    target="$PUBLISH_DIR"
    [[ $UNIT_COUNT -gt 1 ]] && target="$PUBLISH_DIR/$(basename "$(dirname "$file")")"
    run mkdir -p "$target"
    run cp "$file" "$target/"
  done
fi

# --- summary ------------------------------------------------------------------------------------
[[ $DRY_RUN -eq 1 ]] && { info "Dry run: nothing was written"; exit 0; }
ln -sfn "$(basename "$RUN_DIR")" "$OUT_ROOT/latest"
info "Done '$DATASET': $RUN_DIR (also $OUT_ROOT/latest)"
for file in "${ALL_OUTPUTS[@]}"; do echo "   ${file#$RUN_DIR/}"; done
shopt -s nullglob
for csv in "$RUN_DIR"/*/*_authority_candidates.csv; do
  rows=$(( $(wc -l < "$csv") - 1 ))
  [[ $rows -gt 0 ]] && warn "   $rows GND/Wikidata candidate(s) to review in ${csv#$RUN_DIR/}: confirm them in ${PERSON_AUTHORITIES:-config/person_authorities.yaml}"
done
for csv in "$RUN_DIR"/*/*_conflicts.csv; do
  rows=$(( $(wc -l < "$csv") - 1 ))
  [[ $rows -gt 0 ]] && warn "   $rows differing value(s) between sources in ${csv#$RUN_DIR/} (the first source is kept)"
done
for csv in "$RUN_DIR"/*/*_person_candidates.csv "$RUN_DIR"/xml/*/*_person_candidates.csv; do
  rows=$(( $(wc -l < "$csv") - 1 ))
  if [[ $rows -gt 0 ]]; then
    warn "   $rows possible person match(es) to review in ${csv#$RUN_DIR/}"
    warn "   confirm them in ${RECONCILE_PERSONS:-config/person_reconciliation.yaml} and run again"
  fi
done
