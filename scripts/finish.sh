#!/bin/bash
# finish.sh [--pilots P1,P2,P3,P4] [--pilots-file FILE] TABLE GAME OUT : after GAME OVER, saves the logs to league/ID, adds the result to league/results.csv and closes the table.
# --pilots names who played for the pilot in each seat, for example the models, and adds the game to league/pilot_results.csv.
# After start.sh --setup it is not needed: the setup has the models.
# --pilots-file is a JSON file with more about them. It is kept with the logs as pilots.json.
. "$(dirname "$0")/env.sh"
USAGE="usage: finish.sh [--pilots P1,P2,P3,P4] [--pilots-file FILE] TABLE GAME OUT, with the folder that start.sh printed"
PILOTS="" PILOTS_FILE=""
while [[ $1 == --* ]]; do
  [ $# -ge 2 ] || fail "$USAGE"
  case $1 in
    --pilots)
      PILOTS=$2
      [[ $PILOTS =~ ^[^,\"[:cntrl:]]+(,[^,\"[:cntrl:]]+){3}$ ]] || fail "--pilots needs four names with commas between them, and no quotes: P1,P2,P3,P4"
      ;;
    --pilots-file) PILOTS_FILE=$2 ;;
    *) fail "$USAGE" ;;
  esac
  shift 2
done
TABLE=$1 GAME=$2 OUT=$3
[ -d "$OUT" ] || fail "$USAGE"
[ -n "$PILOTS" ] || [ ! -f "$OUT/models" ] || PILOTS=$(cat "$OUT/models")
[ -z "$PILOTS_FILE" ] || [ -f "$PILOTS_FILE" ] || fail "There is no file $PILOTS_FILE."
PROCESS="MtgTable $((8098 + TABLE)) $OUT"
if [ ! -f "$OUT/result.txt" ]; then
  pgrep -f "$PROCESS" > /dev/null && fail "No result yet: the game is still running."
  fail "This table was closed before the game ended, so there is no result. Its logs are in $OUT. To play the game again, run start.sh."
fi
# draw.py makes the folder of the league, league/ID, such as league/20261225-2238-3f9a.
LEAGUES=("$ROOT"/league/[0-9]*/)
[ ${#LEAGUES[@]} = 1 ] && [ -d "${LEAGUES[0]}" ] || fail "league/ must have exactly one folder for logs, league/ID. If it has more, move those of other leagues away. If it has none, rename the league/games/ of a league from before IDs, or make a folder. A free name is league/$(date -u +%Y%m%d-%H%M)-$(openssl rand -hex 2). Then run this again."
DIR=${LEAGUES[0]}game-$GAME
[ -f "$DIR/result.txt" ] && ! cmp -s "$OUT/result.txt" "$DIR/result.txt" &&
  fail "${DIR#"$ROOT/"} already holds another game. Check the game number, or move that folder and its rows in league/results.csv and league/pilot_results.csv away first."

mkdir -p "$DIR"
cp "$OUT"/{transcript.log,game.log,result.txt,talk.log} "$DIR/" 2> /dev/null # a game without table talk has no talk.log
[ -z "$PILOTS_FILE" ] || cp "$PILOTS_FILE" "$DIR/pilots.json"
cat "$DIR/result.txt"
echo "faults: $(faults "$DIR/transcript.log")"

RESULTS=$ROOT/league/results.csv PILOT_RESULTS=$ROOT/league/pilot_results.csv
# Such as "seat 1 Kinnan". Rows from when the seats were P0 to P3 have "P0 Kinnan", so scripts/seat_numbers.py can tell them apart.
WINNER=$(sed -nE 's/^OUTCOME P([1-4]) ([A-Za-z]+): win.*/seat \1 \2/p' "$DIR/result.txt")
grep -q '^OUTCOME P0 ' "$DIR/result.txt" && WINNER=$(sed -nE 's/^OUTCOME (P[0-3] [A-Za-z]+): win.*/\1/p' "$DIR/result.txt")
grep -q '^Aborted' "$DIR/result.txt" && WINNER=aborted
TURN=$(head -1 "$DIR/result.txt" | sed -nE 's/.*Turn ([0-9]+).*/\1/p')
DRAWN=$(grep "^$GAME," "$ROOT/league/seating.csv" | tr -d '\r')
END=${WINNER:-draw},$TURN,$(cat "$OUT/seed")
# Two games may finish at the same moment. Without the lock, both could write the header of a new file, and a row be lost.
{ exec 9>> /var/tmp/cedh-results.lock && flock 9; } || fail "Cannot lock /var/tmp/cedh-results.lock"
[ -f "$RESULTS" ] || echo "game,seat1,seat2,seat3,seat4,sits_out,result,turn,seed" > "$RESULTS"
grep -q "^$GAME," "$RESULTS" || echo "$DRAWN,$END" >> "$RESULTS"
if [ -n "$PILOTS" ]; then
  [ -f "$PILOT_RESULTS" ] || echo "game,p1_pilot,p1_model,p2_pilot,p2_model,p3_pilot,p3_model,p4_pilot,p4_model,result,turn,seed" > "$PILOT_RESULTS"
  if ! grep -q "^$GAME," "$PILOT_RESULTS"; then
    IFS=, read -r _ P1 P2 P3 P4 _ <<< "$DRAWN"
    IFS=, read -r M1 M2 M3 M4 <<< "$PILOTS"
    echo "$GAME,$P1,$M1,$P2,$M2,$P3,$M3,$P4,$M4,$END" >> "$PILOT_RESULTS"
  fi
fi
exec 9>&-
python3 "$ROOT/scripts/report.py" "$DIR" | cut -c1-200 | tail -25

pkill -f "$PROCESS"
for _ in $(seq 50); do
  pgrep -f "$PROCESS" > /dev/null || exit 0
  sleep .2
done
pkill -9 -f "$PROCESS"
true
