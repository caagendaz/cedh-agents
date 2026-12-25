#!/bin/bash
# setup.sh : download Forge at the pinned commit, build it, and compile the table against it
set -euo pipefail
. "$(dirname "$0")/env.sh"
for c in git java javac mvn python3 curl openssl; do command -v $c >/dev/null || { echo "Missing: $c"; exit 1; }; done
if [ ! -e "$FORGE_DIR/pom.xml" ]; then
  mkdir -p "$FORGE_DIR"; git -C "$FORGE_DIR" init -q
  git -C "$FORGE_DIR" fetch -q --depth 1 https://github.com/Card-Forge/forge "$FORGE_COMMIT"
  git -C "$FORGE_DIR" checkout -q FETCH_HEAD
fi
H=$(git -C "$FORGE_DIR" rev-parse HEAD); [ "$H" = "$FORGE_COMMIT" ] || echo "Note: Forge is at $H, not the pinned $FORGE_COMMIT."
if [ -z "$(forge_jar)" ]; then echo "Building Forge (several minutes)"; (cd "$FORGE_DIR" && mvn -q -B -pl forge-gui-desktop -am package -DskipTests -Dcheckstyle.skip); fi
mkdir -p "$CLASSES"; javac -nowarn -cp "$(forge_jar)" -d "$CLASSES" "$ROOT/table/MtgTable.java"
echo "Ready. Try scripts/smoke.sh next."
