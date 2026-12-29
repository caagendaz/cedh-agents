#!/usr/bin/env python3
"""tournament.py NAME [--play] : shows a tournament's schedule and standings, or plays its next round.

A tournament is league/tournaments/NAME.toml, with its seed, its rounds, its cut and its entrants.
examples/tournament.toml explains the file, and PILOTS.md the rules. Runs on your machine, not in the
container, and starts the pilots as play.py does, so an entrant can be any pilot that play.py knows.

Nothing here is decided by a model. The file fixes every pod, seat and shuffle, and league/results.csv gives the
standings, so the same file and results always show the same tournament.

Its games are games of the league: they have numbers, and their rows and logs are where draw.py and finish.sh put those
of any game, so share.py shares them too."""

import argparse
import asyncio
import hashlib
import re
import sys
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from schedule import Tournament
from standings import (
    DRAWN,
    Course,
    Game,
    Refused,
    Stage,
    Standing,
    course,
    other_pilots_advice,
    standings,
)
from tournament_reports import review_prompt, save_reports

from league import SeatedOtherwise, create, read_results, read_tournament, seat_games
from pilots.adapters import get_adapter
from pilots.common import columns
from pilots.config import RosterConfig
from pilots.runner import check_pilots, run_game
from pilots.table import GameError
from pilots.types import MCP_MODES, NOTEBOOK_MODES


def game_seed(seed: int, game: str) -> int:
    """The seed of one game. A game that is played again has another number, and so other shuffles."""
    return int.from_bytes(hashlib.sha256(f"{seed}/{game}".encode()).digest(), "big") % 10**18


# --- what it prints


def show(t: Tournament, so_far: Course) -> str:
    cut = f"then the best {t.cut} play on" if t.cut else "which decide it"
    out = [f"Tournament {t.name}: {len(t.entrants)} entrants, {t.rounds} rounds, {cut}."]
    for stage in [*so_far.rounds, *so_far.elimination]:
        out.append(f"\n{stage.title}, P1 to P4")
        rows = []
        for game in stage.games:
            end = "not played"
            if game.result is not None:
                end = "draw" if game.result == DRAWN else f"won by P{game.result + 1}"
                if stage in so_far.elimination and game.result == DRAWN:
                    end = "draw, so P1 plays on"
            who = (t.entrants[e].pilot for e in game.seats)
            rows.append((f"game {game.name}", *who, end))
        out += [f"  {x}" for x in columns(rows)]
        if stage.byes:
            out.append("  bye: " + ", ".join(t.entrants[e].pilot for e in stage.byes))
    rounds = so_far.rounds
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
    out += [f"  {x}" for x in columns(rows)]
    out.append(
        "  TIED: points from the games against those with the same points. OPPONENTS: their win rate."
    )
    if so_far.winner is not None:
        won = t.entrants[so_far.winner]
        out.append(f"\nWinner: {won.pilot}, played by {won.model}")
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
    league/ID, and league/pilots.txt, with the entrants and their models."""
    out = "+".join(t.entrants[e].pilot for e in stage.byes)
    games = [(x.name, [t.entrants[e].pilot for e in x.seats], out) for x in stage.games]
    try:
        seat_games(league, games)
    except SeatedOtherwise as e:
        raise Refused(f"{e}. {other_pilots_advice(t, read_results(league))}") from e
    if not (league / "pilots.txt").exists():
        entered = "".join(f"{x.pilot} {x.model}\n" for x in t.entrants)
        create(league, league / "pilots.txt", entered)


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
    specs = {}
    for e in sorted({e for game in games for e in game.seats}):
        specs[e] = roster.spec(t.entrants[e].model, t.entrants[e].pilot)
    check_pilots(((t.entrants[e].pilot, spec) for e, spec in specs.items()), get_adapter)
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
                about=[
                    stage.about + _place(t, stage.board, e) + review_prompt(t) for e in game.seats
                ],
                seat_overrides={f"p{i + 1}": specs[e] for i, e in enumerate(game.seats)},
                roster=roster,
                league_dir=league,
                **how,
            )
        except Exception as error:  # noqa: BLE001 the other games of the round go on
            known = isinstance(error, (GameError, OSError, ValueError))
            why = error if known else f"{type(error).__name__}: {error}"
            print(f"Game {game.name} was not played. {why}", file=sys.stderr, flush=True)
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
    args.add_argument(
        "--reports", action="store_true", help="regenerate reports for a finished tournament"
    )
    return args


def main(
    argv: list[str] | None = None, league: Path = ROOT / "league", run: Callable = run_game
) -> int:
    args = options().parse_args(argv)
    if args.reports and args.play:
        print("--reports does not play games; omit --play.", file=sys.stderr)
        return 2
    how = {"notebooks": args.notebooks, "mcp_mode": args.mcp_mode, "host": args.host}
    try:
        t = read_tournament(league, args.name)
        roster = RosterConfig.load(args.roster) if args.roster else RosterConfig()
        saved = True
        while args.play and saved:
            now = course(t, read_results(league)).next
            if now is None:
                break
            print(f"{now.title} of tournament {t.name} starts.", file=sys.stderr, flush=True)
            saved = asyncio.run(play(t, now, league, roster, args.tables, run, **how))
            if not args.to_the_end:
                break
        so_far = course(t, read_results(league))
    except (Refused, GameError, ValueError) as e:
        print(e, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Stopped.", file=sys.stderr)  # run_game has said which tables it left open, if any
        return 130
    print(show(t, so_far))
    if args.reports or (args.play and so_far.winner is not None):
        try:
            folder = save_reports(t, so_far, league)
            print(f"\nAfter-action reports: {folder}")
        except (OSError, ValueError) as e:
            print(f"After-action reports not generated: {e}", file=sys.stderr)
            return 1
    if not saved:
        print("\nNot every game has a result. Run this again to play those.", file=sys.stderr)
    return 0 if saved else 1


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")  # Windows consoles cannot show every character
    sys.exit(main())
