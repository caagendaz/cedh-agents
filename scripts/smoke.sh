#!/bin/bash
# smoke.sh [SEED [PORT]] : four random-move bots play for up to a minute. No AI model is used. Prints PASS or FAIL.
. "$(dirname "$0")/env.sh"
need_setup
[ -f "$ROOT/tests/bot.py" ] || fail "Run this in the test container: docker compose run --rm --build test scripts/smoke.sh"
SEED=${1:-1}
PORT=${2:-8191}
OUT=$(mktemp -d /tmp/cedh-smoke-XXXXXX)
SEATS=(rog-thras:Bot0:a0 blue-farm:Bot1:a1 rog-si:Bot2:a2 yuriko:Bot3:a3)

cd "$FORGE_DIR/forge-gui" || exit 1
java -Djava.awt.headless=true -Dlinger=3000 -DmaxTurns=2 -DcheckTakeback=true "-Dseed=$SEED" -Xmx3g \
  -cp "$CLASSES:$JAR" MtgTable "$PORT" "$OUT" "$ROOT/league/decks" "${SEATS[@]}" > "$OUT/stdout.txt" 2>&1 &
TABLE=$!
trap 'kill $TABLE 2>/dev/null' EXIT
for _ in $(seq 120); do
  sleep .5
  grep -q 'table open' "$OUT/stdout.txt" && break
  kill -0 $TABLE 2> /dev/null || break
done
grep -q 'table open' "$OUT/stdout.txt" || fail "The table did not open:
$(tail -20 "$OUT/stdout.txt")"
MTG_PORT=$PORT python3 "$ROOT/tests/bot.py" "$SEED" 60 a0 a1 a2 a3 | cut -c1-200

LOG=$OUT/transcript.log
FAULTS=$(faults "$LOG")
DECISIONS=$(grep -c ASKED "$LOG")
echo "decisions $DECISIONS, faults $FAULTS, reached $(grep -o 'TURN [0-9]*' "$LOG" | tail -1), logs in $OUT"
head -1 "$OUT/result.txt" 2> /dev/null
if [ "$DECISIONS" -gt 30 ] && [ "$FAULTS" = 0 ]; then
  echo PASS
else
  echo FAIL
  exit 1
fi
