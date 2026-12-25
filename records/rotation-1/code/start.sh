#!/bin/bash
# start.sh deck1 deck2 deck3 deck4 : open the table in this turn order, print tokens and output folder
declare -A N=([blue-farm]=BlueFarm [rog-thras]=RogThras [kinnan]=Kinnan [rog-si]=RogSi)
pgrep -af "MtgTable 8099" >/dev/null && { echo "table already running"; exit 1; }
mkdir -p /tmp/w/s; : > /tmp/w/s/seats; for d in "$@"; do echo "$d:${N[$d]}:$(openssl rand -hex 8)" >> /tmp/w/s/seats; done; cat /tmp/w/s/seats
O=/var/tmp/$(openssl rand -hex 12); echo $O; cd /home/user/card-forge/forge/forge-gui
nohup setsid java -Djava.awt.headless=true -Dlinger=5400000 -Xmx4g -cp /home/user/mtgbench/classes:../forge-gui-desktop/target/forge-gui-desktop-2.0.17-SNAPSHOT-jar-with-dependencies.jar MtgTable 8099 $O /mnt/project-files/rotation-1 @/tmp/w/s/seats >/dev/null 2>&1 &
sleep 17; ls /tmp/w/s; grep -h "going first" $O/transcript.log
