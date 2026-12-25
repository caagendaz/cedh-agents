# Shared settings. The Dockerfile builds Forge and the table.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
FORGE_DIR=${FORGE_DIR:-$ROOT/forge}
CLASSES=$ROOT/build/classes
forge_jar() { ls "$FORGE_DIR"/forge-gui-desktop/target/*-jar-with-dependencies.jar 2>/dev/null | head -1; }
need_setup() { [ -n "$(forge_jar)" ] && [ -f "$CLASSES/MtgTable.class" ] || { echo "Run this in the container: docker compose exec table scripts/..."; exit 1; }; }
