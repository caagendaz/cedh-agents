#!/bin/bash
# start.sh TABLE GAME [SEED] : opens one of tables 1 to 10 for the pilots drawn for GAME, and gives new pilots an empty notebook. Prints the output folder and one launch prompt for each pilot.
# SEED fixes the shuffles. Without it, the script picks one at random.
. "$(dirname "$0")/env.sh"
need_setup
TABLE=$1 GAME=$2 SEED=${3:-$(od -An -N6 -tu8 /dev/urandom | tr -d ' ')}
[[ $TABLE =~ ^([1-9]|10)$ && -n $GAME && $SEED =~ ^[0-9]{1,18}$ ]] || fail "usage: start.sh TABLE GAME [SEED], with TABLE from 1 to 10"
PORT=$((8098 + TABLE))
pgrep -f "MtgTable $PORT" > /dev/null && fail "table $TABLE is busy"
# When memory runs out, Linux kills a table, and its game is lost.
FREE=$(awk '/^MemAvailable/ { print int($2 / 1024) }' /proc/meminfo)
[ "$FREE" -ge "${MIN_FREE_MB:-900}" ] || fail "Only $FREE MB of memory left, too little for another table. Finish a game first, or give Docker more memory."
IFS=, read -r -a PILOTS < <(grep "^$GAME," "$ROOT/league/seating.csv" 2> /dev/null | cut -d, -f2-5)
[ ${#PILOTS[@]} = 4 ] || fail "game $GAME not drawn: run scripts/draw.py $GAME"
DECKS=()
for PILOT in "${PILOTS[@]}"; do
  [[ $PILOT =~ ^(pilot-[0-9]+)/([a-z-]+)$ ]] || fail "game $GAME: $PILOT in league/seating.csv is not a pilot, pilot-NUMBER/DECK"
  DECKS+=("${BASH_REMATCH[2]}")
done

# A pilot at two tables would mix up two games in one notebook.
for OPEN in $(pgrep -af MtgTable | grep -oE '/var/tmp/[0-9a-f]{24}' | sort -u); do
  TWICE=$(printf '%s\n' "${PILOTS[@]}" | grep -Fxf "$OPEN/pilots" | head -1)
  [ -z "$TWICE" ] || fail "$TWICE still plays at another table. Finish that one first."
done

# Each pilot has a notebook of its own, which nobody else reads.
NOTEBOOKS=$ROOT/league/notebooks
for PILOT in "${PILOTS[@]}"; do
  MINE=$NOTEBOOKS/pilots/$PILOT.md
  [ -f "$MINE" ] && continue
  mkdir -p "$(dirname "$MINE")"
  sed "s|{PILOT}|$PILOT|" "$NOTEBOOKS/_template.md" > "$MINE"
  # The pilots edit it outside the container, where they are not root.
  chown --reference="$ROOT/league" "$NOTEBOOKS/pilots" "$(dirname "$MINE")" "$MINE" 2> /dev/null
done

# The transcript shows every hand and the seed gives them away, so the folder name is random. Tell the pilots neither.
OUT=/var/tmp/$(openssl rand -hex 12)
mkdir -p "$OUT"
echo "$SEED" > "$OUT/seed"
printf '%s\n' "${PILOTS[@]}" > "$OUT/pilots"
TOKENS=() SEATS=
for i in 0 1 2 3; do
  NAME=$(pilot_name "${DECKS[$i]}")
  TOKEN=$(openssl rand -hex 8)-$PORT # table/mtg and table/mcp_server.py read the port from it
  TOKENS+=("$TOKEN")
  SEATS+="${SEATS:+, }P$i $NAME (${DECKS[$i]}, ${PILOTS[$i]%/*})"
  echo "${DECKS[$i]}:$NAME:$TOKEN" >> "$OUT/seats"
done

cd "$FORGE_DIR/forge-gui" || exit 1
# The heap stays small and gives memory back, so that ten tables fit in 12 GB.
# shellcheck disable=SC2086 # JOPT can hold several options
nohup setsid java -Djava.awt.headless=true -Dlinger=5400000 "-Dseed=$SEED" $JOPT \
  -Xmx768m -XX:+UseSerialGC -XX:MinHeapFreeRatio=10 -XX:MaxHeapFreeRatio=25 \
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
  MODEL=$(awk -v pilot="${PILOTS[$i]}" '$1 == pilot { print $2 }' <(tr -d '\r\357\273\277' < "$ROOT/league/pilots.txt"))
  echo
  echo "----- prompt for P$i, ${PILOTS[$i]}, model: ${MODEL:-none given in league/pilots.txt} -----"
  sed "s|{DECK}|$(pilot_name "$DECK")|g; s|{FILE}|$DECK|g; s|{PILOT}|${PILOTS[$i]}|g; s|{GAME}|$GAME|g; s|{SEAT}|P$i|g; s|{TOKEN}|${TOKENS[$i]}|g; s|{SEATS}|$SEATS|g; s|{PRIMER}|$PRIMER|g" \
    "$ROOT/league/PILOT-PROMPT.txt"
done
