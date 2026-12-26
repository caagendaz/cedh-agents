#!/bin/bash
# start.sh [--json] TABLE GAME [SEED] : opens table 1 or 2 with the decks drawn for GAME. Prints the output folder and one launch prompt for each pilot.
# SEED fixes the shuffles. Without it, the script picks one at random.
# --json prints one JSON object instead, for a program that starts the pilots. If the table does not open, the reason is then on stderr.
. "$(dirname "$0")/env.sh"
JSON=
if [ "$1" = --json ]; then
  JSON=1
  shift
fi
need_setup
TABLE=$1 GAME=$2 SEED=${3:-$(od -An -N6 -tu8 /dev/urandom | tr -d ' ')}
[[ $TABLE =~ ^[12]$ && -n $GAME && $SEED =~ ^[0-9]{1,18}$ ]] || fail "usage: start.sh [--json] 1|2 GAME [SEED]"
PORT=$((8098 + TABLE))
pgrep -f "MtgTable $PORT" > /dev/null && fail "table $TABLE is busy"
IFS=, read -r -a DECKS < <(grep "^$GAME," "$ROOT/league/seating.csv" 2> /dev/null | cut -d, -f2-5)
[ ${#DECKS[@]} = 4 ] || fail "game $GAME not drawn: run scripts/draw.py $GAME"

# The transcript shows every hand and the seed gives them away, so the folder name is random. Tell the pilots neither.
OUT=/var/tmp/$(openssl rand -hex 12)
mkdir -p "$OUT"
echo "$SEED" > "$OUT/seed"
TOKENS=() DRAWN=() SEATS=
for i in 0 1 2 3; do
  NAME=$(pilot_name "${DECKS[$i]}")
  TOKEN=$(openssl rand -hex 8)
  [ "$TABLE" = 2 ] && TOKEN+=-2 # table/mtg finds the port by this
  TOKENS+=("$TOKEN")
  SEATS+="${SEATS:+, }P$i $NAME (${DECKS[$i]})"
  DRAWN+=("${DECKS[$i]}:$NAME:$TOKEN")
done
printf '%s\n' "${DRAWN[@]}" > "$OUT/seats" # the table removes it once it has read it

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

primers() { # DECK
  local f
  for f in "$ROOT/league/primers/$1"*.txt; do
    [ -f "$f" ] && echo "league/primers/$(basename "$f")"
  done
}

prompt() { # SEAT
  local deck=${DECKS[$1]} primer='' f
  while read -r f; do primer+=" Your deck has a primer: $f."; done < <(primers "$deck")
  # sed takes the token from a pipe and not from its command line, which others can read.
  sed -f <(printf '%s\n' "s|{DECK}|$(pilot_name "$deck")|g; s|{FILE}|$deck|g; s|{GAME}|$GAME|g; s|{SEAT}|P$1|g; s|{TOKEN}|${TOKENS[$1]}|g; s|{SEATS}|$SEATS|g; s|{PRIMER}|$primer|g") \
    "$ROOT/league/PILOT-PROMPT.txt"
}

if [ -n "$JSON" ]; then
  PRIMERS=()
  for i in 0 1 2 3; do PRIMERS+=("$(primers "${DECKS[$i]}")"); done
  # The seats and the prompts hold the tokens, so they go through a pipe and not a command line.
  # The seed stays in OUT, because this output may end up in a log.
  {
    printf '%s\0' "${DRAWN[@]}"
    for i in 0 1 2 3; do printf '%s\0' "$(prompt "$i")"; done
  } | python3 -c '
import json, sys

table, game, port, out, *primers = sys.argv[1:]
given = sys.stdin.read().split("\0")
drawn, prompts = given[:4], given[4:8]
seats = []
for i, line in enumerate(drawn):
    deck, name, token = line.split(":")
    seat = {"seat": f"P{i}", "index": i, "deck": deck, "name": name, "token": token}
    seats.append({**seat, "primers": primers[i].splitlines(), "prompt": prompts[i]})
print(json.dumps({"table": int(table), "game": game, "port": int(port), "out": out, "seats": seats}))
' "$TABLE" "$GAME" "$PORT" "$OUT" "${PRIMERS[@]}"
  exit
fi

echo "OUT $OUT"
for i in 0 1 2 3; do
  echo
  echo "----- prompt for P$i, ${DECKS[$i]} -----"
  prompt "$i"
done
