#!/bin/bash
# start.sh TABLE GAME [SEED] : opens table 1 or 2 with the decks drawn for GAME. Prints the output folder and one launch prompt for each pilot.
# SEED fixes the shuffles. Without it, the script picks one at random.
. "$(dirname "$0")/env.sh"
need_setup
TABLE=$1 GAME=$2 SEED=${3:-$(od -An -N6 -tu8 /dev/urandom | tr -d ' ')}
[[ $TABLE =~ ^[12]$ && -n $GAME && $SEED =~ ^[0-9]{1,18}$ ]] || fail "usage: start.sh 1|2 GAME [SEED]"
PORT=$((8098 + TABLE))
pgrep -f "MtgTable $PORT" > /dev/null && fail "table $TABLE is busy"
IFS=, read -r -a DECKS < <(grep "^$GAME," "$ROOT/league/seating.csv" 2> /dev/null | cut -d, -f2-5)
[ ${#DECKS[@]} = 4 ] || fail "game $GAME not drawn: run scripts/draw.py $GAME"

# The transcript shows every hand and the seed gives them away, so the folder name is random. Tell the pilots neither.
OUT=/var/tmp/$(openssl rand -hex 12)
mkdir -p "$OUT"
echo "$SEED" > "$OUT/seed"
TOKENS=() SEATS=
for i in 0 1 2 3; do
  NAME=$(pilot_name "${DECKS[$i]}")
  TOKEN=$(openssl rand -hex 8)
  [ "$TABLE" = 2 ] && TOKEN+=-2 # table/mtg finds the port by this
  TOKENS+=("$TOKEN")
  SEATS+="${SEATS:+, }P$i $NAME (${DECKS[$i]})"
  echo "${DECKS[$i]}:$NAME:$TOKEN" >> "$OUT/seats"
done

cd "$FORGE_DIR/forge-gui" || exit 1
# shellcheck disable=SC2086 # JOPT can hold several options
nohup setsid java -Djava.awt.headless=true -Dlinger=5400000 "-Dseed=$SEED" $JOPT -Xmx4g \
  -cp "$CLASSES:$JAR" MtgTable $PORT "$OUT" "$ROOT/league/decks" "@$OUT/seats" > "$OUT/stdout.txt" 2>&1 &
LOG=$OUT/transcript.log
for i in $(seq 90); do
  grep -hq "going first" "$LOG" 2> /dev/null && break
  [ -s "$LOG" ] && [ "$i" -gt 25 ] && break
  sleep 1
done
[ -s "$LOG" ] || fail "The table did not open:
$(tail -20 "$OUT/stdout.txt")"

echo "OUT $OUT"
for i in 0 1 2 3; do
  DECK=${DECKS[$i]} PRIMER=
  for f in "$ROOT/league/primers/$DECK"*.txt; do
    [ -f "$f" ] && PRIMER+=" Your deck has a primer: league/primers/$(basename "$f")."
  done
  echo
  echo "----- prompt for P$i, $DECK -----"
  sed "s|{DECK}|$(pilot_name "$DECK")|g; s|{FILE}|$DECK|g; s|{GAME}|$GAME|g; s|{SEAT}|P$i|g; s|{TOKEN}|${TOKENS[$i]}|g; s|{SEATS}|$SEATS|g; s|{PRIMER}|$PRIMER|g" \
    "$ROOT/league/PILOT-PROMPT.txt"
done
