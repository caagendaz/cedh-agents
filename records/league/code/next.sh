#!/bin/bash
# next.sh GAME OUT "results.csv tail after the seats and sits_out" : close GAME, record it, print its notes and talk; 4th argument is the table
cd /home/user/league; bash finish.sh ${4:-1} $1 $2 | grep faults
S=$(grep "^$1," /mnt/project-files/league/seating.csv | tr -d '\r'); echo "$S,$3" >> /mnt/project-files/league/results.csv
python3 build.py 2>/dev/null; cd /mnt/project-files/league/games/game-$1; grep -E '"|TAKE BACK|REFUSES|AGREES|TAKEN|NO DEAL' talk.log | cut -c1-330; grep REASON transcript.log | sed 's/ REASON//' | grep -vi "mulligan" | cut -c1-430
