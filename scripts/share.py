#!/usr/bin/env python3
"""share.py [--league DIR] [--dry-run] : shares the finished games of a league in the public repository gamelogs.

DIR is the folder of the league, league/ if you give none. The logs are shortened in a temporary clone of gamelogs, and
a pull request that merges by itself brings them to GitHub. Games that are already there are left as they are. If a run
stops halfway, run it again. --dry-run uploads nothing, and keeps the clone so that you can look at the files.

Runs on your machine, not in the container, and needs git and gh."""

import argparse
import csv
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ID = r"[0-9]{8}-[0-9]{4}-[0-9a-f]{4}"  # draw.py makes it
NOTEBOOKS = ("notebooks/pilots/pilot-*/*.md", "notebooks/by-pilot/*/pilot-*/*.md")
PLAYED = ("seat", "id", "deck", "pilot_label", "kind", "model", "duration_s")
TOKENS = ("input_tokens", "cached_tokens", "output_tokens")
LOGS = {  # of each game, with their names on the league's page
    "transcript.log": "transcript",
    "talk.log": "talk",
    "game.log": "game log",
    "result.txt": "result",
    "transcript-full.log.xz": "full transcript",
    "pilots.json": "time and tokens",
}


def run(*command, cwd):
    program = shutil.which(command[0]) or sys.exit(f"This needs {command[0]}, which is not here.")
    done = subprocess.run(
        [program, *command[1:]], cwd=cwd, stdout=subprocess.PIPE, encoding="utf-8", check=False
    )
    if done.returncode:
        sys.exit(f"This failed: {' '.join(command)}")
    return done.stdout


def clone(folder, *options):
    """Clones gamelogs without the games. Git downloads those that a command needs."""
    url = run("git", "config", "--file", ".gitmodules", "submodule.gamelogs.url", cwd=ROOT).strip()
    partial = ["--quiet", "--filter=blob:none", "--sparse", *options]
    run("git", "clone", *partial, url, str(folder), cwd=ROOT)


def models(pilots):
    """The model of each pilot in the text of a pilots.txt."""
    lines = [line.split() for line in pilots.lstrip("\ufeff").splitlines()]
    return {line[0]: " ".join(line[1:]) for line in lines if line and not line[0].startswith("#")}


def number(game):
    """Sorts the folders game-0 to game-10."""
    return len(game.name), game.name


def refuse_another_game(folder, branch, ident, games):
    """Stops if GitHub has another game with this number, in main or in a pull request that has not merged."""
    for game in games:
        path = f"leagues/{ident}/{game.name}/result.txt"
        for ref in ("origin/main", f"origin/{branch}"):
            blob = ["git", "cat-file", "blob", f"{ref}:{path}"]
            theirs = subprocess.run(blob, cwd=folder, capture_output=True, check=False)
            if theirs.returncode == 0 and theirs.stdout != (game / "result.txt").read_bytes():
                sys.exit(
                    f"gamelogs has another {game.name} of the league {ident}. Two copies of a league cannot both be "
                    f"shared. If this is the copy, give the folder {game.parent} an ID of its own."
                )


def who_played(pilots):
    """The part of a pilots.json that everybody may see. Errors and replies can name accounts and local paths."""
    seats = []
    for seat in json.loads(pilots).get("seats", []):
        used = seat.get("usage", {})
        seats.append({k: seat.get(k) for k in PLAYED} | {k: used.get(k) for k in TOKENS})
    return json.dumps({"seats": seats}, indent=2, ensure_ascii=False) + "\n"


def copy_game(source, target):
    target.mkdir(parents=True)
    shorten = str(ROOT / "scripts/shorten.py")
    run(sys.executable, shorten, str(source), str(target), cwd=ROOT)
    for name in ("result.txt", "talk.log"):
        if (source / name).exists():  # a game without table talk has no talk.log
            shutil.copyfile(source / name, target / name)
    if (source / "pilots.json").exists():  # play.py makes it
        shared = who_played((source / "pilots.json").read_text(encoding="utf-8"))
        (target / "pilots.json").write_bytes(shared.encode())


def read_rows(file):
    """The rows of a table, by the folder of their game."""
    if not file.exists():
        return {}
    with file.open(encoding="utf-8-sig", newline="") as text:
        return {f"game-{row['game']}": row for row in csv.DictReader(text)}


