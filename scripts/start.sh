#!/bin/bash
# start.sh [--json | --setup] TABLE GAME [SEED] : opens one of tables 1 to 10 for the pilots drawn for GAME, and gives new pilots an empty notebook. Prints the output folder and one launch prompt for each pilot.
# SEED fixes the shuffles. Without it, the script picks one at random.
# --setup takes the seats, the models and the seed from league/setups/GAME.toml, and draws nothing.
# --json prints one JSON object instead, for a program that starts the pilots. If the table does not open, the reason is then on stderr.
. "$(dirname "$0")/env.sh"
JSON='' SETUP=''
case $1 in
  --json) JSON=1 ;;
  --setup) SETUP=1 ;;
esac
[ -z "$JSON$SETUP" ] || shift
need_setup
TABLE=$1 GAME=$2 SEED=${3:-$(od -An -N6 -tu8 /dev/urandom | tr -d ' ')}
[[ $TABLE =~ ^([1-9]|10)$ && -n $GAME && $SEED =~ ^[0-9]{1,18}$ ]] || fail "usage: start.sh [--json | --setup] TABLE GAME [SEED], with TABLE from 1 to 10"
[ -z "$SETUP" ] || [ $# = 2 ] || fail "usage: start.sh --setup TABLE GAME. The seed is in the setup."
PORT=$((8098 + TABLE))
pgrep -f "MtgTable $PORT" > /dev/null && fail "table $TABLE is busy"
# When memory runs out, Linux kills a table, and its game is lost.
FREE=$(awk '/^MemAvailable/ { print int($2 / 1024) }' /proc/meminfo)
[ "$FREE" -ge "${MIN_FREE_MB:-900}" ] || fail "Only $FREE MB of memory left, too little for another table. Finish a game first, or give Docker more memory."
MODELS=() MEMORY=()
if [ -n "$SETUP" ]; then
  SAID=$(python3 "$ROOT/scripts/game_setup.py" "$GAME") || exit 1
  chown --reference="$ROOT/league" "$ROOT/league/seating.csv" "$ROOT"/league/[0-9]* 2> /dev/null
  mapfile -t SAID <<< "$SAID"
  SEED=${SAID[0]} MODELS=("${SAID[@]:5:4}") MEMORY=("${SAID[@]:9:4}")
fi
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
[ -z "$SETUP" ] || (IFS=, && echo "${MODELS[*]}") > "$OUT/models" # for finish.sh
TOKENS=() DRAWN=() SEATS=
for i in 0 1 2 3; do
  NAME=$(pilot_name "${DECKS[$i]}")
  TOKEN=$(openssl rand -hex 8)-$PORT # table/mtg and table/mcp_server.py read the port from it
  TOKENS+=("$TOKEN")
  SEATS+="${SEATS:+, }P$i $NAME (${DECKS[$i]}, ${PILOTS[$i]%/*})"
  DRAWN+=("${PILOTS[$i]}:$NAME:$TOKEN")
done
printf '%s\n' "${DRAWN[@]#*/}" > "$OUT/seats" # DECK:NAME:TOKEN. The table removes it once it has read it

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

primers() { # DECK
  local f
  for f in "$ROOT/league/primers/$1"*.txt; do
    [ -f "$f" ] && echo "league/primers/$(basename "$f")"
  done
}

# what a pilot has learned, besides its notebook
memory() { # ID/DECK
  local f
  for f in "$ROOT/league/notebooks/pilots/${1%/*}"/*.md "$ROOT/league/handover/$1.md"; do
    [ -f "$f" ] && [ "$f" != "$ROOT/league/notebooks/pilots/$1.md" ] && echo "${f#"$ROOT/"}"
  done
}

prompt() { # SEAT
  local deck=${DECKS[$1]} primer='' f
  while read -r f; do primer+=" More of what you have learned is in $f. Read it in full."; done < <(memory "${PILOTS[$1]}")
  if [[ ${MEMORY[$1]} =~ ^(own|none)$ ]]; then
    primer+=" You play without guides and primers. Where LEAGUE.md lists them, skip them." # pilot_files.py knows these words
  else
    while read -r f; do primer+=" Your deck has a primer: $f."; done < <(primers "$deck")
  fi
  # sed takes the token from a pipe and not from its command line, which others can read.
  sed -f <(printf '%s\n' "s|{DECK}|$(pilot_name "$deck")|g; s|{FILE}|$deck|g; s|{PILOT}|${PILOTS[$1]}|g; s|{GAME}|$GAME|g; s|{SEAT}|P$1|g; s|{TOKEN}|${TOKENS[$1]}|g; s|{SEATS}|$SEATS|g; s|{PRIMER}|$primer|g") \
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
    pilot, name, token = line.split(":")
    seat = {"seat": f"P{i}", "index": i, "pilot": pilot, "deck": pilot.split("/")[1]}
    seat |= {"name": name, "token": token}
    seats.append({**seat, "primers": primers[i].splitlines(), "prompt": prompts[i]})
print(json.dumps({"table": int(table), "game": game, "port": int(port), "out": out, "seats": seats}))
' "$TABLE" "$GAME" "$PORT" "$OUT" "${PRIMERS[@]}"
  exit
fi

echo "OUT $OUT"
for i in 0 1 2 3; do
  MODEL=${MODELS[$i]:-$(awk -v pilot="${PILOTS[$i]}" '$1 == pilot { print $2 }' <(tr -d '\r\357\273\277' < "$ROOT/league/pilots.txt"))}
  echo
  echo "----- prompt for P$i, ${PILOTS[$i]}, model: ${MODEL:-none given in league/pilots.txt} -----"
  prompt "$i"
done
