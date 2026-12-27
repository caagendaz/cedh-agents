#!/usr/bin/env python3
"""draw.py [--seed N] [--pilots N] [--games N | GAME...] : draws pilots and seats for games that are played at once, and adds them to league/seating.csv.

Games are numbered from 0. Without a GAME, this draws the next one, or the next N with --games N. It passes over the
numbers that a tournament may still use, and refuses them as a GAME.
The first draw makes the folder for the logs, league/ID. ID is the time in UTC and four random hex digits, such as
20261225-2238-3f9a, so that the leagues of two machines never have the same one.
Nobody plays in two of them, and no table has the same deck twice. The pilots with the fewest games come first.
The pilots of the league are in league/pilots.txt, one ID/DECK on each line, such as
pilot-05/kinnan, and then the model that plays it. If there is no such file, the first draw
writes it, with N pilots who share the decks evenly, or one for each deck. The same seed, pilots and earlier rows give
the same draw."""

import argparse
import random
import re
import sys
from collections import Counter
from pathlib import Path

from standings import Refused

from league import create, reserved, reserver, seat_games, seating

ROOT = Path(__file__).resolve().parent.parent
LEAGUE = ROOT / "league"
PILOTS = LEAGUE / "pilots.txt"
DECKS = sorted(p.parent.name for p in ROOT.glob("decks/*/main.txt"))


def deck_of(pilot):
    return pilot.split("/")[1]


def new_pilots(count, rng):
    decks = []
    while len(decks) < count:
        decks += rng.sample(DECKS, len(DECKS))
    return [f"pilot-{i:02}/{deck}" for i, deck in enumerate(decks[:count], 1)]


def read_pilots():
    lines = [line.strip() for line in PILOTS.read_text(encoding="utf-8-sig").splitlines()]
    pilots = [line.split()[0] for line in lines if line and not line.startswith("#")]
    for pilot in pilots:
        if not re.fullmatch(r"pilot-[0-9]+/[a-z-]+", pilot) or deck_of(pilot) not in DECKS:
            sys.exit(
                f"league/pilots.txt: {pilot!r} is not pilot-NUMBER/DECK, or decks/ has no such deck"
            )
    if len({pilot.split("/")[0] for pilot in pilots}) < len(pilots):
        sys.exit("league/pilots.txt has the same ID twice")
    return pilots


def draw(games, pilots, played, rng):
    """Four pilots for each game."""
    chosen, copies = [], Counter()
    for pilot in sorted(pilots, key=lambda p: (played[p], rng.random())):
        if len(chosen) < 4 * len(games) and copies[deck_of(pilot)] < len(games):
            chosen.append(pilot)
            copies[deck_of(pilot)] += 1
    if len(chosen) < 4 * len(games):
        sys.exit(
            f"{len(games)} games at once need {4 * len(games)} pilots, with no deck twice at a table. "
            f"The {len(pilots)} pilots of this league can fill {len(chosen)} seats. A new league can have more, with --pilots. "
            "Draw games that are not played at once separately."
        )
    # Dealt out deck by deck, the pilots of one deck go to different tables.
    order = {deck: rng.random() for deck in copies}
    chosen.sort(key=lambda p: (order[deck_of(p)], rng.random()))
    tables = [chosen[i :: len(games)] for i in range(len(games))]
    rng.shuffle(tables)
    for seats in tables:
        rng.shuffle(seats)
    return tables


args = argparse.ArgumentParser(usage="draw.py [--seed N] [--pilots N] [--games N | GAME...]")
args.add_argument("--seed", type=int)
args.add_argument("--pilots", type=int)
args.add_argument("--games", type=int)
args.add_argument("game", nargs="*")
args = args.parse_args()
rng = random.SystemRandom() if args.seed is None else random.Random(args.seed)

rows = seating(LEAGUE)
try:
    held = reserved(LEAGUE)
except Refused as e:
    sys.exit(str(e))
if args.game and args.games is not None:
    sys.exit("give the numbers of the games or --games, not both")
if not args.game:
    following = max((int(row[0]) + 1 for row in rows if row[0].isdigit()), default=0)
    count = 1 if args.games is None else args.games
    args.game = []
    while len(args.game) < count:
        if not reserver(held, following):
            args.game.append(str(following))
        following += 1
if not args.game or not all(re.fullmatch(r"0|[1-9][0-9]*", game) for game in args.game):
    sys.exit("a game is a number, such as 0 or 12, and there must be at least one")
if again := {row[0] for row in rows} & set(args.game):
    sys.exit(f"already drawn: {', '.join(sorted(again))}")
if len(set(args.game)) < len(args.game):
    sys.exit("a game is named twice")
for game in args.game:
    if name := reserver(held, int(game)):
        sys.exit(f"game {game} is reserved for tournament {name}, which has no winner yet")
if PILOTS.exists() and args.pilots:
    sys.exit("league/pilots.txt already lists the pilots of this league. Change it there.")
pilots = read_pilots() if PILOTS.exists() else new_pilots(args.pilots or len(DECKS), rng)
played = Counter(pilot for row in rows for pilot in row[1:5])
tables = draw(args.game, pilots, played, rng)

if not PILOTS.exists():
    create(LEAGUE, PILOTS, "\n".join(pilots) + "\n")
busy = {pilot for seats in tables for pilot in seats}
out = "+".join(pilot for pilot in pilots if pilot not in busy)
seat_games(LEAGUE, [(game, seats, out) for game, seats in zip(args.game, tables)])
for game, seats in zip(args.game, tables):
    print(game, *seats)
print("sits out:", out or "nobody")
