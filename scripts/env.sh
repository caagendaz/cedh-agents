# Shared settings. Set FORGE_DIR to use a Forge checkout somewhere else.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
FORGE_DIR=${FORGE_DIR:-$ROOT/forge}
FORGE_COMMIT=9a6467e9bc2bc3fc3924d0d9d2bef631f8d950a6
CLASSES=$ROOT/build/classes
forge_jar() { ls "$FORGE_DIR"/forge-gui-desktop/target/*-jar-with-dependencies.jar 2>/dev/null | head -1; }
need_setup() { [ -n "$(forge_jar)" ] && [ -f "$CLASSES/MtgTable.class" ] || { echo "Run scripts/setup.sh first."; exit 1; }; }
