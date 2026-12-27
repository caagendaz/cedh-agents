"""The rules of the league's files, which draw.py, game_setup.py and tournament.py share: the folder for the logs,
league/seating.csv, league/results.csv, the file of a tournament, and what a TOML file may say of a seed, a pilot and a
deck. Needs only the standard library, because it runs in the
container and on the host."""

import os
import re
import secrets
import time
import tomllib
from contextlib import suppress
from pathlib import Path

from schedule import Entrant, Tournament, schedule
from standings import TRIES, Refused, course

SEATING_HEADER = "game,seat1,seat2,seat3,seat4,sits_out\n"
TOURNAMENT_NAME = r"[A-Za-z0-9]+(-[A-Za-z0-9]+)*"


class SeatedOtherwise(ValueError):
    """league/seating.csv already has other pilots for a game."""


def _hand_over(league: Path, path: Path) -> None:
    """People must be able to change it outside the container, where they are not root."""
    owner = league.stat()
    with suppress(AttributeError, OSError):  # Windows has no chown
        os.chown(path, owner.st_uid, owner.st_gid)


def create(league: Path, path: Path, text: str | None = None) -> None:
    """Writes a file, or without text makes a folder."""
    if text is None:
        path.mkdir()
    else:
        path.write_text(text, "utf-8", newline="\n")
    _hand_over(league, path)


def make_log_folder(league: Path) -> None:
    """Makes league/ID, where finish.sh saves each game, if the league has none.

    ID is the time in UTC and random digits, so that two machines never make the same."""
    if not any(league.glob("[0-9]*")):
        # Never from a seed: the same seed would give two leagues the same digits.
        name = f"{time.strftime('%Y%m%d-%H%M', time.gmtime())}-{secrets.token_hex(2)}"
        create(league, league / name)


def seating(league: Path) -> list[list[str]]:
    """The rows of league/seating.csv: the game, the pilots from P0 to P3 and who sits out."""
    file = league / "seating.csv"
    lines = file.read_text("utf-8").splitlines()[1:] if file.is_file() else []
    return [line.split(",") for line in lines if line]


def seat_games(league: Path, games: list[tuple[str, list[str], str]]) -> None:
    """Adds each game, as (number, pilots from P0 to P3, who sits out), that league/seating.csv does not have yet, and
    makes the folder for the logs. Writes nothing if the file has other pilots for one of them."""
    seated = {row[0]: row[1:5] for row in seating(league)}
    new = []
    for game, pilots, out in games:
        if seated.get(game, pilots) != pilots:
            raise SeatedOtherwise(
                f"league/seating.csv has other pilots for game {game}: {', '.join(seated[game])}"
            )
        if game not in seated:
            new.append(",".join([game, *pilots, out]) + "\n")
    make_log_folder(league)
    file = league / "seating.csv"
    if not file.is_file() or not file.stat().st_size:
        create(league, file, SEATING_HEADER)
    with file.open("a", encoding="utf-8", newline="\n") as f:
        f.write("".join(new))


def seed_faults(seed: object) -> list[str]:
    """What is wrong with the seed in a TOML file."""
    if type(seed) is int and 0 <= seed < 10**18:
        return []
    return ["seed must be a whole number of at most 18 digits"]


def pilot_faults(league: Path, who: str, entry: dict) -> list[str]:
    """What is wrong with the pilot and the deck of an entry in a TOML file, such as P0 or entrant 1. A missing setting
    is for the caller to report. The decks are in decks/, next to league/."""
    wrong = []
    if "pilot" in entry and not re.fullmatch(r"pilot-[0-9]+", str(entry["pilot"])):
        wrong.append(f"{who}: pilot is {entry['pilot']!r}, not pilot-NUMBER")
    if "deck" in entry:
        deck = str(entry["deck"])
        list_file = league.parent / f"decks/{deck}/main.txt"
        if not (re.fullmatch(r"[a-z-]+", deck) and list_file.is_file()):
            wrong.append(f"{who}: deck is {entry['deck']!r}, not the name of a deck in decks/")
    return wrong


