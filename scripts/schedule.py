"""Who plays whom in a tournament: the pods of each round, their turn order, the byes and the pods of the elimination.

Everything comes from the seed of its file. Needs only the standard library, because league.py, which imports it, runs in
the container too."""

import hashlib
import random
from dataclasses import dataclass
from itertools import combinations

STEPS = (
    150_000  # how long to look for better pods or seats. More does not help the sizes that we tried
)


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


def _rng(seed: int, what: str) -> random.Random:
    """Only whole numbers are taken from it, so that every machine finds the same schedule."""
    return random.Random(int.from_bytes(hashlib.sha256(f"{seed}/{what}".encode()).digest(), "big"))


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
