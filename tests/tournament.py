#!/usr/bin/env python3
"""tournament.py : checks scripts/tournament.py: its pods and seats, its standings, its elimination, and what it starts.

The games are pretend: they only write a result, as finish.sh does. Needs no container, no packages and no keys."""

import asyncio
import contextlib
import importlib.util
import io
import re
import shutil
import tempfile
from collections import Counter
from itertools import combinations
from pathlib import Path
from types import SimpleNamespace

from pilot_helpers import ROOT, check, clean_environment, finish

spec = importlib.util.spec_from_file_location("organizer", ROOT / "scripts/tournament.py")
organizer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(organizer)
# The script has put scripts/ on the path, where its other parts are.
from schedule import Entrant, Tournament, cut_pods, schedule
from standings import DRAWN, FLOOR, Game, Stage, standings

from league import reserved

clean_environment()
DECKS = ["kinnan", "yuriko", "winota", "rog-si"]


def entrants(count):
    return [(f"pilot-{i:02}", DECKS[i % 4], f"openai:model-{i}") for i in range(1, count + 1)]


def tournament(count, rounds, cut=0, seed=7):
    who = [Entrant(f"{pilot}/{deck}", model) for pilot, deck, model in entrants(count)]
    return Tournament("cup", seed, rounds, cut, who)


# --- the pods and the seats

t = tournament(16, 5)
plan = schedule(t)
met = Counter(pair for pods, _ in plan for pod in pods for pair in combinations(sorted(pod), 2))
check("16 entrants in 5 rounds all meet once", set(met.values()) == {1} and len(met) == 120, met)
sat = Counter((e, seat) for pods, _ in plan for pod in pods for seat, e in enumerate(pod))
check("and take each place in the turn order once or twice", set(sat.values()) <= {1, 2}, sat)
check("as often first as anybody else", {sat[e, 0] for e in range(16)} <= {1, 2}, sat)
check("the same file gives the same schedule", schedule(tournament(16, 5)) == plan)
check("another seed gives another", schedule(tournament(16, 5, seed=8)) != plan)
plan = schedule(tournament(16, 4))
sat = Counter((e, seat) for pods, _ in plan for pod in pods for seat, e in enumerate(pod))
check(
    "in 4 rounds everybody takes each place once", set(sat.values()) == {1} and len(sat) == 64, sat
)
plan = schedule(tournament(10, 4))
byes = Counter(e for _, out in plan for e in out)
check("ten entrants: two have a bye each round", all(len(out) == 2 for _, out in plan), plan)
check("and nobody has two byes before all had one", set(byes.values()) == {1}, byes)
whole = [sorted([e for pod in pods for e in pod] + out) == list(range(10)) for pods, out in plan]
check("everybody plays once in a round, or has the bye", all(whole), plan)
got = cut_pods(list(range(1, 17)))
want = [[1, 8, 9, 16], [2, 7, 10, 15], [3, 6, 11, 14], [4, 5, 12, 13]]
check("the pods of the best 16, each with its best seed first", got == want, got)
seeds = {organizer.game_seed(7, str(i)) for i in range(4)} | {organizer.game_seed(8, "0")}
check("every game has shuffles of its own", len(seeds) == 5 and all(0 <= x < 10**18 for x in seeds))

# --- the standings


def stage(*games, byes=()):
    """Games as (seats, result), where the result is the seat that won, or DRAWN."""
    made = [Game(f"g{i}", list(seats), result) for i, (seats, result) in enumerate(games)]
    return Stage("Round", made, list(byes))


def order(t, *rounds):
    return [(x.entrant, x.points) for x in standings(t, list(rounds))]