def read_tournament(league: Path, name: str) -> Tournament:
    where = f"league/tournaments/{name}.toml"
    if not re.fullmatch(TOURNAMENT_NAME, name):
        raise Refused(f"{name!r} is not the name of a tournament: use letters, digits and -.")
    file = league / f"tournaments/{name}.toml"
    if not file.is_file():
        raise Refused(f"There is no {where}. Copy examples/tournament.toml and fill it in.")
    try:
        said = tomllib.loads(file.read_text("utf-8-sig"))
    except tomllib.TOMLDecodeError as e:
        raise Refused(f"{where}: {e}") from e
    known = {"seed", "rounds", "cut", "entrants", "first_game"}
    wrong = [f"there is no setting {key!r}" for key in sorted(said.keys() - known)]
    seed, rounds, cut = said.get("seed"), said.get("rounds"), said.get("cut")
    entrants, first_game = said.get("entrants"), said.get("first_game", 0)
    if type(first_game) is not int or not 0 <= first_game < 10**6:
        wrong.append(
            "first_game must be a whole number: the number of its first game in the league"
        )
    wrong += seed_faults(seed)
    if type(rounds) is not int or not 1 <= rounds <= 99:
        wrong.append("rounds must be a whole number from 1 to 99")
    if not isinstance(entrants, list) or not all(isinstance(x, dict) for x in entrants):
        raise Refused(f"{where}: " + "; ".join([*wrong, "it needs a list of entrants"]))
    if len(entrants) < 4:
        wrong.append("a game needs four entrants")
    if type(cut) is not int or cut not in (0, 4, 16, 64, 256) or cut > len(entrants):
        wrong.append("cut must be 0, 4, 16, 64 or 256, and no more than there are entrants")
    for i, entrant in enumerate(entrants, 1):
        keys = {"pilot", "deck", "model"}
        wrong += [f"entrant {i} has no {key}" for key in sorted(keys - entrant.keys())]
        wrong += [
            f"entrant {i}: there is no setting {key!r}" for key in sorted(entrant.keys() - keys)
        ]
        model = entrant.get("model")
        wrong += pilot_faults(league, f"entrant {i}", entrant)
        if "model" in entrant and not (isinstance(model, str) and model.strip()):
            wrong.append(
                f"entrant {i}: model is {model!r}, not a pilot of play.py, such as claude:opus"
            )
    pilots = [x.get("pilot") for x in entrants]
    wrong += [
        f"{x} is entered twice" for x in sorted({str(x) for x in pilots if pilots.count(x) > 1})
    ]
    if wrong:
        raise Refused(f"{where}: " + "; ".join(wrong))
    who = [Entrant(f"{x['pilot']}/{x['deck']}", x["model"].strip()) for x in entrants]
    return Tournament(name, seed, rounds, cut, who, first_game)


def read_results(league: Path) -> dict[str, tuple[list[str], str]]:
    """The pilots and the result of every game in league/results.csv."""
    file = league / "results.csv"
    lines = file.read_text("utf-8").splitlines()[1:] if file.is_file() else []
    rows = (line.strip().split(",") for line in lines if line.strip())
    return {x[0]: (x[1:5], x[6]) for x in rows if len(x) > 6}


def reserved(league: Path) -> dict[str, range]:
    """The numbers that tournaments may still use, by their names. No other game of the league may take one.

    A tournament reserves them once its first game is seated with its own pilots, until it has a winner: every number
    from first_game up to the last try of its last game. Raises Refused if a tournament's file cannot be read."""
    seated = {row[0]: row[1:5] for row in seating(league)}
    results = read_results(league)
    held = {}
    for file in sorted(league.glob("tournaments/*.toml")):
        if not seated or not re.fullmatch(TOURNAMENT_NAME, file.stem):
            continue  # tournament.py takes no other name, so it has not begun
        t = read_tournament(league, file.stem)
        first = seated.get(str(t.first_game))
        if not first or first != [t.entrants[e].pilot for e in schedule(t)[0][0][0]]:
            continue
        try:
            over = course(t, results).winner is not None
        except Refused:  # its results do not fit it, so it is not known to be over
            over = False
        if not over:
            held[t.name] = range(t.first_game, t.first_game + TRIES * t.games)
    return held


def reserver(held: dict[str, range], game: int) -> str | None:
    """The tournament that has reserved this number, of those that reserved() gave."""
    return next((name for name, numbers in held.items() if game in numbers), None)
