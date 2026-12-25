#!/bin/bash
# finish.sh TABLE GAME OUT : after GAME OVER, save the logs to league/games, add the result to league/results.csv and close the table
. "$(dirname "$0")/env.sh"
T=$1; N=$2; O=$3; [ -d "$O" ] || { echo "usage: finish.sh 1|2 GAME OUT"; exit 1; }
[ -f $O/result.txt ] || { echo "No result yet: the game is still running."; exit 1; }
G=$ROOT/league/games/game-$N; [ -f $G/result.txt ] && ! cmp -s $O/result.txt $G/result.txt && { echo "league/games/game-$N already holds another game. Check the game number, or move that folder and its row in league/results.csv away first."; exit 1; }
mkdir -p $G; cp $O/{transcript.log,game.log,result.txt,talk.log} $G/ 2>/dev/null; cat $G/result.txt
echo "faults: $(grep -ciE 'HARNESS|engine error|TIMED OUT' $G/transcript.log)"
R=$ROOT/league/results.csv; [ -f $R ] || echo "game,seat1,seat2,seat3,seat4,sits_out,result,turn,seed" > $R
W=$(grep -oE '^OUTCOME P[0-3] [A-Za-z]+: win' $G/result.txt | grep -oE 'P[0-3] [A-Za-z]+'); grep -q '^Aborted' $G/result.txt && W=aborted; TURN=$(head -1 $G/result.txt | grep -oE 'Turn [0-9]+' | tr -dc 0-9)
grep -q "^$N," $R || echo "$(grep "^$N," "$ROOT/league/seating.csv" | tr -d '\r'),${W:-draw},$TURN,$(cat $O/seed)" >> $R
python3 "$ROOT/scripts/report.py" $G | cut -c1-200 | tail -25
J="MtgTable $((8098+T)) $O"; pkill -f "$J"; for i in $(seq 50); do pgrep -f "$J" >/dev/null || exit 0; sleep .2; done; pkill -9 -f "$J"; true
