"""The points of a tournament, and how far its results have taken it: who plays on, and who has won.

The same file and results always give the same. Needs only the standard library, as schedule.py does."""

from dataclasses import dataclass, field
from fractions import Fraction

import seat_numbers
from schedule import Tournament, _rng, cut_pods, schedule

WIN, DRAW = 5, 1  # points. A bye counts as a win
FLOOR = Fraction(
    1, 5
)  # the least win rate that an opponent counts with, and that of the three opponents of a bye
DRAWN = -1  # the result of a game that nobody won
TRIES = 9  # the numbers that a game can have, because one that was aborted is played again under another


class Refused(Exception):
    """The tournament cannot be shown or played. The text says why."""


@dataclass
class Game:
    name: str  # its number in the league. A game that was aborted is played again under another
    seats: list[int]  # entrants in turn order, P1 first
    result: int | None = (
        None  # the index in seats of the winner, DRAWN, or None while it is not played
    )

    @property
    def winner(self) -> int | None:
        """The entrant that won. None after a draw, and while it is not played."""
        return None if self.result in (None, DRAWN) else self.seats[self.result]

    def points(self, entrant: int) -> int:
        """What one of its entrants has from it."""
        if self.result == DRAWN:
            return DRAW
        return WIN if self.winner == entrant else 0

    @property
    def goes_on(self) -> int:
        """The entrant that an elimination game sends on: its winner, or after a draw the one that stood highest."""
        return self.seats[0] if self.winner is None else self.winner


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

    @property
    def done(self) -> bool:
        return all(x.result is not None for x in self.games)


@dataclass
class Course:
    """A tournament as far as its results decide it."""

    rounds: list[Stage]
    elimination: list[Stage] = field(default_factory=list)  # only one of each game plays on
    winner: int | None = None  # the entrant, once it is over

    @property
    def next(self) -> Stage | None:
        """The stage to play."""
        return next((x for x in [*self.rounds, *self.elimination] if not x.done), None)


def _number(t: Tournament, index: int, again: int) -> str:
    """The number in the league of a game of the schedule, at one of its tries.

    The games are numbered from first_game in the order of the schedule. One that was aborted is played again under
    the number that is higher by the games of the whole tournament, so no two tries share a number."""
    return str(t.first_game + again * t.games + index)


def other_pilots_advice(t: Tournament, results: dict) -> str:
    """What to do when a game of the league has the number of one of the tournament's."""
    pods = [pod for round_pods, _ in schedule(t) for pod in round_pods]
    begun = any(
        results.get(_number(t, i, again), ([], ""))[0] == [t.entrants[e].pilot for e in pod]
        for i, pod in enumerate(pods)
        for again in range(TRIES)
    )
    if begun:
        return (
            "That game of the league took a number of this tournament. The tournament's games keep their numbers, "
            "so do not change first_game."
        )
    return "If the league has other games, set first_game in the tournament's file to a number after them."


def _played(t: Tournament, index: int, seats: list[int], results: dict) -> Game:
    """A game of the schedule with its result, under the number of its last try."""
    tries = [_number(t, index, again) for again in range(TRIES)]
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
            f"league/results.csv has other pilots for game {name}: {', '.join(pilots)}. "
            + other_pilots_advice(t, results)
        )
    won = seat_numbers.winner(result)
    if not won and result != "draw":
        raise Refused(
            f"league/results.csv: the result of game {name} is {result!r}, not a win or a draw."
        )
    game.result = won[0] - 1 if won else DRAWN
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
        for e in game.seats:
            row = table[e]
            row.games += 1
            row.wins += game.winner == e
            row.draws += game.result == DRAWN
            row.points += game.points(e)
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
            if level:
                mine = game.points(row.entrant)
                row.head_to_head = (row.head_to_head or 0) + mine * len(level & set(others))
        row.opponents = sum(rates, Fraction(0)) / len(rates) if rates else Fraction(0)
    for lot, e in enumerate(_rng(t.seed, "lot").sample(range(len(table)), len(table))):
        table[e].lot = lot
    return sorted(table, key=lambda x: (-x.points, -(x.head_to_head or 0), -x.opponents, x.lot))


def course(t: Tournament, results: dict) -> Course:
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
        rounds.append(Stage(f"Round {r}", games, byes, f"{about} P1 takes the first turn.", board))
    if not all(x.done for x in rounds):
        return Course(rounds)
    place = {row.entrant: i for i, row in enumerate(standings(t, rounds))}
    left = sorted(place, key=place.get)[: t.cut or 1]  # without a cut, the best wins
    elimination = []
    while len(left) > 1:
        last = len(left) == 4
        title = "Final" if last else f"Top {len(left)}"
        about = (
            f"This is {'the final' if last else 'an elimination game'} of a tournament: only its winner "
            f"{'wins the tournament' if last else 'plays on'}. If it is a draw, P1 does, who stood highest after "
            "the rounds, so a draw is a loss for P2, P3 and P4. P1 takes the first turn."
        )
        pods = cut_pods(left)
        games = [_played(t, index + i, pod, results) for i, pod in enumerate(pods)]
        index += len(pods)
        elimination.append(Stage(title, games, about=about))
        if not elimination[-1].done:
            return Course(rounds, elimination)
        left = sorted((x.goes_on for x in games), key=place.get)
    return Course(rounds, elimination, left[0])
