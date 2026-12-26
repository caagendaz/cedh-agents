#!/usr/bin/env python3
"""tournament.py NAME [--play] : shows a tournament's schedule and standings, or plays its next round.

A tournament is league/tournaments/NAME.toml, with its seed, its rounds, its cut and its entrants.
league/tournaments/example.toml explains the file, and PILOTS.md the rules. Runs on your machine, not in the
container, and starts the pilots as play.py does, so an entrant can be any pilot that play.py knows.

Nothing here is decided by a model. The file fixes every pod, seat and shuffle, and league/results.csv gives the
standings, so the same file and results always show the same tournament.

Its games are games of the league: they have numbers, and their rows and logs are where draw.py and finish.sh put those
of any game, so share.py shares them too."""

import argparse
import asyncio
import hashlib
import random
import re
import secrets
import sys
import time
import tomllib
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from fractions import Fraction
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pilots.adapters import get_adapter
from pilots.config import RosterConfig
from pilots.runner import run_game
from pilots.table import GameError
from pilots.types import MCP_MODES, NOTEBOOK_MODES

WIN, DRAW = 5, 1  # points. A bye counts as a win
FLOOR = Fraction(
    1, 5
)  # the least win rate that an opponent counts with, and that of the three opponents of a bye
DRAWN = -1  # the result of a game that nobody won
STEPS = (
    150_000  # how long to look for better pods or seats. More does not help the sizes that we tried
)


OTHER_GAMES = (
    "If the league has other games, set first_game in the tournament's file to a number after them."
)


class Refused(Exception):
    """The tournament cannot be shown or played. The text says why."""


@dataclass(frozen=True)
class Entrant:
    pilot: str  # pilot-05/kinnan: who learns from game to game, and with which deck
    model: str  # who plays for it, as play.py names its pilots


