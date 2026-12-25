#!/bin/bash
# finish.sh TABLE GAME OUT : save logs, summarise, stop that table
G=/mnt/project-files/league/games/game-$2; mkdir -p $G; cp $3/{transcript.log,game.log,result.txt,talk.log} $G/ 2>/dev/null; cat $3/result.txt
echo "faults: $(grep -ciE 'HARNESS|engine error|TIMED OUT' $3/transcript.log)  minutes: $(tail -1 $3/transcript.log | grep -oE '^\[ *[0-9]+' | tr -dc 0-9 | awk '{print $1/60}')"
python3 /mnt/project-files/first-game/code/report.py $3 2>&1 | cut -c1-200 | tail -25
pkill -f "MtgTable $((8098+$1)) $3"
for i in 1 2 3 4 5 6 7 8; do pgrep -f "MtgTable $((8098+$1)) $3" >/dev/null || break; sleep 1; done
