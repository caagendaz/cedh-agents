#!/usr/bin/env python3
"""run.py [--tables N] [--first-table T] [GAME...] : plays the games of the guide study that have no result yet.

Do pilots play differently when they get the guides as well as the primer of their deck? Games 1 to 6 are one setup and
7 to 12 another: in each, the decks, the seats and the seed stay the same, and only the two seats with guides change.
Game 0 is for practice and does not count. All pilots are Haiku at medium effort, and new in each game.

It needs the primers in league/primers/DECK/, and a league that has no other games. Nobody tells the pilots the seed."""

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from league import read_results, seat_games
from pilots.runner import run_game
from pilots.types import PilotSpec

SETUPS = {  # the first game of each: its seed, and its decks from P0 to P3
    1: (21, ("blue-farm", "kinnan", "rog-si", "yuriko")),
    7: (22, ("rog-thras", "yuriko", "blue-farm", "kinnan")),
}
PRACTICE = (5, ("kinnan", "rog-thras", "yuriko", "rog-si"))
SPLITS = ((0, 1), (2, 3), (0, 2), (1, 3), (0, 3), (1, 2))  # the seats with guides


def game_of(number: int) -> tuple[int, tuple[str, ...], tuple[int, int]]:
    if number == 0:
        return *PRACTICE, SPLITS[0]
    first = 1 if number < 7 else 7
    return *SETUPS[first], SPLITS[number - first]


async def main() -> int:
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("games", nargs="*", type=int, choices=range(13), metavar="GAME")
    args.add_argument("--tables", type=int, choices=range(1, 11), default=6)
    args.add_argument(
        "--first-table",
        type=int,
        choices=range(1, 11),
        default=1,
        help="table T uses port 8098 + T, so this skips ports that another container has",
    )
    args.add_argument("--mcp-mode", choices=("docker", "local"), default="docker")
    asked = args.parse_args()
    tables = range(asked.first_table, asked.first_table + asked.tables)
    if tables[-1] > 10:
        args.error("the container has tables 1 to 10")
    league = ROOT / "league"
    games = [x for x in asked.games or range(1, 13) if str(x) not in read_results(league)]
    seated = []
    for x in games:
        decks = game_of(x)[1]
        seated.append((str(x), [f"pilot-{4 * x + i + 1:02}/{d}" for i, d in enumerate(decks)], ""))
    seat_games(league, seated)
    free = asyncio.Queue()
    for table in tables:
        free.put_nowait(table)

    async def play(number: int) -> bool:
        seed, _, guides = game_of(number)
        table = await free.get()
        try:
            done = await run_game(
                str(number),
                table=table,
                seed=seed,
                all_spec=PilotSpec(
                    kind="claude", model="haiku", name="Haiku medium", effort="medium"
                ),
                reads={f"p{i}": "both" if i in guides else "primer" for i in range(4)},
                mcp_mode=asked.mcp_mode,
                league_dir=league,
            )
        except Exception as e:  # noqa: BLE001 the other games go on
            print(f"Game {number} was not played: {e}", file=sys.stderr, flush=True)
            return False
        free.put_nowait(table)  # not after a failure, which may have left the table open
        print(f"Game {number}: saved {done.saved}, all pilots ended well {done.ok}", flush=True)
        return done.saved

    return 0 if all(await asyncio.gather(*map(play, games))) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
