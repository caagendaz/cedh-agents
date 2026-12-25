#!/bin/bash
# start.sh TABLE GAME : open table 1 or 2 with the decks drawn for GAME; prints the output folder and one launch prompt per pilot
. "$(dirname "$0")/env.sh"; need_setup
T=$1; G=$2; [[ $T =~ ^[12]$ && -n $G ]] || { echo "usage: start.sh 1|2 GAME"; exit 1; }
PORT=$((8098+T)); SUF=; [ $T = 2 ] && SUF=-2
declare -A N=([blue-farm]=BlueFarm [rog-thras]=RogThras [yuriko]=Yuriko [rog-si]=RogSi [kinnan]=Kinnan [winota]=Winota)
pgrep -f "MtgTable $PORT" >/dev/null && { echo "table $T is busy"; exit 1; }
D=($(grep "^$G," "$ROOT/league/seating.csv" 2>/dev/null | cut -d, -f2-5 | tr , ' ')); [ ${#D[@]} = 4 ] || { echo "game $G not drawn: run scripts/draw.py $G"; exit 1; }
# The folder name is random because the transcript shows every hand. Do not tell it to the pilots.
O=/var/tmp/$(openssl rand -hex 12); mkdir -p $O; SF=$O/seats; K=(); for d in "${D[@]}"; do k=$(openssl rand -hex 8)$SUF; K+=($k); echo "$d:${N[$d]}:$k" >> $SF; done
cd "$FORGE_DIR/forge-gui"
nohup setsid java -Djava.awt.headless=true -Dlinger=5400000 $JOPT -Xmx4g -cp "$CLASSES:$(forge_jar)" MtgTable $PORT $O "$ROOT/league/decks" @$SF >$O/stdout.txt 2>&1 &
for i in $(seq 90); do grep -hq "going first" $O/transcript.log 2>/dev/null && break; [ -s $O/transcript.log ] && [ $i -gt 25 ] && break; sleep 1; done
[ -s $O/transcript.log ] || { echo "The table did not open:"; tail -5 $O/stdout.txt; exit 1; }
echo "OUT $O"; SEATS=; for i in 0 1 2 3; do SEATS+="${SEATS:+, }P$i ${N[${D[$i]}]} (${D[$i]})"; done
for i in 0 1 2 3; do d=${D[$i]}; echo; echo "----- prompt for P$i, $d -----"; sed "s|{DECK}|${N[$d]}|g; s|{FILE}|$d|g; s|{GAME}|$G|g; s|{SEAT}|P$i|g; s|{TOKEN}|${K[$i]}|g; s|{SEATS}|$SEATS|g" "$ROOT/league/PILOT-PROMPT.txt"; done
