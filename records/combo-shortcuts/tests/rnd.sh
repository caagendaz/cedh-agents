#!/bin/bash
# rnd.sh PORT SEED CLASSES : four random players, 50 seconds of ordinary play
O=/tmp/w/r$1; rm -rf $O; cd /home/user/card-forge/forge/forge-gui
java -Djava.awt.headless=true -Dlinger=1000 -DmaxTurns=40 -Xmx3g -cp $3:../forge-gui-desktop/target/forge-gui-desktop-2.0.17-SNAPSHOT-jar-with-dependencies.jar MtgTable $1 $O /home/user/w/decks blue-farm:BlueFarm:a1 rog-thras:RogThras:a2 yuriko:Yuriko:a3 rog-si:RogSi:a4 > $O.out 2>&1 & J=$!
for i in $(seq 60); do sleep .5; grep -q 'table open' $O.out && break; done
BOTSEC=50 MTG_PORT=$1 timeout 70 python3 /home/user/w/code/bot.py $2 a1 a2 a3 a4 | cut -c1-500; kill $J; echo "faults $(grep -ci 'HARNESS\|engine error\|TIMED' $O/transcript.log) decisions $(grep -c ASKED $O/transcript.log) lastturn $(grep -o 'TURN [0-9]*' $O/transcript.log | tail -1)"; grep -i "exception\|at MtgTable" $O.out | head -5