def page(target, games):
    """The README.md of a league, which GitHub shows."""
    model = models((target / "pilots.txt").read_text(encoding="utf-8"))
    rows, played = read_rows(target / "results.csv"), read_rows(target / "pilot_results.csv")
    own = "The notebooks of single models are in [notebooks/by-pilot](notebooks/by-pilot)."
    lines = [
        f"# League {target.name}",
        "",
        "P0 to P3 are the seats. Below each pilot is its model, and its name leads to its notebook.",
        "The logs show every hand.",
        *([own] if (target / "notebooks/by-pilot").exists() else []),
        "",
        "| Game | P0 | P1 | P2 | P3 | Result | Turn | Logs |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for game in games:
        if game.name not in rows:
            sys.exit(f"results.csv has no row for {game.name}. Run finish.sh for it.")
        row = rows[game.name]
        seats = []
        for i in range(4):
            pilot = row[f"seat{i + 1}"]
            notebook = f"notebooks/pilots/{pilot}.md"
            seat = f"[{pilot}]({notebook})" if (target / notebook).exists() else pilot
            # play.py records who really played. Otherwise pilots.txt says who was meant to.
            who = played.get(game.name, {}).get(f"p{i}_model") or model.get(pilot, "")
            who = who.replace("|", "\\|")
            seats.append(f"{seat}<br>{who}".removesuffix("<br>"))
        result = {"draw": "Draw", "aborted": "Aborted"}.get(row["result"], f"{row['result']} won")
        logs = [
            f"[{text}]({game.name}/{log})" for log, text in LOGS.items() if (game / log).exists()
        ]
        cells = [row["game"], *seats, result, row["turn"], ", ".join(logs)]
        lines.append(f"| {' | '.join(cells)} |")
    return "\n".join(lines) + "\n"


def copy_tables(league, target):
    """Writes everything of the league but the logs. A game that is not finished stays out."""
    for notebook in (path for kind in NOTEBOOKS for path in league.glob(kind)):
        copy = target / notebook.relative_to(league)
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(notebook, copy)
    for file in ("pilots.txt", "results.csv", "pilot_results.csv"):
        if file != "pilot_results.csv" or (league / file).exists():  # play.py makes it
            shutil.copyfile(league / file, target / file)
    header, *rows = (league / "seating.csv").read_text(encoding="utf-8-sig").splitlines()
    rows = [row for row in rows if (target / f"game-{row.split(',')[0]}").exists()]
    (target / "seating.csv").write_bytes("\n".join([header, *rows, ""]).encode())
    games = sorted(target.glob("game-*"), key=number)
    (target / "README.md").write_bytes(page(target, games).encode())


def share(league, folder, dry_run):
    found = [path for path in league.iterdir() if re.fullmatch(ID, path.name)]
    if len(found) != 1:
        sys.exit(
            f"{league} must have one folder with the logs of the league, such as 20261225-2238-3f9a. It has {len(found)}."
        )
    ident = found[0].name
    finished = [game for game in found[0].glob("game-*") if (game / "result.txt").exists()]
    if not finished:
        sys.exit(f"{found[0]} has no finished game.")
    if not dry_run and not shutil.which("gh"):
        sys.exit("share.py needs gh, the GitHub CLI: https://cli.github.com")

    here, branch, target = f"leagues/{ident}", f"share-{ident}", folder / "leagues" / ident
    # Windows cannot delete the clone while git still tidies it up in the background.
    clone(folder, "--config", "maintenance.auto=false")
    run("git", "sparse-checkout", "add", here, cwd=folder)
    refuse_another_game(folder, branch, ident, finished)
    run("git", "switch", "--quiet", "-c", branch, cwd=folder)
    new = [game for game in finished if not (target / game.name).exists()]
    for game in new:
        copy_game(game, target / game.name)
    copy_tables(league, target)
    run("git", "add", "--force", "--all", "--", here, cwd=folder)
    if not run("git", "diff", "--cached", "--no-renames", "--name-only", cwd=folder):
        print("There is nothing new to share.")
        return

    # gamelogs is public, so this has to pass before anything leaves the machine.
    check = [sys.executable, "check.py", here]
    if subprocess.run(check, cwd=folder, check=False).returncode:
        sys.exit(f"Nothing was shared. Correct this in {league}, then run share.py again.")
    if dry_run:
        print(f"Nothing was uploaded. The files are in {target}")
        return

    count = f"{len(new)} game{'s' * (len(new) != 1)}"
    title = f"Add {count} of league {ident}" if new else f"Update league {ident}"
    run("git", "commit", "--quiet", "-m", title, cwd=folder)
    # The branch is there already if an earlier run stopped, or if its pull request has not merged yet.
    run("git", "push", "--quiet", "--force", "origin", branch, cwd=folder)
    ours = ["--head", branch, "--state", "open", "--json", "url"]
    if opened := json.loads(run("gh", "pr", "list", *ours, cwd=folder)):
        url = opened[0]["url"]
    else:
        about = ["--title", title, "--body", "Made by scripts/share.py of cedh-agents."]
        about += ["--base", "main", "--head", branch]
        url = run("gh", "pr", "create", *about, cwd=folder).split()[-1]
    run("gh", "pr", "merge", url, "--auto", "--squash", cwd=folder)
    print(f"{url}\nIt merges by itself when its check passes.")


def main():
    args = argparse.ArgumentParser(usage="share.py [--league DIR] [--dry-run]")
    args.add_argument("--league", type=Path, default=ROOT / "league")
    args.add_argument("--dry-run", action="store_true")
    args = args.parse_args()
    league = args.league.resolve()
    if args.dry_run:
        share(league, Path(tempfile.mkdtemp(prefix="gamelogs-")), dry_run=True)
    else:
        with tempfile.TemporaryDirectory(prefix="gamelogs-") as folder:
            share(league, Path(folder), dry_run=False)


if __name__ == "__main__":  # get_games.py uses parts of it
    main()
