#!/usr/bin/env python3
"""game_setup.py GAME : reads league/setups/GAME.toml, which says exactly who plays a game, and seats them in league/seating.csv.

GAME is the number of the game, as for draw.py. As the first draw of a league does, it makes the folder for the logs,
league/ID, if the league has none.

Prints the seed, then from P0 to P3 the four pilots, their models and the words of their memory, one on each line, for
start.sh --setup. On stderr it says who plays and with what memory. Refuses a setup that leaves anything open. league/setups/example.toml explains
the file."""

import re
import secrets
import sys
import time
import tomllib
from pathlib import Path

LEAGUE = Path(__file__).resolve().parent.parent / "league"
SEAT_KEYS = {"pilot", "deck", "model", "memory"}
# word: whether the pilot has learned something before, and whether it reads the guides and primers
MEMORY = {
    "all": (True, True),
    "own": (True, False),
    "guides": (False, True),
    "none": (False, False),
}


def rows(name):
    file = LEAGUE / name
    lines = file.read_text("utf-8").splitlines() if file.is_file() else []
    return {line.split(",")[0]: line for line in lines[1:]}


def memory_of(pilot):
    """Every file with something that this pilot, ID/DECK, has learned. The guides are for everyone."""
    ident = pilot.split("/")[0]
    template = (LEAGUE / "notebooks/_template.md").read_text("utf-8")
    files = sorted((LEAGUE / "notebooks/pilots" / ident).glob("*.md"))
    files.append(LEAGUE / f"handover/{pilot}.md")
    found = []
    for file in files:
        if not file.is_file():
            continue
        if not re.fullmatch(r"[A-Za-z0-9_-]+\.md", file.name):
            sys.exit(
                f"{file}: use only letters, digits, - and _ in the name, or its pilot cannot open it"
            )
        name = f"{ident}/{file.stem}"
        if file.read_text("utf-8").strip() not in ("", template.replace("{PILOT}", name).strip()):
            found.append(file.relative_to(LEAGUE).as_posix())
    return found


def read_setup(game):
    file = LEAGUE / f"setups/{game}.toml"
    where = f"league/setups/{game}.toml"
    if not file.is_file():
        sys.exit(f"There is no {where}. Copy league/setups/example.toml and fill it in.")
    try:
        setup = tomllib.loads(file.read_text("utf-8-sig"))
    except tomllib.TOMLDecodeError as e:
        sys.exit(f"{where}: {e}")
    wrong = [f"there is no setting {key!r}" for key in setup.keys() - {"seed", "seats"}]
    seed, seats = setup.get("seed"), setup.get("seats")
    if type(seed) is not int or not 0 <= seed < 10**18:
        wrong.append("seed must be a whole number of at most 18 digits")
    if (
        not isinstance(seats, list)
        or len(seats) != 4
        or not all(isinstance(x, dict) for x in seats)
    ):
        sys.exit(f"{where}: " + "; ".join([*wrong, "it needs four [[seats]], from P0 to P3"]))
    for i, seat in enumerate(seats):
        wrong += [f"P{i} has no {key}" for key in sorted(SEAT_KEYS - seat.keys())]
        wrong += [f"P{i}: there is no setting {key!r}" for key in sorted(seat.keys() - SEAT_KEYS)]
        checks = {
            "pilot": (r"pilot-[0-9]+", "pilot-NUMBER"),
            "deck": (r"[a-z-]+", "the name of a deck in league/decks"),
            "model": (r"claude:(opus|sonnet|haiku|fable)", "claude:opus, sonnet, haiku or fable"),
            "memory": ("|".join(MEMORY), "all, own, guides or none"),
        }
        for key, (pattern, meaning) in checks.items():
            value = seat.get(key, "")
            fits = re.fullmatch(pattern, str(value))
            if fits and key == "deck":
                fits = (LEAGUE / f"decks/{value}.txt").is_file()
            if key in seat and not fits:
                wrong.append(f"P{i}: {key} is {value!r}, not {meaning}")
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
    if game in rows("results.csv"):
        sys.exit(
            f"Game {game} has been played: it is in league/results.csv. Give this one another number."
        )
    pilots = [f"{x['pilot']}/{x['deck']}" for x in seats]
    said = []
    for i, (seat, pilot) in enumerate(zip(seats, pilots, strict=True)):
        memory = memory_of(pilot)
        learned, guides = MEMORY[seat["memory"]]
        if learned and not memory:
            sys.exit(
                f"P{i}: {pilot} has learned nothing in this league folder. For a new pilot, set memory to guides or none."
            )
        if memory and not learned:
            sys.exit(
                f"P{i}: {pilot} has learned something, {', '.join(memory)}. Set memory to all or own, or take a new "
                "pilot number."
            )
        said.append(
            f"P{i} {pilot}, {seat['model']}, memory: {', '.join(memory) or 'nothing learned'}, "
            f"{'with' if guides else 'without'} guides"
        )
    row = ",".join([game, *pilots, ""])
    seated = rows("seating.csv").get(game)
    if seated is None:
        seating = LEAGUE / "seating.csv"
        header = "" if seating.is_file() else "game,seat1,seat2,seat3,seat4,sits_out\n"
        with seating.open("a", encoding="utf-8") as f:
            f.write(f"{header}{row}\n")
        if not any(LEAGUE.glob("[0-9]*")):
            # Named as draw.py names it: the time in UTC, and random digits, so that two machines never make the same.
            (
                LEAGUE / f"{time.strftime('%Y%m%d-%H%M', time.gmtime())}-{secrets.token_hex(2)}"
            ).mkdir()
    elif seated.split(",")[1:5] != pilots:
        sys.exit(f"league/seating.csv has other pilots for game {game}: {seated}")
    print("\n".join(said), file=sys.stderr)
    print(
        "\n".join([str(seed), *pilots, *(x["model"] for x in seats), *(x["memory"] for x in seats)])
    )


main()
