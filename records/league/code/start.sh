#!/bin/bash
# start.sh TABLE GAME : open table 1 or 2 with the decks drawn for GAME; prints the seat tokens and the output folder
T=$1; PORT=$((8098+T)); SUF=; [ $T = 2 ] && SUF=-2; SF=/tmp/w/s$T/seats
declare -A N=([blue-farm]=BlueFarm [rog-thras]=RogThras [yuriko]=Yuriko [rog-si]=RogSi [kinnan]=Kinnan [winota]=Winota)
pgrep -f "MtgTable $PORT" >/dev/null && { echo "table $T is busy"; exit 1; }
D=$(grep "^$2," /mnt/project-files/league/seating.csv | cut -d, -f2-5 | tr , ' '); [ -z "$D" ] && { echo "game $2 not drawn"; exit 1; }
mkdir -p /tmp/w/s$T; : > $SF; for d in $D; do echo "$d:${N[$d]}:$(openssl rand -hex 8)$SUF" >> $SF; done; cat $SF
O=/var/tmp/$(openssl rand -hex 12); mkdir -p $O; echo "OUT $O"; cd /home/user/card-forge/forge/forge-gui
nohup setsid java -Djava.awt.headless=true -Dlinger=5400000 $JOPT -Xmx4g -cp /home/user/mtgbench/classes:../forge-gui-desktop/target/forge-gui-desktop-2.0.17-SNAPSHOT-jar-with-dependencies.jar MtgTable $PORT $O /mnt/project-files/league/decks @$SF >$O/stdout.txt 2>&1 &
for i in $(seq 40); do grep -hq "going first" $O/transcript.log 2>/dev/null && break; [ -s $O/transcript.log ] && [ $i -gt 25 ] && break; sleep 1; done; ls $O; grep -h "going first" $O/transcript.log
