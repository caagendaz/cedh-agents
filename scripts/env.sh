# shellcheck shell=bash disable=SC2034
# Shared by the other scripts. The Dockerfile builds Forge and the table.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
FORGE_DIR=${FORGE_DIR:-$ROOT/forge}
CLASSES=$ROOT/build/classes
JAR=$(find "$FORGE_DIR/forge-gui-desktop/target" -maxdepth 1 -name '*-jar-with-dependencies.jar' 2> /dev/null | head -1)

fail() {
  echo "$1" >&2
  exit 1
}

need_setup() {
  [ -n "$JAR" ] && [ -f "$CLASSES/MtgTable.class" ] || fail "Run this in the container: docker compose exec table scripts/..."
}

# blue-farm -> BlueFarm, the name of the deck's pilot at the table
pilot_name() { sed -E 's/(^|-)(.)/\U\2/g' <<< "$1"; }

# how often the table or the engine failed in this transcript
faults() { grep -ciE 'HARNESS|engine error|CHECK FAILED|TIMED OUT' "$1"; }
