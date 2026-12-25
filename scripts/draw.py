#!/usr/bin/env python3
"""draw.py [--seed N] GAME... : draws four decks and their seats for each game, and adds them to league/seating.csv.

The decks with the fewest games come first. The same seed and the same earlier rows give the same draw."""

import argparse
import random
import sys
from pathlib import Path

LEAGUE = Path(__file__).resolve().parent.parent / "league"
SEATING = LEAGUE / "seating.csv"
DECKS = sorted(p.stem for p in (LEAGUE / "decks").glob("*.txt"))


def draw(game, rng):
    rows = [line.split(",") for line in SEATING.read_text().splitlines()[1:]]
    if any(row[0] == game for row in rows):
        sys.exit(f"game {game} already drawn")
    played = {deck: sum(deck in row[1:5] for row in rows) for deck in DECKS}
    seats = sorted(DECKS, key=lambda deck: (played[deck], rng.random()))[:4]
    rng.shuffle(seats)
    out = "+".join(deck for deck in DECKS if deck not in seats)
    with SEATING.open("a") as f:
        f.write(",".join([game, *seats, out]) + "\n")
    print(game, *seats, "| sits out:", out)


args = argparse.ArgumentParser(usage="draw.py [--seed N] GAME...")
args.add_argument("--seed", type=int)
args.add_argument("game", nargs="+")
args = args.parse_args()
if not SEATING.exists():
    SEATING.write_text("game,seat1,seat2,seat3,seat4,sits_out\n")
rng = random.SystemRandom() if args.seed is None else random.Random(args.seed)
for game in args.game:
    draw(game, rng)