t = tournament(9, 2)
first = stage(((0, 1, 2, 3), 0), ((4, 5, 6, 7), DRAWN), byes=[8])
got = dict(order(t, first))
want = {0: 5, 8: 5, 4: 1, 5: 1, 6: 1, 7: 1, 1: 0, 2: 0, 3: 0}
check("5 points for a win or a bye, 1 for a draw, 0 for a loss", got == want, got)
rows = {x.entrant: x for x in standings(t, [first])}
check("the three opponents of a bye count as 0.2 each", rows[8].opponents == FLOOR, rows[8])
# 1 lost to 0, who won its only game, and to 2 and 3, who won none and count as 0.2 all the same.
want = (1 + 2 * FLOOR) / 3
check("an opponent counts as 0.2 at least", rows[1].opponents == want, rows[1])
unfinished = stage(((4, 0, 1, 8), None), byes=[3])
check(
    "the bye of an unfinished round does not count yet", dict(order(t, first, unfinished))[3] == 0
)

# 0, 1, 2 and 7 end with 5 points each, and 4 with 10.
t = tournament(8, 3)
played = [
    stage(((0, 1, 2, 3), 1), ((4, 5, 6, 7), 0)),
    stage(((0, 4, 5, 6), 0), ((1, 2, 3, 7), 3)),
    stage(((0, 4, 7, 5), 1), ((1, 2, 3, 6), 1)),
]
rows = {x.entrant: x for x in standings(t, played)}
got = [rows[e].head_to_head for e in (1, 7, 2, 0)]
check("the points from the games against those with the same points", got == [10, 10, 5, 0], got)
check("nobody has the same points: no such number", rows[4].head_to_head is None, rows[4])
better = rows[0].opponents == rows[7].opponents > rows[1].opponents
check("0 and 7 had stronger opponents than 1", better, rows)
got = [e for e, points in order(t, *played) if points == 5]
check("those games count first, and then the opponents' win rate", got == [7, 1, 2, 0], got)
check("after the points", order(t, *played)[0] == (4, 10), order(t, *played))
t = tournament(8, 1)
level = stage(((0, 1, 2, 3), DRAWN), ((4, 5, 6, 7), DRAWN))
got = [e for e, _ in order(t, level)]
same = [e for e, _ in order(tournament(8, 1), level)]
check("all level: a lot that the seed draws", got != list(range(8)) and got == same, got)
check("and another seed another lot", got != [e for e, _ in order(tournament(8, 1, seed=8), level)])

# --- the file

folder = Path(tempfile.mkdtemp(prefix="cedh-tournament-"))
league = folder / "league"
shutil.copytree(ROOT / "decks", folder / "decks")
(league / "tournaments").mkdir(parents=True)
shutil.copy(ROOT / "examples/tournament.toml", league / "tournaments/example.toml")


def write(count, rounds, cut, more="", name="cup", seed=7):
    lines = [f'  {{ pilot = "{p}", deck = "{d}", model = "{m}" }},' for p, d, m in entrants(count)]
    text = (
        f"seed = {seed}\nrounds = {rounds}\ncut = {cut}\n{more}entrants = [\n"
        + "\n".join(lines)
        + "\n]\n"
    )
    (league / f"tournaments/{name}.toml").write_text(text, "utf-8")
    return text


def refuses(what, why, old, new):
    text = write(8, 3, 4)
    assert old in text
    (league / "tournaments/cup.toml").write_text(text.replace(old, new, 1), "utf-8")
    code, _, said = organize("cup")
    check(f"refuses {what}", code == 2 and why in said, (code, said))


RESULTS = {}  # game: the seat that wins, "draw", "aborted", "lost" for a table that fails, or "broken" for an error that nobody expects. Otherwise P2 wins
started = []
at_once = [0, 0]  # now, and the most


async def pretend_game(game, **how):
    """In the place of run_game: plays nothing, and writes the row that finish.sh adds to league/results.csv."""
    started.append((game, how))
    at_once[0] += 1
    at_once[1] = max(at_once)
    await asyncio.sleep(0.01)
    at_once[0] -= 1
    result = RESULTS.get(game, 1)
    if result == "lost":
        raise organizer.GameError("table 1 is busy")
    if result == "broken":
        raise RuntimeError("out of luck")
    seating = (league / "seating.csv").read_text("utf-8").splitlines()
    row = next(x for x in seating if x.split(",")[0] == game)
    end = f"seat {result + 1} Name" if isinstance(result, int) else result
    file = league / "results.csv"
    header = "" if file.is_file() else "game,seat1,seat2,seat3,seat4,sits_out,result,turn,seed\n"
    with file.open("a", encoding="utf-8") as f:
        f.write(f"{header}{row},{end},9,{how['seed']}\n")
    return SimpleNamespace(saved=True, finish_error=None)


