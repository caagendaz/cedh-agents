#!/bin/bash
# start.sh TABLE GAME [SEED] : opens table 1, 2, 3 or 4 for the pilots drawn for GAME, and gives new pilots an empty notebook. Prints the output folder and one launch prompt for each pilot.
# SEED fixes the shuffles. Without it, the script picks one at random.
. "$(dirname "$0")/env.sh"
need_setup
TABLE=$1 GAME=$2 SEED=${3:-$(od -An -N6 -tu8 /dev/urandom | tr -d ' ')}
[[ $TABLE =~ ^[1-4]$ && -n $GAME && $SEED =~ ^[0-9]{1,18}$ ]] || fail "usage: start.sh 1|2|3|4 GAME [SEED]"
PORT=$((8098 + TABLE))
pgrep -f "MtgTable $PORT" > /dev/null && fail "table $TABLE is busy"
IFS=, read -r -a PILOTS < <(grep "^$GAME," "$ROOT/league/seating.csv" 2> /dev/null | cut -d, -f2-5)
[ ${#PILOTS[@]} = 4 ] || fail "game $GAME not drawn: run scripts/draw.py $GAME"
DECKS=()
for PILOT in "${PILOTS[@]}"; do
  [[ $PILOT =~ ^(pilot-[0-9]+)/([a-z-]+)$ ]] || fail "game $GAME: $PILOT in league/seating.csv is not a pilot, pilot-NUMBER/DECK"
  DECKS+=("${BASH_REMATCH[2]}")
done

# The transcript shows every hand and the seed gives them away, so the folder name is random. Tell the pilots neither.
OUT=/var/tmp/$(openssl rand -hex 12)
mkdir -p "$OUT"
echo "$SEED" > "$OUT/seed"
TOKENS=() SEATS=
for i in 0 1 2 3; do
  NAME=$(pilot_name "${DECKS[$i]}")
  TOKEN=$(openssl rand -hex 8)-$TABLE # table/mtg and table/mcp_server.py find the port by the table's number
  TOKENS+=("$TOKEN")
  SEATS+="${SEATS:+, }P$i $NAME (${DECKS[$i]}, ${PILOTS[$i]%/*})"
  echo "${DECKS[$i]}:$NAME:$TOKEN" >> "$OUT/seats"
done

cd "$FORGE_DIR/forge-gui" || exit 1
# shellcheck disable=SC2086 # JOPT can hold several options
nohup setsid java -Djava.awt.headless=true -Dlinger=5400000 "-Dseed=$SEED" $JOPT -Xmx1536m \
  -cp "$CLASSES:$JAR" MtgTable $PORT "$OUT" "$ROOT/league/decks" "@$OUT/seats" > "$OUT/stdout.txt" 2>&1 &
LOG=$OUT/transcript.log
for i in $(seq 90); do
  grep -hq "going first" "$LOG" 2> /dev/null && break
  [ -s "$LOG" ] && [ "$i" -gt 25 ] && break
  sleep 1
done
[ -s "$LOG" ] || fail "The table did not open:
$(tail -20 "$OUT/stdout.txt")"

# Each pilot has a notebook of its own, which nobody else reads.
for PILOT in "${PILOTS[@]}"; do
  MINE=$ROOT/league/notebooks/pilots/$PILOT.md
  [ -f "$MINE" ] && continue
  mkdir -p "$(dirname "$MINE")"
  cp "$ROOT/league/notebooks/${PILOT#*/}.md" "$MINE" || fail "The empty notebook of ${PILOT#*/} is missing."
  # The pilots edit it outside the container, where they are not root.
  chown --reference="$ROOT/league" "$ROOT/league/notebooks/pilots" "$(dirname "$MINE")" "$MINE" 2> /dev/null
done

echo "OUT $OUT"
for i in 0 1 2 3; do
  DECK=${DECKS[$i]} PRIMER=
  for f in "$ROOT/league/primers/$DECK"*.txt; do
    [ -f "$f" ] && PRIMER+=" Your deck has a primer: league/primers/$(basename "$f")."
  done
  MODEL=$(awk -v pilot="${PILOTS[$i]}" '$1 == pilot { print $2 }' "$ROOT/league/pilots.txt" | tr -d '\r')
  echo
  echo "----- prompt for P$i, ${PILOTS[$i]}, model: ${MODEL:-not in league/pilots.txt} -----"
  sed "s|{DECK}|$(pilot_name "$DECK")|g; s|{FILE}|$DECK|g; s|{PILOT}|${PILOTS[$i]}|g; s|{GAME}|$GAME|g; s|{SEAT}|P$i|g; s|{TOKEN}|${TOKENS[$i]}|g; s|{SEATS}|$SEATS|g; s|{PRIMER}|$PRIMER|g" \
    "$ROOT/league/PILOT-PROMPT.txt"
done
