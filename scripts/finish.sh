#!/bin/bash
# finish.sh TABLE GAME OUT : after GAME OVER, saves the logs to league/games, adds the result to league/results.csv and closes the table.
. "$(dirname "$0")/env.sh"
TABLE=$1 GAME=$2 OUT=$3
[ -d "$OUT" ] || fail "usage: finish.sh TABLE GAME OUT, with the folder that start.sh printed"
PROCESS="MtgTable $((8098 + TABLE)) $OUT"
if [ ! -f "$OUT/result.txt" ]; then
  pgrep -f "$PROCESS" > /dev/null && fail "No result yet: the game is still running."
  fail "This table was closed before the game ended, so there is no result. Its logs are in $OUT. To play the game again, run start.sh."
fi
DIR=$ROOT/league/games/game-$GAME
[ -f "$DIR/result.txt" ] && ! cmp -s "$OUT/result.txt" "$DIR/result.txt" &&
  fail "league/games/game-$GAME already holds another game. Check the game number, or move that folder and its row in league/results.csv away first."

mkdir -p "$DIR"
cp "$OUT"/{transcript.log,game.log,result.txt,talk.log} "$DIR/" 2> /dev/null # a game without table talk has no talk.log
cat "$DIR/result.txt"
echo "faults: $(faults "$DIR/transcript.log")"

RESULTS=$ROOT/league/results.csv
[ -f "$RESULTS" ] || echo "game,seat1,seat2,seat3,seat4,sits_out,result,turn,seed" > "$RESULTS"
if ! grep -q "^$GAME," "$RESULTS"; then
  WINNER=$(sed -nE 's/^OUTCOME (P[0-3] [A-Za-z]+): win.*/\1/p' "$DIR/result.txt")
  grep -q '^Aborted' "$DIR/result.txt" && WINNER=aborted
  TURN=$(head -1 "$DIR/result.txt" | sed -nE 's/.*Turn ([0-9]+).*/\1/p')
  DRAWN=$(grep "^$GAME," "$ROOT/league/seating.csv" | tr -d '\r')
  echo "$DRAWN,${WINNER:-draw},$TURN,$(cat "$OUT/seed")" >> "$RESULTS"
fi
python3 "$ROOT/scripts/report.py" "$DIR" | cut -c1-200 | tail -25

pkill -f "$PROCESS"
for _ in $(seq 50); do
  pgrep -f "$PROCESS" > /dev/null || exit 0
  sleep .2
done
pkill -9 -f "$PROCESS"
true
