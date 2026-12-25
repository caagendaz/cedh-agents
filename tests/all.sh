#!/bin/bash
# all.sh : runs the smoke test and every scripted check, one after the other. Exits with 1 if any of them fails.
cd "$(dirname "$0")" || exit 1
P=8300
BAD=0
LOG=$(mktemp)
run() { # NAME COMMAND...
  local n=$1 t=$SECONDS
  shift
  if timeout 300 "$@" > "$LOG" 2>&1; then
    echo "PASS  $n  $((SECONDS - t))s"
  else
    echo "FAIL  $n  $((SECONDS - t))s, exit code $?"
    cat "$LOG"
    BAD=$((BAD + 1))
  fi
}
for s in 1 2 3; do run "smoke $s" ../scripts/smoke.sh $s; done
for c in swords spent thrasios bad rhystic; do run "loops $c" python3 loops.py $((++P)) $c; done
for c in free pitch brass cmdr bolt respond land stale key again refuse silent nextturn; do run "takeback $c" python3 takeback.py $c $((++P)); done
for c in agree refuse time slow dead limit final over; do run "talk $c" python3 talk.py $c $((++P)); done
run blocked python3 blocked.py $((++P))
for c in passing fight deals choices copies combat client dialogs mistakes mcp_tools paying; do run $c python3 $c.py $((++P)); done
rm -f "$LOG"
echo "$BAD failed"
[ $BAD = 0 ]
