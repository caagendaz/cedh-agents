#!/bin/bash
# rnd.sh PORT SEED CLASSES DECKS... : four random players, 50 seconds of ordinary play; every takeback is checked against the snapshot
P=$1; S=$2; C=$3; shift 3; O=/tmp/w/r$P; rm -rf $O; cd /home/user/card-forge/forge/forge-gui; i=0; A=(); for d in "$@"; do i=$((i+1)); A+=("$d:N$i$d:a$i"); done
java -Djava.awt.headless=true -Dlinger=1000 -DmaxTurns=40 -DcheckTakeback=true -Xmx3g -cp $C:../forge-gui-desktop/target/forge-gui-desktop-2.0.17-SNAPSHOT-jar-with-dependencies.jar MtgTable $P $O /home/user/w/decks "${A[@]}" > $O.out 2>&1 & J=$!
for i in $(seq 60); do sleep .5; grep -q 'table open' $O.out && break; done
BOTSEC=50 MTG_PORT=$P timeout 70 python3 /home/user/w/code/bot.py $S a1 a2 a3 a4 | cut -c1-700; kill $J
echo "seed $S faults $(grep -ci 'HARNESS\|engine error\|TIMED' $O/transcript.log) decisions $(grep -c ASKED $O/transcript.log) takebacks $(grep -c 'TAKEBACK of' $O/transcript.log) dirty $(grep 'TAKEBACK CHECK' $O/transcript.log | grep -vc 'CHECK \[\] \[\]') last $(grep -o 'TURN [0-9]*' $O/transcript.log | tail -1)"; grep 'TAKEBACK CHECK' $O/transcript.log | grep -v 'CHECK \[\] \[\]' | cut -c1-400 | head -3; grep -i "exception\|at MtgTable\|Rollback" $O.out | sort | uniq -c | head -8
