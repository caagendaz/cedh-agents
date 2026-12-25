#!/bin/bash
# test.sh PORT SEED SECONDS : four random bots
O=/tmp/w/t$1; rm -rf $O; JOPT="-DdebugAsk=true -Dlinger=1000 -DmaxTurns=40" ./run.sh $1 $O blue-farm:BlueFarm:a1 rog-thras:RogThras:a2 kinnan:Kinnan:a3 rog-si:RogSi:a4 > $O.out 2>&1 & J=$!
for i in $(seq 40); do sleep .5; grep -q 'table open' $O.out && break; kill -0 $J || break; done
MTG_PORT=$1 timeout $3 python3 bot.py $2 a1 a2 a3 a4; kill $J 2>/dev/null; grep -v '^Picked' $O.out | tail -${4:-12}; wc -l $O/transcript.log
