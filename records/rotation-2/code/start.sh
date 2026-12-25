#!/bin/bash
# TABLE=1|2 start.sh deck1 deck2 deck3 deck4 : open the table in this turn order, print tokens and output folder
TABLE=${TABLE:-1}; PORT=$((8098+TABLE)); SUF=; [ $TABLE = 2 ] && SUF=-2; SF=/tmp/w/s$TABLE/seats
declare -A N=([blue-farm]=BlueFarm [rog-thras]=RogThras [kinnan]=Kinnan [rog-si]=RogSi)
pgrep -af "MtgTable $PORT" >/dev/null && { echo "table already running"; exit 1; }
mkdir -p /tmp/w/s$TABLE; : > $SF; for d in "$@"; do echo "$d:${N[$d]}:$(openssl rand -hex 8)$SUF" >> $SF; done; cat $SF
O=/var/tmp/$(openssl rand -hex 12); echo $O; cd /home/user/card-forge/forge/forge-gui
nohup setsid java -Djava.awt.headless=true -Dlinger=5400000 -Xmx4g -cp /home/user/mtgbench/classes:../forge-gui-desktop/target/forge-gui-desktop-2.0.17-SNAPSHOT-jar-with-dependencies.jar MtgTable $PORT $O /mnt/project-files/rotation-2 @$SF >/dev/null 2>&1 &
sleep 17; ls /tmp/w/s$TABLE; grep -h "going first" $O/transcript.log