@dataclass
class Tournament:
    name: str
    seed: int
    rounds: int
    cut: int  # how many go on to the elimination. 0: the rounds decide
    entrants: list[Entrant]
    first_game: int = 0  # the number of its first game in the league

    @property
    def games(self) -> int:
        """How many games it has: those of the rounds, and then 1, 5, 21 or 85 of the elimination."""
        return self.rounds * (len(self.entrants) // 4) + self.cut // 3


@dataclass
class Game:
    name: str  # its number in the league. A game that was aborted is played again under another
    seats: list[int]  # entrants in turn order, P0 first
    result: int | None = None  # the seat that won, DRAWN, or None while it is not played

    @property
    def goes_on(self) -> int:
        """The entrant that an elimination game sends on: its winner, or after a draw the one that stood highest."""
        return self.seats[max(self.result, 0)]


@dataclass
class Stage:
    """The games that are played at once: a round, or one step of the elimination."""

    title: str
    games: list[Game]
    byes: list[int] = field(default_factory=list)
    about: str = ""  # what its games decide, for the pilots
    board: list["Standing"] = field(
        default_factory=list
    )  # the standings before it, for the pilots of a round
    elimination: bool = False  # only one of each game plays on

    @property
    def done(self) -> bool:
        return all(x.result is not None for x in self.games)


# --- the file


def read_tournament(league: Path, name: str) -> Tournament:
    where = f"league/tournaments/{name}.toml"
    if not re.fullmatch(r"[A-Za-z0-9]+(-[A-Za-z0-9]+)*", name):
        raise Refused(f"{name!r} is not the name of a tournament: use letters, digits and -.")
    file = league / f"tournaments/{name}.toml"
    if not file.is_file():
        raise Refused(f"There is no {where}. Copy league/tournaments/example.toml and fill it in.")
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
    if type(seed) is not int or not 0 <= seed < 10**18:
        wrong.append("seed must be a whole number of at most 18 digits")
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
        pilot, deck, model = (entrant.get(key) for key in ("pilot", "deck", "model"))
        if "pilot" in entrant and not re.fullmatch(r"pilot-[0-9]+", str(pilot)):
            wrong.append(f"entrant {i}: pilot is {pilot!r}, not pilot-NUMBER")
        fits = re.fullmatch(r"[a-z-]+", str(deck)) and (league / f"decks/{deck}.txt").is_file()
        if "deck" in entrant and not fits:
            wrong.append(f"entrant {i}: deck is {deck!r}, not the name of a deck in league/decks")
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


# --- the schedule


def _rng(seed: int, what: str) -> random.Random:
    """Only whole numbers are taken from it, so that every machine finds the same schedule."""
    return random.Random(int.from_bytes(hashlib.sha256(f"{seed}/{what}".encode()).digest(), "big"))


def game_seed(seed: int, game: str) -> int:
    """The seed of one game. A game that is played again has another number, and so other shuffles."""
    return int.from_bytes(hashlib.sha256(f"{seed}/{game}".encode()).digest(), "big") % 10**18


def _byes(n: int, rounds: int, rng: random.Random) -> list[list[int]]:
    """Who sits out each round. Nobody has a second bye before everybody has had one."""
    order = rng.sample(range(n), n)
    spare = n % 4
    return [sorted(order[(r * spare + i) % n] for i in range(spare)) for r in range(rounds)]


def _pods(n: int, byes: list[list[int]], rng: random.Random) -> list[list[int]]:
    """Each round as a line of entrants, of which every four are a pod.

    Every two entrants should meet equally often, so the search swaps two entrants of a round for as long as that
    lowers the sum of the squares of how often each two meet. With 16 entrants and 5 rounds it ends with a round
    robin: everybody meets everybody else once."""
    lines = [[e for e in rng.sample(range(n), n) if e not in out] for out in byes]
    met = [[0] * n for _ in range(n)]
    for line in lines:
        for i in range(0, len(line), 4):
            for a, b in combinations(line[i : i + 4], 2):
                met[a][b] += 1
                met[b][a] += 1
    cost = sum(met[a][b] ** 2 for a, b in combinations(range(n), 2))
    often, more = divmod(sum(len(x) // 4 for x in lines) * 6, n * (n - 1) // 2)
    even = (n * (n - 1) // 2 - more) * often**2 + more * (often + 1) ** 2  # no schedule is better
    kept, least = [list(x) for x in lines], cost
    wide = [r for r, line in enumerate(lines) if len(line) > 4]
    for _ in range(STEPS if wide else 0):
        if least == even:
            break
        line = lines[rng.choice(wide)]
        x, y = rng.randrange(len(line)), rng.randrange(len(line))
        if x // 4 == y // 4:
            continue
        a, b = line[x], line[y]
        with_a = [c for c in line[x - x % 4 : x - x % 4 + 4] if c != a]
        with_b = [c for c in line[y - y % 4 : y - y % 4 + 4] if c != b]
        change = sum(2 * (met[a][c] - met[b][c]) + 2 for c in with_b)
        change -= sum(2 * (met[a][c] - met[b][c]) - 2 for c in with_a)
        # A swap that makes it a little worse now and then leads out of a dead end.
        if change > 0 and (change > 4 or rng.randrange(40)):
            continue
        for c in with_a:
            met[a][c] -= 1
            met[c][a] -= 1
            met[b][c] += 1
            met[c][b] += 1
        for c in with_b:
            met[b][c] -= 1
            met[c][b] -= 1
            met[a][c] += 1
            met[c][a] += 1
        line[x], line[y] = b, a
        cost += change
        if cost < least:
            kept, least = [list(x) for x in lines], cost
    return kept


def _seats(n: int, lines: list[list[int]], rng: random.Random) -> None:
    """Orders each pod, so that every entrant takes each place in the turn order equally often.

    That is always possible to within one game, because it is a balanced coloring of a bipartite graph."""
    sat = [[0] * 4 for _ in range(n)]
    for line in lines:
        for i, e in enumerate(line):
            sat[e][i % 4] += 1
    cost = sum(x * x for row in sat for x in row)
    games = [divmod(sum(row), 4) for row in sat]
    even = sum((4 - more) * each**2 + more * (each + 1) ** 2 for each, more in games)
    for _ in range(STEPS):
        if cost == even:
            break
        line = rng.choice(lines)
        pod, s, t = rng.randrange(len(line) // 4) * 4, rng.randrange(4), rng.randrange(4)
        a, b = line[pod + s], line[pod + t]
        change = 2 * (sat[a][t] - sat[a][s] + 1) + 2 * (sat[b][s] - sat[b][t] + 1)
        if s == t or change > 0:
            continue
        for e, here, there in ((a, s, t), (b, t, s)):
            sat[e][here] -= 1
            sat[e][there] += 1
        line[pod + s], line[pod + t] = b, a
        cost += change


def schedule(t: Tournament) -> list[tuple[list[list[int]], list[int]]]:
    """The pods of each round, each in turn order, and who has a bye in it."""
    n = len(t.entrants)
    byes = _byes(n, t.rounds, _rng(t.seed, "byes"))
    lines = _pods(n, byes, _rng(t.seed, "pods"))
    _seats(n, lines, _rng(t.seed, "seats"))
    pods = [[line[i : i + 4] for i in range(0, len(line), 4)] for line in lines]
    return list(zip(pods, byes, strict=True))


def cut_pods(seeds: list[int]) -> list[list[int]]:
    """The pods of an elimination step, from those still in it, best first. Each pod is in that order too.

    As TopDeck.gg seats them: with 16, the seeds 1 8 9 16, then 2 7 10 15, 3 6 11 14 and 4 5 12 13."""
    pods = len(seeds) // 4
    places = [(i, 2 * pods - 1 - i, 2 * pods + i, 4 * pods - 1 - i) for i in range(pods)]
    return [[seeds[x] for x in pod] for pod in places]


# --- the results


def read_results(league: Path) -> dict[str, tuple[list[str], str]]:
    """The pilots and the result of every game in league/results.csv."""
    file = league / "results.csv"
    lines = file.read_text("utf-8").splitlines()[1:] if file.is_file() else []
    rows = (line.strip().split(",") for line in lines if line.strip())
    return {x[0]: (x[1:5], x[6]) for x in rows if len(x) > 6}


def _played(t: Tournament, index: int, seats: list[int], results: dict) -> Game:
    """A game of the schedule with its result, under the number of its last try.

    The games are numbered from first_game in the order of the schedule. One that was aborted is played again under
    the number that is higher by the games of the whole tournament, so no two tries share a number."""
    tries = [str(t.first_game + again * t.games + index) for again in range(9)]
    name = next((x for x in tries if results.get(x, ([], ""))[1] != "aborted"), None)
    if name is None:
        raise Refused(
            f"Game {tries[0]} was aborted {len(tries)} times, at last as game {tries[-1]}. "
            "Find out why before it is played again."
        )
    game = Game(name, seats)
    if name not in results:
        return game
    pilots, result = results[name]
    if pilots != [t.entrants[e].pilot for e in seats]:
        raise Refused(
            f"league/results.csv has other pilots for game {name}: {', '.join(pilots)}. {OTHER_GAMES}"
        )
    won = re.fullmatch(r"P([0-3]) \S+", result)
    if not won and result != "draw":
        raise Refused(
            f"league/results.csv: the result of game {name} is {result!r}, not a win or a draw."
        )
    game.result = int(won[1]) if won else DRAWN
    return game


@dataclass
class Standing:
    entrant: int
    points: int = 0
    wins: int = 0
    draws: int = 0
    games: int = 0
    byes: int = 0
    head_to_head: int | None = None  # None: nobody else has these points
    opponents: Fraction = Fraction(0)
    lot: int = 0

    @property
    def rate(self) -> Fraction:
        return max(FLOOR, Fraction(self.wins, self.games)) if self.games else FLOOR


def standings(t: Tournament, rounds: list[Stage]) -> list[Standing]:
    """The entrants after these rounds, best first.

    By points: 5 for a win or a bye, 1 for a draw. Then by the points from the games against those with the same
    points, each game counted once for each of them in it. Then by the win rate of the opponents, at least 0.2 each,
    which is also what the three opponents of a bye count as. Then by a lot that the seed draws."""
    table = [Standing(e) for e in range(len(t.entrants))]
    ended = [x for stage in rounds for x in stage.games if x.result is not None]
    for game in ended:
        for seat, e in enumerate(game.seats):
            row = table[e]
            row.games += 1
            row.wins += game.result == seat
            row.draws += game.result == DRAWN
            row.points += WIN if game.result == seat else DRAW if game.result == DRAWN else 0
    for stage in rounds:
        for e in stage.byes if stage.done else []:
            table[e].byes += 1
            table[e].points += WIN
    for row in table:
        rates = [FLOOR] * (3 * row.byes)
        level = {x.entrant for x in table if x.points == row.points} - {row.entrant}
        for game in ended:
            if row.entrant not in game.seats:
                continue
            others = [e for e in game.seats if e != row.entrant]
            rates += [table[e].rate for e in others]
            won = game.seats[game.result] == row.entrant if game.result != DRAWN else False
            mine = WIN if won else DRAW if game.result == DRAWN else 0
            if level:
                row.head_to_head = (row.head_to_head or 0) + mine * len(level & set(others))
        row.opponents = sum(rates, Fraction(0)) / len(rates) if rates else Fraction(0)
    for lot, e in enumerate(_rng(t.seed, "lot").sample(range(len(table)), len(table))):
        table[e].lot = lot
    return sorted(table, key=lambda x: (-x.points, -(x.head_to_head or 0), -x.opponents, x.lot))


def stages(t: Tournament, results: dict) -> Iterator[Stage]:
    """The rounds, and then each step of the elimination as far as the results decide who is in it."""
    n, rounds = len(t.entrants), []
    after = (
        f"the {t.cut} pilots with the most points play on, in elimination games" if t.cut else ""
    )
    after = after or "the pilot with the most points wins it"
    index = 0  # of the next game in the schedule
    for r, (pods, byes) in enumerate(schedule(t), 1):
        about = f"This game is round {r} of {t.rounds} of a tournament of {n} pilots: after the rounds, {after}."
        games = [_played(t, index + i, pod, results) for i, pod in enumerate(pods)]
        index += len(pods)
        board = standings(t, rounds) if rounds and all(x.done for x in rounds) else []
        rounds.append(Stage(f"Round {r}", games, byes, f"{about} P0 takes the first turn.", board))
    yield from rounds
    if not t.cut or not all(x.done for x in rounds):
        return
    place = {row.entrant: i for i, row in enumerate(standings(t, rounds))}
    left = sorted(place, key=place.get)[: t.cut]
    while len(left) > 1:
        last = len(left) == 4
        title = "Final" if last else f"Top {len(left)}"
        about = (
            f"This is {'the final' if last else 'an elimination game'} of a tournament: only its winner "
            f"{'wins the tournament' if last else 'plays on'}. If it is a draw, P0 does, who stood highest after "
            "the rounds, so a draw is a loss for P1, P2 and P3. P0 takes the first turn."
        )
        pods = cut_pods(left)
        stage = Stage(title, [_played(t, index + i, pod, results) for i, pod in enumerate(pods)])
        index += len(pods)
        stage.about, stage.elimination = about, True
        yield stage
        if not stage.done:
            return
        left = sorted((x.goes_on for x in stage.games), key=place.get)


def winner(t: Tournament, all_stages: list[Stage]) -> int | None:
    """The entrant that won the tournament, once it is over."""
    if not all(x.done for x in all_stages):
        return None
    if t.cut:
        last = all_stages[-1]
        return (
            last.games[0].goes_on if len(all_stages) > t.rounds and len(last.games) == 1 else None
        )
    return standings(t, all_stages)[0].entrant


# --- what it prints


def _columns(rows: list[tuple]) -> Iterator[str]:
    widths = [max(len(str(x)) for x in column) for column in zip(*rows, strict=True)]
    for row in rows:
        yield "  ".join(str(x).ljust(w) for x, w in zip(row, widths, strict=True)).rstrip()


def show(t: Tournament, all_stages: list[Stage]) -> str:
    cut = f"then the best {t.cut} play on" if t.cut else "which decide it"
    out = [f"Tournament {t.name}: {len(t.entrants)} entrants, {t.rounds} rounds, {cut}."]
    for stage in all_stages:
        out.append(f"\n{stage.title}, P0 to P3")
        rows = []
        for game in stage.games:
            end = "not played"
            if game.result is not None:
                end = "draw" if game.result == DRAWN else f"won by P{game.result}"
                if stage.elimination and game.result == DRAWN:
                    end = "draw, so P0 plays on"
            who = (t.entrants[e].pilot for e in game.seats)
            rows.append((f"game {game.name}", *who, end))
        out += [f"  {x}" for x in _columns(rows)]
        if stage.byes:
            out.append("  bye: " + ", ".join(t.entrants[e].pilot for e in stage.byes))
    rounds = all_stages[: t.rounds]
    done = sum(x.done for x in rounds)
    if not any(x.result is not None for stage in rounds for x in stage.games):
        return "\n".join(out)
    out.append(f"\nStandings after {done} of {t.rounds} rounds")
    rows = [("", "PILOT", "MODEL", "POINTS", "WON", "DRAWN", "LOST", "BYES", "TIED", "OPPONENTS")]
    for i, row in enumerate(standings(t, rounds), 1):
        who = t.entrants[row.entrant]
        lost = row.games - row.wins - row.draws
        tied = "-" if row.head_to_head is None else row.head_to_head
        numbers = (
            row.points,
            row.wins,
            row.draws,
            lost,
            row.byes,
            tied,
            f"{float(row.opponents):.3f}",
        )
        rows.append((i, who.pilot, who.model, *numbers))
    out += [f"  {x}" for x in _columns(rows)]
    out.append(
        "  TIED: points from the games against those with the same points. OPPONENTS: their win rate."
    )
    won = winner(t, all_stages)
    if won is not None:
        out.append(f"\nWinner: {t.entrants[won].pilot}, played by {t.entrants[won].model}")
    return "\n".join(out)


# --- playing


def _place(t: Tournament, board: list[Standing], entrant: int) -> str:
    """What a pilot is told of the standings before a round: everybody's points, and its own place.

    It names pilots by ID and deck, as a table does. Never the models, which opponents do not see."""
    if not board:
        return ""

    def who(e: int) -> str:
        ident, deck = t.entrants[e].pilot.split("/")
        return f"{ident} ({deck})"

    rows = [f"{i}. {who(x.entrant)} {x.points}" for i, x in enumerate(board, 1)]
    place, mine = next((i, x) for i, x in enumerate(board, 1) if x.entrant == entrant)
    ident = t.entrants[entrant].pilot.split("/")[0]
    return (
        f" The standings before this round, with each pilot's points: {', '.join(rows)}."
        f" You are {ident}, in place {place} of {len(board)} with {mine.points} points."
    )


def _seat(t: Tournament, league: Path, stage: Stage) -> None:
    """Adds the games of a stage that are not there yet to league/seating.csv, which start.sh reads.

    As the first draw of a league does, it makes what a league needs and does not have: the folder for the logs,
    league/ID, where finish.sh saves each game, and league/pilots.txt, with the entrants and their models."""
    file = league / "seating.csv"
    lines = file.read_text("utf-8").splitlines() if file.is_file() else []
    seated = {x.split(",")[0]: x.split(",")[1:5] for x in lines[1:]}
    rows = []
    for game in stage.games:
        pilots = [t.entrants[e].pilot for e in game.seats]
        if seated.get(game.name, pilots) != pilots:
            raise Refused(
                f"league/seating.csv has other pilots for game {game.name}: "
                f"{', '.join(seated[game.name])}. {OTHER_GAMES}"
            )
        if game.name not in seated:
            out = "+".join(t.entrants[e].pilot for e in stage.byes)
            rows.append(f"{game.name},{','.join(pilots)},{out}\n")
    if not any(league.glob("[0-9]*")):
        # Named as draw.py names it: the time in UTC, and random digits, so that two machines never make the same.
        (league / f"{time.strftime('%Y%m%d-%H%M', time.gmtime())}-{secrets.token_hex(2)}").mkdir()
    if not (league / "pilots.txt").exists():
        entered = "".join(f"{x.pilot} {x.model}\n" for x in t.entrants)
        (league / "pilots.txt").write_text(entered, "utf-8", newline="\n")
    header = "" if lines else "game,seat1,seat2,seat3,seat4,sits_out\n"
    with file.open("a", encoding="utf-8", newline="\n") as f:
        f.write(header + "".join(rows))


async def play(
    t: Tournament,
    stage: Stage,
    league: Path,
    roster: RosterConfig,
    tables: list[int],
    run: Callable,
    **how,
) -> bool:
    """Plays the games of a stage that have no result, as many at once as there are tables. True if all were saved."""
    games = [x for x in stage.games if x.result is None]
    specs, problems = {}, []
    for e in sorted({e for game in games for e in game.seats}):
        who = t.entrants[e]
        try:
            specs[e] = roster.spec(who.model, who.pilot)
        except ValueError as error:
            problems.append(str(error))
            continue
        problems += [
            f"{who.pilot} ({who.model}): {x}" for x in get_adapter(specs[e].kind).problems(specs[e])
        ]
    if problems:
        raise Refused("These pilots cannot start, so no table was opened:\n" + "\n".join(problems))
    _seat(t, league, stage)
    free = asyncio.Queue()
    for table in tables:
        free.put_nowait(table)

    async def one(game: Game) -> bool:
        table = await free.get()
        try:
            outcome = await run(
                game.name,
                table=table,
                seed=game_seed(t.seed, game.name),
                about=[stage.about + _place(t, stage.board, e) for e in game.seats],
                seat_overrides={f"p{i}": specs[e] for i, e in enumerate(game.seats)},
                roster=roster,
                league_dir=league,
                **how,
            )
        except (GameError, OSError, ValueError) as error:
            print(f"Game {game.name} was not played. {error}", file=sys.stderr, flush=True)
            return False
        finally:
            free.put_nowait(table)
        if outcome.finish_error:
            print(
                f"Game {game.name} was not saved. {outcome.finish_error}",
                file=sys.stderr,
                flush=True,
            )
        return outcome.saved

    return all(await asyncio.gather(*map(one, games)))


def _tables(text: str) -> list[int]:
    found = re.fullmatch(r"([0-9]+)(?:-([0-9]+))?", text)
    first, last = (int(found[1]), int(found[2] or found[1])) if found else (0, 0)
    if not 1 <= first <= last <= 10:
        raise argparse.ArgumentTypeError(
            f"{text!r} is not a table or a range of tables, such as 3 or 1-4"
        )
    return list(range(first, last + 1))


def options() -> argparse.ArgumentParser:
    args = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    args.add_argument("name", metavar="NAME", help="of league/tournaments/NAME.toml")
    args.add_argument(
        "--play", action="store_true", help="play the next round, all its games at once"
    )
    args.add_argument(
        "--to-the-end", action="store_true", help="with --play: round after round, to the winner"
    )
    args.add_argument(
        "--roster", type=Path, metavar="PATH", help="the profiles that the entrants name"
    )
    args.add_argument(
        "--tables", type=_tables, default=_tables("1-10"), metavar="N-M", help="default: 1-10"
    )
    args.add_argument("--notebooks", choices=NOTEBOOK_MODES, help="default: shared")
    args.add_argument("--mcp-mode", choices=MCP_MODES, help="default: docker")
    args.add_argument("--host", help="where the tables answer. Default: 127.0.0.1")
    return args


def main(
    argv: list[str] | None = None, league: Path = ROOT / "league", run: Callable = run_game
) -> int:
    args = options().parse_args(argv)
    how = {"notebooks": args.notebooks, "mcp_mode": args.mcp_mode, "host": args.host}
    try:
        t = read_tournament(league, args.name)
        roster = RosterConfig.load(args.roster) if args.roster else RosterConfig()
        saved = True
        while args.play and saved:
            now = next((x for x in stages(t, read_results(league)) if not x.done), None)
            if now is None:
                break
            print(f"{now.title} of tournament {t.name} starts.", file=sys.stderr, flush=True)
            saved = asyncio.run(play(t, now, league, roster, args.tables, run, **how))
            if not args.to_the_end:
                break
        all_stages = list(stages(t, read_results(league)))
    except (Refused, ValueError) as e:
        print(e, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Stopped.", file=sys.stderr)  # run_game has said which tables it left open, if any
        return 130
    print(show(t, all_stages))
    if not saved:
        print("\nNot every game has a result. Run this again to play those.", file=sys.stderr)
    return 0 if saved else 1


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")  # Windows consoles cannot show every character
    sys.exit(main())
