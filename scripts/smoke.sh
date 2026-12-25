#!/bin/bash
# smoke.sh [SEED] : four random-move bots play for up to a minute. No AI model is used. Prints PASS or FAIL.
. "$(dirname "$0")/env.sh"; need_setup
S=${1:-1}; P=${PORT:-8191}; O=$(mktemp -d /tmp/cedh-smoke-XXXXXX); D=(rog-thras blue-farm rog-si yuriko); A=(); for i in 0 1 2 3; do A+=("${D[$i]}:Bot$i:a$i"); done
cd "$FORGE_DIR/forge-gui"
java -Djava.awt.headless=true -Dlinger=3000 -DmaxTurns=${TURNS:-8} -DcheckTakeback=true -Dseed=$S -Xmx3g -cp "$CLASSES:$(forge_jar)" MtgTable $P $O "$ROOT/league/decks" "${A[@]}" > $O/stdout.txt 2>&1 & J=$!
trap 'kill $J 2>/dev/null' EXIT
for i in $(seq 120); do sleep .5; grep -q 'table open' $O/stdout.txt && break; done
BOTSEC=${BOTSEC:-60} MTG_PORT=$P python3 "$ROOT/table/bot.py" $S a0 a1 a2 a3 | cut -c1-200
T=$O/transcript.log; F=$(grep -ciE 'HARNESS|engine error|TIMED OUT' $T); N=$(grep -c ASKED $T)
echo "decisions $N, faults $F, reached $(grep -o 'TURN [0-9]*' $T | tail -1), logs in $O"; head -1 $O/result.txt 2>/dev/null
[ "$N" -gt 30 ] && [ "$F" = 0 ] && echo PASS || { echo FAIL; exit 1; }
