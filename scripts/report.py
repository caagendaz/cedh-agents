#!/usr/bin/env python3
"""report.py GAME_DIR: ending turn, how each player lost, and the winner's final-turn plays."""

import re, sys, pathlib

d = pathlib.Path(sys.argv[1])
res = (d / "result.txt").read_text()
log = (d / "game.log").read_text().splitlines()
win = re.search(r"Winner: (\S+) Turn (\d+)", res)
turns = [
    (i, int(m[1]), m[2])
    for i, l in enumerate(log)
    if (m := re.match(r"TURN: Turn (\d+) \((.+?)\)", l))
]
last = turns[-1]
print(
    f"Ended on game turn {last[1]}, which was {last[2]}'s turn number {sum(t[2] == last[2] for t in turns)}."
)
print("Winner: " + win[1] if win else "No winner: " + res.splitlines()[0])
for l in res.splitlines():
    if "has lost" in l:
        print(" -", l)
if win:
    seen = {}
    for l in log[last[0] :]:
        if m := re.match(rf"STACK_ADD: {re.escape(win[1])} (cast|activated|triggered) (.+)", l):
            k = f"{m[1]} {m[2]}"[:140]
            seen[k] = seen.get(k, 0) + 1
    print("Winner's final-turn actions, in order of first use:")
    for k, n in seen.items():
        print(f" {n:>4}x {k}")
