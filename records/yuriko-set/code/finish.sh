#!/bin/bash
# finish.sh OUT NAME token... : save logs, check them, stop the table
O=/mnt/project-files/yuriko-set/$2; mkdir -p $O; cp $1/* $O/; echo "token hits: $(for t in "${@:3}"; do grep -c $t $O/transcript.log; done | paste -sd,)"; cat $O/result.txt
echo "faults: $(grep -ciE 'HARNESS|engine error|TIMED OUT' $O/transcript.log)"; python3 /mnt/project-files/first-game/code/report.py $O | cut -c1-220; grep "REASON" $O/transcript.log | cut -c1-700
pgrep -f "MtgTable [0-9]* $1" | xargs -r kill
