#!/bin/bash
# run.sh PORT OUT seat... ; must run from forge-gui-desktop so resources resolve
O=$2; cd /home/user/card-forge/forge/forge-gui
exec java -Djava.awt.headless=true $JOPT -Xmx4g -cp /home/user/mtgbench/classes:../forge-gui-desktop/target/forge-gui-desktop-2.0.17-SNAPSHOT-jar-with-dependencies.jar MtgTable $1 $O /mnt/project-files/first-game/decks "${@:3}"