def organize(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = organizer.main(list(args), league=league, run=pretend_game)
    return code, out.getvalue(), err.getvalue()


try:
    code, out, said = organize("example")
    good = code == 0 and "game 7 " in out and "game 8" not in out
    check("the example is a tournament, with numbered games", good, (code, out, said))
    check("in which a deck may be entered twice", out.count("/kinnan") == 8, out)
    check("and nothing was played", "Standings" not in out and not started, out)
    refuses("a missing seed", "seed", "seed = 7\n", "")
    refuses("no rounds", "rounds", "rounds = 3", "rounds = 0")
    refuses("a cut that leaves no pods of four", "cut", "cut = 4", "cut = 8")
    refuses("a deck that does not exist", "'kinan'", '"kinnan"', '"kinan"')
    refuses("a pilot twice", "pilot-02 is entered twice", '"pilot-01"', '"pilot-02"')
    refuses(
        "an entrant without a model", "entrant 1 has no model", ', model = "openai:model-1"', ""
    )
    refuses("a misspelled setting", "'ronuds'", "rounds = 3", "rounds = 3\nronuds = 3")
    refuses("a first game that is no number", "first_game", "seed = 7\n", "first_game = -1\n")
    write(3, 3, 0)
    code, _, said = organize("cup")
    check("refuses three entrants", code == 2 and "four" in said, said)
    write(8, 3, 16)
    code, _, said = organize("cup")
    check("refuses a cut of more than there are", code == 2 and "cut" in said, said)
    code, _, said = organize("none")
    check(
        "says that there is no such file",
        code == 2 and "league/tournaments/none.toml" in said,
        said,
    )
    code, _, said = organize("../tournaments/cup")
    check("a tournament is a name, not a path", code == 2 and "letters" in said, said)

    # --- playing: 16 entrants, 2 rounds, then the best 16 and a final. Its 13 games are 0 to 3, 4 to 7, 8 to 11 and 12
    write(16, 2, 16, name="cup")
    t = organizer.read_tournament(league, "cup")
    first, second = [pods for pods, _ in schedule(t)]
    RESULTS.update({"1": "draw", "2": "aborted", "3": "lost"})
    code, out, said = organize("cup", "--play")
    games = [x[0] for x in started]
    check(
        "the first round starts, all its games",
        sorted(games) == ["0", "1", "2", "3"],
        games,
    )
    check("at the same time", at_once[1] == 4, at_once)
    check(
        "each at a table of its own",
        sorted(x[1]["table"] for x in started) == [1, 2, 3, 4],
        started,
    )
    how = dict(started)["0"]
    got = [how["seat_overrides"][f"p{i + 1}"].label for i in range(4)]
    check(
        "every seat with the model of its entrant",
        got == [t.entrants[e].model for e in first[0]],
        got,
    )
    check("with the seed of that game", how["seed"] == organizer.game_seed(7, "0"), how)
    check(
        "the pilots are told what the game decides",
        "round 1 of 2" in how["about"][0] and "16 pilots" in how["about"][0],
        how,
    )
    check(
        "and that the best go on",
        "the 16 pilots with the most points play on" in how["about"][0],
        how,
    )
    seating = (league / "seating.csv").read_text("utf-8").splitlines()
    want = "0," + ",".join(t.entrants[e].pilot for e in first[0]) + ","
    check("the game is seated in turn order, as a game of the league", want in seating, seating)
    logs = [x.name for x in league.glob("[0-9]*")]
    good = len(logs) == 1 and re.fullmatch(r"\d{8}-\d{4}-[0-9a-f]{4}", logs[0])
    check("a league without a folder for its logs gets one, as from a draw", good, logs)
    listed = (league / "pilots.txt").read_text("utf-8").splitlines()
    want = [f"{pilot}/{deck} {model}" for pilot, deck, model in entrants(16)]
    check("and without pilots.txt, one that lists the entrants and their models", listed == want)
    want = {"cup": range(9 * 13)}
    check(
        "a tournament that has begun reserves every number that its games may get, and no other one does",
        reserved(league) == want,
        reserved(league),
    )
    check(
        "a game that was not played: exit code 1",
        code == 1 and "Game 3 was not played" in said,
        (code, said),
    )
    check(
        "and the round is not over",
        "Standings after 0 of 2 rounds" in out and len(games) == 4,
        out,
    )
    check("the draw and the win are shown", "draw" in out and "won by P2" in out, out)

    del started[:]
    RESULTS.clear()
    code, out, said = organize("cup", "--play")
    games = sorted(x[0] for x in started)
    check("the next run plays only what is missing", games == ["15", "3"], games)
    again = dict(started)["15"]
    check(
        "an aborted game is played again under a number after the tournament's 13, with other shuffles",
        again["seed"] != organizer.game_seed(7, "2"),
        again,
    )
    check(
        "by the same pilots",
        [x.label for x in again["seat_overrides"].values()]
        == [t.entrants[e].model for e in first[2]],
        again,
    )
    check(
        "then the round is over", code == 0 and "Standings after 1 of 2 rounds" in out, (code, out)
    )

    del started[:]
    at_once[1] = 0
    code, out, said = organize("cup", "--play", "--tables", "3-4")
    games = sorted(x[0] for x in started)
    check("one run plays one round", games == ["4", "5", "6", "7"], games)
    told = dict(started)["4"]["about"]
    rounds = organizer.course(t, organizer.read_results(league)).rounds
    board = standings(t, rounds[:1])
    place = {x.entrant: (i, x.points) for i, x in enumerate(board, 1)}
    mine = [
        f"You are {t.entrants[e].pilot[:8]}, in place {place[e][0]} of 16 with {place[e][1]} points."
        for e in second[0]
    ]
    good = all(x in text for x, text in zip(mine, told))
    check("from round 2 on, each pilot is told its own place and points", good, (mine, told))
    best = t.entrants[board[0].entrant].pilot.split("/")
    good = all(f"1. {best[0]} ({best[1]}) {board[0].points}," in x for x in told)
    check("and the standings of all", good and all(x.count("pilot-") == 17 for x in told), told)
    check("without the models", not any("openai" in x or "notebooks" in x for x in told), told)
    check(
        "the first round has no standings", "standings" not in "".join(how["about"]), how["about"]
    )
    check("on the tables that it was given", {x[1]["table"] for x in started} == {3, 4}, started)
    check("never more games at once than tables", at_once[1] == 2 and len(started) == 4, at_once)
    at_once[1] = 0
    del started[:]
    RESULTS.update({"9": "draw", "12": "draw"})
    code, out, said = organize("cup", "--play", "--to-the-end", "--tables", "1-2")
    games = [x[0] for x in started]
    want = ["8", "9", "10", "11", "12"]
    check(
        "to the end: the best 16, then the final",
        sorted(games[:4], key=int) == want[:4] and games[4:] == want[4:],
        games,
    )
    check("two tables: two games at once", at_once[1] == 2, at_once)
    so_far = organizer.course(t, organizer.read_results(league))
    ranked = [x.entrant for x in standings(t, so_far.rounds)]
    how = dict(started)
    got = [x.label for x in how["8"]["seat_overrides"].values()]
    want = [t.entrants[ranked[i]].model for i in (0, 7, 8, 15)]
    check("the elimination seats the best seed first", got == want, (got, want))
    check("but not the standings", all("standings" not in x for x in how["8"]["about"]))
    about = how["8"]["about"][3]
    check(
        "its pilots are told that only the winner plays on",
        "only its winner plays on" in about and "a draw is a loss for P2, P3 and P4" in about,
        about,
    )
    check(
        "and those of the final what it decides",
        "the final" in how["12"]["about"][0] and "wins the tournament" in how["12"]["about"][0],
        how["12"],
    )
    # The winners were P2 of pods 1, 3 and 4, and P1 of pod 2 after its draw: seeds 8, 2, 6 and 5.
    got = [x.label for x in how["12"]["seat_overrides"].values()]
    want = [t.entrants[ranked[i]].model for i in (1, 4, 5, 7)]
    check("a draw sends the best seed of the pod on", got == want, (got, want))
    champion = t.entrants[ranked[1]]
    check(
        "and a drawn final is won by its best seed",
        f"Winner: {champion.pilot}, played by {champion.model}" in out,
        out,
    )
    check("which ends the tournament", code == 0 and so_far.winner == ranked[1], code)
    del started[:]
    code, out, said = organize("cup", "--play", "--to-the-end")
    check("nothing is played after the end", code == 0 and not started and "Winner" in out, started)
    check(
        "and a tournament that is over reserves no numbers",
        reserved(league) == {},
        reserved(league),
    )
    check("all its logs go to the one folder", [x.name for x in league.glob("[0-9]*")] == logs)

    # --- a league with other games
    write(8, 1, 0, name="clash")
    code, out, said = organize("clash", "--play")
    check(
        "refuses the numbers of other games of the league",
        code == 2
        and not started
        and "other pilots for game 0" in said
        and "set first_game" in said,
        (code, said),
    )

    write(8, 1, 0, name="broken", more="first_game = 50\n")
    del started[:]
    RESULTS.update({"50": "broken"})
    code, out, said = organize("broken", "--play")
    good = code == 1 and "Game 50 was not played. RuntimeError: out of luck" in said
    check("an error that nobody expects is one game not played", good, (code, said))
    check("and the other games of the round go on", "won by P2" in out, out)
    del started[:]

    # --- pilots that cannot start
    write(8, 2, 0, name="bad", more="first_game = 100\n")
    text = (
        (league / "tournaments/bad.toml")
        .read_text("utf-8")
        .replace("openai:model-3", "nobody:model-3")
    )
    (league / "tournaments/bad.toml").write_text(text, "utf-8")
    seated = (league / "seating.csv").read_text("utf-8")
    code, out, said = organize("bad", "--play")
    check(
        "a pilot that cannot start stops the round before any table opens",
        code == 2 and not started and "pilot-03" in said,
        (code, said),
    )
    check("and seats nobody", (league / "seating.csv").read_text("utf-8") == seated)
    write(9, 1, 0, name="short", more="first_game = 200\n")
    RESULTS.update({"200": 0, "201": 2})
    code, out, said = organize("short", "--play")
    t = organizer.read_tournament(league, "short")
    (out_of_it,) = schedule(t)[0][1]
    seating = (league / "seating.csv").read_text("utf-8").splitlines()
    rows = [x for x in seating if x.split(",")[0] in ("200", "201")]
    good = len(rows) == 2 and all(x.endswith("," + t.entrants[out_of_it].pilot) for x in rows)
    check("first_game numbers its games, and the bye of the round sits out", good, seating[-3:])
    best = standings(t, organizer.course(t, organizer.read_results(league)).rounds)[0]
    check(
        "without a cut, the best after the rounds wins",
        f"Winner: {t.entrants[best.entrant].pilot}" in out and best.points == 5,
        out,
    )
    file = league / "results.csv"
    file.write_text(file.read_text("utf-8").replace("\n200,pilot-", "\n200,pilot-9", 1), "utf-8")
    code, out, said = organize("short")
    check(
        "refuses results of other pilots",
        code == 2 and "other pilots for game 200" in said,
        (code, said),
    )
    good = "That game of the league took" in said and "keep their numbers" in said
    check(
        "and once it has results of its own, first_game stays",
        good and "set first_game" not in said,
        said,
    )
    check("and keeps its numbers reserved", "short" in reserved(league), reserved(league))
finally:
    shutil.rmtree(folder)
finish()
