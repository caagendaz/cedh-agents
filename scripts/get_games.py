#!/usr/bin/env python3
"""get_games.py [ID | ID/GAME]... : downloads leagues or single games that people have shared, to the folder gamelogs/.

get_games.py              lists the leagues, the newest first
get_games.py ID           gets a whole league
get_games.py ID/3 ID/4    gets games 3 and 4 of a league, with its tables
get_games.py --all        gets everything

The start or the end of an ID is enough if it fits only one league, such as 3f9a or 3f9a/3. Each run also brings what is
in gamelogs/ up to date. Runs on your machine, not in the container, and needs git 2.37 or later."""

import argparse
import csv
import sys

import seat_numbers
from share import ROOT, clone, models, run

GAMELOGS = ROOT / "gamelogs"


def git(*args):
    return run("git", *args, cwd=GAMELOGS)


def update():
    """Brings gamelogs/ to the newest state of main. The first time, that downloads no games."""
    run("git", "submodule", "--quiet", "init", "gamelogs", cwd=ROOT)
    if not (GAMELOGS / ".git").exists():
        clone(GAMELOGS)
    run("git", "submodule", "--quiet", "absorbgitdirs", "gamelogs", cwd=ROOT)
    git("fetch", "--quiet", "origin")
    run("git", "submodule", "--quiet", "update", "--remote", "--no-fetch", "gamelogs", cwd=ROOT)


def read_leagues():
    """The numbers of the games of each league, the newest league first."""
    leagues = {}
    for path in git("ls-tree", "-r", "-d", "--name-only", "HEAD", "leagues/").splitlines():
        _, *parts = path.split("/")
        if len(parts) == 1:
            leagues[parts[0]] = []
        elif len(parts) == 2 and parts[1].startswith("game-"):
            leagues[parts[0]].append(int(parts[1][5:]))
    return {ident: sorted(leagues[ident]) for ident in sorted(leagues, reverse=True)}


def describe(ident, games):
    model = models(git("show", f"HEAD:leagues/{ident}/pilots.txt"))
    decks = ", ".join(sorted({pilot.split("/")[1] for pilot in model}))
    played, table = set(model.values()), f"leagues/{ident}/pilot_results.csv"
    if git("ls-tree", "HEAD", table):  # a league with games that play.py played
        rows = csv.DictReader(git("show", f"HEAD:{table}").splitlines())
        played |= {model for row in rows for model in seat_numbers.models(row)}
    played = ", ".join(sorted(played - {""})) or "no models given"
    began = f"{ident[:4]}-{ident[4:6]}-{ident[6:8]}"
    return f"{ident}  {began}  {len(games)} game{'s' * (len(games) != 1)}  {decks} ({played})"


def folder_of(wanted, leagues):
    """The folder of a league, or of a game such as 3f9a/3."""
    part, _, game = wanted.partition("/")
    fits = [ident for ident in leagues if ident.startswith(part) or ident.endswith(part)]
    if not fits:
        sys.exit(f"There is no league {part}. Without an ID, get_games.py lists them.")
    if len(fits) > 1:
        sys.exit(f"{part!r} fits more than one league: {', '.join(fits)}")
    if not game:
        return f"leagues/{fits[0]}"
    games = [str(n) for n in leagues[fits[0]]]
    if game not in games:
        sys.exit(f"The league {fits[0]} has no game {game}. It has {', '.join(games)}.")
    return f"leagues/{fits[0]}/game-{game}"


def main():
    args = argparse.ArgumentParser(usage="get_games.py [--all | ID | ID/GAME ...]")
    args.add_argument("--all", action="store_true")
    args.add_argument("wanted", nargs="*")
    args = args.parse_args()
    if args.all and args.wanted:
        sys.exit("give --all or the leagues you want, not both")
    update()
    leagues = read_leagues()
    if not args.all and not args.wanted:
        print(
            "\n".join(describe(*league) for league in leagues.items()) or "No league is shared yet."
        )
        return
    folders = ["leagues"] if args.all else [folder_of(wanted, leagues) for wanted in args.wanted]
    # A plain `git submodule update --init` has got everything, and `sparse-checkout add` would fail there.
    if git("config", "--default", "false", "--get", "core.sparseCheckout").strip() == "true":
        git("sparse-checkout", *(["disable"] if args.all else ["add", *folders]))
    print("\n".join(str(GAMELOGS / folder) for folder in folders))


main()
