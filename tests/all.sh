#!/bin/bash
# all.sh [JOBS] : runs the smoke test and every scripted check, JOBS at a time (one for each processor, at most 8). Exits with 1 if any of them fails.
cd "$(dirname "$0")" || exit 1
CPUS=$(nproc)
JOBS=${1:-$((CPUS < 8 ? CPUS : 8))} # each needs about 0.6 GB of memory
P=8300                              # each check gets a port of its own, and names its files after it
DIR=$(mktemp -d)
check() { # NAME COMMAND...
  local n=$1 t=$SECONDS log
  shift
  log=$(mktemp -p "$DIR")
  if timeout 300 "$@" > "$log" 2>&1; then
    echo "PASS  $n  $((SECONDS - t))s"
  else
    echo "FAIL  $n  $((SECONDS - t))s, exit code $?" | cat - "$log" > "$log.failed"
    flock "$DIR" cat "$log.failed" # one at a time, so that their outputs do not mix
  fi
}
run() {
  while [ "$(jobs -rp | wc -l)" -ge "$JOBS" ]; do wait -n; done
  check "$@" &
}
# The longest ones first, so that none of them is left to run alone at the end.
run mistakes python3 mistakes.py $((++P))
run tables python3 tables.py # on the ports of real games
for c in thrasios spent mute rhystic swords bad long slow; do run "loops $c" python3 loops.py $((++P)) $c; done
for c in time over limit final dead slow agree refuse; do run "talk $c" python3 talk.py $c $((++P)); done
run start_json python3 start_json.py # opens table 2, so it takes no port
for s in 1 2 3; do run "smoke $s" ../scripts/smoke.sh $s $((++P)); done
for c in stall client concede passing blocked fight deals choices copies costs counters combat dialogs mcp_tools mcp_scoped paying prompts practice turns wide wide_speed; do run $c python3 $c.py $((++P)); done
for c in free pitch brass cmdr bolt respond land stale key again refuse silent nextturn; do run "takeback $c" python3 takeback.py $c $((++P)); done
wait
BAD=$(find "$DIR" -name '*.failed' | wc -l)
rm -rf "$DIR"
echo "$BAD failed, $SECONDS seconds"
[ "$BAD" = 0 ]
