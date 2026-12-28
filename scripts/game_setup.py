#!/usr/bin/env python3
"""game_setup.py GAME : reads league/setups/GAME.toml, which says exactly who plays a game, and seats them in league/seating.csv.

GAME is the number of the game, as for draw.py. As the first draw of a league does, it makes the folder for the logs,
league/ID, if the league has none.

For start.sh --setup, prints seed=SEED, then for each seat from P1 to P4 a line
pilot=ID/DECK model=MODEL guides=yes, or guides=no. On stderr it says who plays and with what memory. Refuses a setup that leaves anything open. examples/setup.toml explains
the file."""

import re
import sys
import tomllib
from pathlib import Path

from standings import Refused

from league import SeatedOtherwise, pilot_faults, reserved, reserver, seat_games, seed_faults

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "table"))
from pilot_tools import is_allowed_read, learned_files

LEAGUE = ROOT / "league"
SEAT_KEYS = {"pilot", "deck", "model", "memory"}
# word: whether the pilot has learned something before, and whether it reads the guides
MEMORY = {
    "all": (True, True),
    "own": (True, False),
    "guides": (False, True),
    "none": (False, False),
}


def played(game):
    file = LEAGUE / "results.csv"
    lines = file.read_text("utf-8").splitlines()[1:] if file.is_file() else []
    return any(line.split(",")[0] == game for line in lines)


def memory_of(pilot):
    """What this pilot, ID/DECK, has learned. The guides are for everyone."""
    found = learned_files(ROOT, pilot)
    for file in found:
        if not is_allowed_read(file, pilot):
            sys.exit(
                f"{file}: use only letters, digits, - and _ in the name, or its pilot cannot open it"
            )
    return found


def read_setup(game):
    file = LEAGUE / f"setups/{game}.toml"
    where = f"league/setups/{game}.toml"
    if not file.is_file():
        sys.exit(f"There is no {where}. Copy examples/setup.toml and fill it in.")
    try:
        setup = tomllib.loads(file.read_text("utf-8-sig"))
    except tomllib.TOMLDecodeError as e:
        sys.exit(f"{where}: {e}")
    wrong = [f"there is no setting {key!r}" for key in setup.keys() - {"seed", "seats"}]
    seed, seats = setup.get("seed"), setup.get("seats")
    wrong += seed_faults(seed)
    if (
        not isinstance(seats, list)
        or len(seats) != 4
        or not all(isinstance(x, dict) for x in seats)
    ):
        sys.exit(f"{where}: " + "; ".join([*wrong, "it needs four [[seats]], from P1 to P4"]))
    for i, entry in enumerate(seats):
        wrong += [f"P{i + 1} has no {key}" for key in sorted(SEAT_KEYS - entry.keys())]
        wrong += [
            f"P{i + 1}: there is no setting {key!r}" for key in sorted(entry.keys() - SEAT_KEYS)
        ]
        wrong += pilot_faults(LEAGUE, f"P{i + 1}", entry)
        checks = {
            "model": (r"claude:(opus|sonnet|haiku|fable)", "claude:opus, sonnet, haiku or fable"),
            "memory": ("|".join(MEMORY), "all, own, guides or none"),
        }
        for key, (pattern, meaning) in checks.items():
            if key in entry and not re.fullmatch(pattern, str(entry[key])):
                wrong.append(f"P{i + 1}: {key} is {entry[key]!r}, not {meaning}")
    pilots = [str(x["pilot"]) for x in seats if "pilot" in x]
    wrong += [
        f"pilot {x} has two seats" for x in sorted({x for x in pilots if pilots.count(x) > 1})
    ]
    if wrong:
        sys.exit(f"{where}: " + "; ".join(wrong))
    return seed, seats


def main():
    if len(sys.argv) != 2 or not re.fullmatch(r"0|[1-9][0-9]*", sys.argv[1]):
        sys.exit("usage: game_setup.py GAME, the number of a game, such as 0 or 12")
    game = sys.argv[1]
    seed, seats = read_setup(game)
    if played(game):
        sys.exit(
            f"Game {game} has been played: it is in league/results.csv. Give this one another number."
        )
    try:
        tournament = reserver(reserved(LEAGUE), int(game))
    except Refused as e:
        sys.exit(str(e))
    if tournament:
        sys.exit(
            f"Game {game} is reserved for tournament {tournament}, which has no winner yet. Give this one another number."
        )
    pilots = [f"{x['pilot']}/{x['deck']}" for x in seats]
    said, fields = [], [f"seed={seed}"]
    for i, (entry, pilot) in enumerate(zip(seats, pilots, strict=True)):
        memory = memory_of(pilot)
        learned, guides = MEMORY[entry["memory"]]
        if learned and not memory:
            sys.exit(
                f"P{i + 1}: {pilot} has learned nothing in this league folder. For a new pilot, set memory to guides or none."
            )
        if memory and not learned:
            sys.exit(
                f"P{i + 1}: {pilot} has learned something, {', '.join(memory)}. Set memory to all or own, or take a new "
                "pilot number."
            )
        said.append(
            f"P{i + 1} {pilot}, {entry['model']}, memory: {', '.join(memory) or 'nothing learned'}, "
            f"{'with' if guides else 'without'} guides"
        )
        fields.append(f"pilot={pilot} model={entry['model']} guides={'yes' if guides else 'no'}")
    try:
        seat_games(LEAGUE, [(game, pilots, "")])
    except SeatedOtherwise as e:
        sys.exit(str(e))
    print("\n".join(said), file=sys.stderr)
    print("\n".join(fields))


main()
