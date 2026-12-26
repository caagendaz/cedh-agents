#!/usr/bin/env python3
"""report.py GAME_DIR : the ending turn, how each player lost, and the winner's plays in the last player's turn. finish.sh runs it."""

import re
import sys
from collections import Counter
from pathlib import Path

game = Path(sys.argv[1])
result = (game / "result.txt").read_text()
log = (game / "game.log").read_text().splitlines()

turns = []  # (line, number, player)
for i, line in enumerate(log):
    if m := re.match(r"TURN: Turn (\d+).* \((.+?)\)", line):
        turns.append((i, m[1], m[2]))
start, number, player = turns[-1]
print(f"Ended on turn {number}, in {player}'s part of it.")

won = re.search(r"Winner: (\S+) Turn", result)
print(f"Winner: {won[1]}" if won else "No winner: " + result.splitlines()[0])
for line in result.splitlines():
    if "has lost" in line:
        print(" -", line)
if won:
    action = re.compile(rf"STACK_ADD: {re.escape(won[1])} (cast|activated|triggered) (.+)")
    plays = Counter(f"{m[1]} {m[2]}"[:140] for line in log[start:] if (m := action.match(line)))
    print(f"Winner's actions in {player}'s turn, in order of first use:")
    for play, n in plays.items():
        print(f" {n:>4}x {play}")
