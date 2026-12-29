#!/usr/bin/env python3
"""share.py [--league DIR] [--unfinished] [--public NAME]... [--dry-run] : shares a league that has ended in the public repository gamelogs.

DIR is the folder of the league, league/ if you give none. The logs are shortened in a temporary clone of gamelogs, and
a pull request that merges by itself brings them to GitHub. Games that are already there are left as they are. If a run
stops halfway, run it again. gamelogs is public, so nothing is uploaded if a file has a personal detail, such as the
name of your login, of this machine, or the name or address that git has for you.

--unfinished   shares the finished games of a league that was given up, although others are drawn and not finished
--public NAME  allows one of these names, for example if your login is also a word that players use
--dry-run      uploads nothing, and keeps the clone so that you can look at the files

Runs on your machine, not in the container, and needs git and gh."""

import argparse
import csv
import getpass
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import seat_numbers
from shorten import shorten
from tournament_reports import public_reports

ROOT = Path(__file__).resolve().parent.parent
PILOT = r"pilot-[0-9]+/[a-z-]+"
NOTEBOOKS = ("notebooks/pilots/pilot-*/*.md", "notebooks/by-pilot/*/pilot-*/*.md")
PLAYED = ("seat", "id", "deck", "pilot_label", "kind", "model", "duration_s")
TOKENS = ("input_tokens", "cached_tokens", "output_tokens")
# Logins and machines with these names say nothing about a person, and honest games can have these words.
GENERIC = {"admin", "administrator", "guest", "localhost", "root", "runner", "ubuntu", "user"}
LOGS = {  # of each game, with their names on the league's page
    "transcript.log": "transcript",
    "talk.log": "talk",
    "game.log": "game log",
    "result.txt": "result",
    "transcript-full.log.xz": "full transcript",
    "pilots.json": "time and tokens",
}


def run(*command, cwd, **variables):
    program = shutil.which(command[0]) or sys.exit(f"This needs {command[0]}, which is not here.")
    done = subprocess.run(
        [program, *command[1:]],
        cwd=cwd,
        env=os.environ | variables,
        stdout=subprocess.PIPE,
        encoding="utf-8",
        check=False,
    )
    if done.returncode:
        sys.exit(f"This failed: {' '.join(command)}")
    return done.stdout


def address():
    """The URL of gamelogs."""
    return run("git", "config", "--file", ".gitmodules", "submodule.gamelogs.url", cwd=ROOT).strip()


def clone(folder, *options):
    """Clones gamelogs without the games. Git downloads those that a command needs."""
    partial = ["--quiet", "--filter=blob:none", "--sparse", *options]
    run("git", "clone", *partial, address(), str(folder), cwd=ROOT)


def models(pilots):
    """The model of each pilot in the text of a pilots.txt. Skips a line that does not begin with ID/DECK."""
    lines = [line.split() for line in pilots.lstrip("\ufeff").splitlines()]
    return {line[0]: " ".join(line[1:]) for line in lines if line and re.fullmatch(PILOT, line[0])}


def number(name):
    """Sorts the names game-0 to game-10."""
    return len(name), name


def blob(file):
    """The name that git gives to the content of a file."""
    data = file.read_bytes()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def compare_with_github(folder, here, branch, games):
    """Stops if main or a pull request that has not merged has another game, or one that is not here.

    Compares the names that git gives to the results, so that git does not have to download a file for each game."""
    refs = ["--format=%(refname)", "refs/remotes/origin/main", f"refs/remotes/origin/{branch}"]
    theirs = {}
    for ref in run("git", "for-each-ref", *refs, cwd=folder).split():
        for line in run("git", "ls-tree", "-r", ref, f"{here}/", cwd=folder).splitlines():
            details, path = line.split("\t")
            if path.endswith("/result.txt"):
                theirs.setdefault(path.split("/")[2], set()).add(details.split()[2])
    ours = {game.name: blob(game / "result.txt") for game in games}
    league = games[0].parent
    if other := [name for name in ours if theirs.get(name, {ours[name]}) != {ours[name]}]:
        sys.exit(
            f"gamelogs has another {', '.join(other)} of the league {league.name}. Two copies of a league cannot both "
            f"be shared. If this is the copy, give the folder {league} an ID of its own."
        )
    if missing := sorted(theirs.keys() - ours.keys(), key=number):
        sys.exit(
            f"GitHub has games of the league {league.name} that are not here: {', '.join(missing)}. Share it from the "
            f"machine that has all of them, or copy them to {league}, with their rows in the tables."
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
    try:
        shorten(source, target)
    except (SystemExit, UnicodeError) as problem:
        sys.exit(f"{source}: {problem}")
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
    # check.py names the file if it is not in UTF-8.
    model = models((target / "pilots.txt").read_text(encoding="utf-8", errors="replace"))
    rows, played = read_rows(target / "results.csv"), read_rows(target / "pilot_results.csv")
    from_zero = [
        rows[game.name]["game"]
        for game in games
        if "OUTCOME P0 " in (game / "result.txt").read_text(encoding="utf-8", errors="replace")
    ]
    older = f"In the logs of these games, the seats are P0 to P3 instead: {', '.join(from_zero)}."
    own = "The notebooks of single models are in [notebooks/by-pilot](notebooks/by-pilot)."
    lines = [
        f"# League {target.name}",
        "",
        "P1 to P4 are the seats. Below each pilot is its model, and its name leads to its notebook.",
        "The logs show every hand.",
        *([older] if from_zero else []),
        *([own] if (target / "notebooks/by-pilot").exists() else []),
        "",
        "| Game | P1 | P2 | P3 | P4 | Result | Turn | Logs |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for game in games:
        row = rows[game.name]
        seats = []
        real = seat_numbers.models(played.get(game.name, {}))
        for i in range(4):
            pilot = row[f"seat{i + 1}"]
            notebook = f"notebooks/pilots/{pilot}.md"
            seat = f"[{pilot}]({notebook})" if (target / notebook).exists() else pilot
            # play.py records who really played. Otherwise pilots.txt says who was meant to.
            who = real[i] or model.get(pilot, "")
            who = who.replace("|", "\\|")
            seats.append(f"{seat}<br>{who}".removesuffix("<br>"))
        result = {"draw": "Draw", "aborted": "Aborted"}.get(row["result"], f"{row['result']} won")
        if won := seat_numbers.winner(row["result"]):
            result = f"P{won[0]} {won[1]} won"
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
    games = sorted(target.glob("game-*"), key=lambda game: number(game.name))
    text = page(target, games)

    # Keep reports in the existing allowed public README path. The gamelogs checker rejects new file types/paths.
    def nested(markdown):
        return re.sub(r"(?m)^#", "###", markdown)

    for name, reports, aggregate in public_reports(league):
        text += f"\n## Tournament {name}: after-action reviews\n\n"
        text += nested(aggregate)
        for report in reports.values():
            text += "\n" + nested(report)
    (target / "README.md").write_bytes(text.encode())


def read_league(league, unfinished):
    """The folders of the finished games. Stops if the league has not ended, or if something is missing."""
    found = [path for path in league.glob("[0-9]*") if path.is_dir()]
    if len(found) != 1:
        sys.exit(
            f"{league} must have one folder with the logs of the league, such as 20261225-2238-3f9a. It has {len(found)}."
        )
    games = [game for game in found[0].glob("game-*") if (game / "result.txt").exists()]
    games.sort(key=lambda game: number(game.name))
    if not games:
        sys.exit(f"{found[0]} has no finished game.")
    needed = [league / table for table in ("pilots.txt", "seating.csv", "results.csv")]
    needed += [game / log for game in games for log in ("transcript.log", "game.log")]
    if missing := [str(file) for file in needed if not file.exists()]:
        sys.exit(
            "\n".join(["The league cannot be shared, because these files are missing:", *missing])
        )
    names = [game.name for game in games]
    rows = read_rows(league / "results.csv")
    if missing := [name for name in names if name not in rows]:
        sys.exit(f"results.csv has no row for {', '.join(missing)}. Run finish.sh for each.")
    playing = [name for name in read_rows(league / "seating.csv") if name not in names]
    if playing and not unfinished:
        sys.exit(
            f"Drawn, but not finished: {', '.join(playing)}. gamelogs is public, so share a league when it has ended. "
            "If this one was given up, add --unfinished."
        )
    return games


def private_names(public):
    """The names of this machine and of its user that no shared file may have, and those in gamelogs.private of git."""
    host = socket.gethostname()
    names = {getpass.getuser(), host, host.split(".")[0]}
    for line in run("git", "config", "--list", cwd=ROOT).splitlines():
        key, _, value = line.partition("=")
        if key in ("user.name", "user.email", "gamelogs.private"):
            names.add(value)
        if key == "user.name":  # an agent may know only the first name
            names.update(value.split())
        if key == "user.email":
            names.add(value.split("@")[0])
    names = {name.strip().lower() for name in names}
    allowed = GENERIC | {name.lower() for name in public}
    # Shorter ones, such as al or pi, are also parts of a game.
    return sorted(name for name in names - allowed if len(name) >= 4)


def build(league, games, folder, public):
    """Puts the league in a clone of gamelogs in this folder, and checks it. Gives the title for the change, if there is one."""
    ident = games[0].parent.name
    here = f"leagues/{ident}"
    target = folder / here
    # Windows cannot delete the clone while git still tidies it up in the background.
    clone(folder, "--config", "maintenance.auto=false")
    compare_with_github(folder, here, f"share-{ident}", games)
    run("git", "sparse-checkout", "add", here, cwd=folder)
    new = [game for game in games if not (target / game.name).exists()]
    for game in new:
        copy_game(game, target / game.name)
    copy_tables(league, target)
    run("git", "add", "--force", "--all", "--", here, cwd=folder)
    if not run("git", "diff", "--cached", "--no-renames", "--name-only", cwd=folder):
        return None

    # gamelogs is public, so this has to pass before anything leaves the machine.
    names = [word for name in private_names(public) for word in ("--private", name)]
    check = [sys.executable, "check.py", *names, here]
    if subprocess.run(check, cwd=folder, check=False).returncode:
        sys.exit(
            f"Nothing was shared. Correct the lines above in {league}, then run share.py again.\n"
            f"The files of a game are in {games[0].parent}. For transcript-full.log.xz, look at the same line of "
            "transcript.log there.\n"
            "A private name is your login, the name of this machine, a part of the name or address that git has "
            "for you, or a name in gamelogs.private of git. If it is only a word of the game, allow it with --public NAME. For any other false alarm, change check.py "
            "in gamelogs."
        )
    count = f"{len(new)} game{'s' * (len(new) != 1)}"
    return f"Add {count} of league {ident}" if new else f"Update league {ident}"


def require_check(repository, folder):
    """Stops unless GitHub lets nothing into main before check.py has passed there."""
    rules = json.loads(run("gh", "api", f"repos/{repository}/rules/branches/main", cwd=folder))
    required = [
        check["context"]
        for rule in rules
        if rule["type"] == "required_status_checks"
        for check in rule["parameters"]["required_status_checks"]
    ]
    if "check" not in required:
        sys.exit(
            f"Nothing was shared. main of {repository} does not require the status check named check, so a pull request "
            "would merge at once, without it. Somebody has to add that rule on GitHub."
        )


def commit(folder, title):
    """Makes a commit that has only the GitHub account in it, no name, address or time zone from this machine."""
    user = json.loads(run("gh", "api", "user", cwd=folder))
    email = f"{user['id']}+{user['login']}@users.noreply.github.com"
    who = {"NAME": user["login"], "EMAIL": email, "DATE": f"{int(time.time())} +0000"}
    who = {f"GIT_{role}_{k}": v for role in ("AUTHOR", "COMMITTER") for k, v in who.items()}
    tree = run("git", "write-tree", cwd=folder).strip()
    # Unlike git commit, this runs no hooks and adds no signature, which could name somebody.
    made = run("git", "commit-tree", tree, "-p", "HEAD", "-m", title, cwd=folder, **who)
    return made.strip()


def open_pull_request(repository, branch, head, folder):
    """The URL of our pull request, or None. After a push, GitHub needs a moment until it has the new head."""
    ours = ["--repo", repository, "--base", "main", "--head", branch, "--state", "open"]
    ours += ["--json", "url,isCrossRepository,headRefOid"]
    for pause in (0, 1, 2, 4, 8):
        time.sleep(pause)
        opened = json.loads(run("gh", "pr", "list", *ours, cwd=folder))
        opened = [each for each in opened if not each["isCrossRepository"]]  # not from a fork
        if not opened:
            return None
        if opened[0]["headRefOid"] == head:
            return opened[0]["url"]
    sys.exit(f"{opened[0]['url']} does not have the new commit yet. Run share.py again later.")


def upload(folder, branch, title):
    """Opens a pull request that merges by itself, or changes the one that is open."""
    repository = "/".join(re.split("[/:]", address().removesuffix(".git"))[-2:])
    require_check(repository, folder)
    head = commit(folder, title)
    # The branch is there already if an earlier run stopped, or if its pull request has not merged yet.
    push = ["push", "--quiet", "--force", "origin", f"{head}:refs/heads/{branch}"]
    run("git", *push, cwd=folder)
    url = open_pull_request(repository, branch, head, folder)
    if not url:
        about = ["--title", title, "--body", "Made by scripts/share.py of cedh-agents."]
        about += ["--repo", repository, "--base", "main", "--head", branch]
        url = run("gh", "pr", "create", *about, cwd=folder).split()[-1]
    # GitHub makes the commit in main itself, with the address that the settings of the account say. It refuses a
    # no-reply address from here, so the README asks for the setting that makes GitHub use it.
    merge = ["--auto", "--squash", "--match-head-commit", head]
    run("gh", "pr", "merge", url, *merge, cwd=folder)
    print(f"{url}\nIt merges by itself when its check passes.")


def share(league, games, folder, public, dry_run):
    ident = games[0].parent.name
    title = build(league, games, folder, public)
    if not title:
        print("There is nothing new to share.")
    elif dry_run:
        print(f"Nothing was uploaded. The files are in {folder / 'leagues' / ident}")
    else:
        upload(folder, f"share-{ident}", title)


def main():
    usage = "share.py [--league DIR] [--unfinished] [--public NAME]... [--dry-run]"
    args = argparse.ArgumentParser(usage=usage)
    args.add_argument("--league", type=Path, default=ROOT / "league")
    args.add_argument("--unfinished", action="store_true")
    args.add_argument("--public", action="append", default=[])
    args.add_argument("--dry-run", action="store_true")
    args = args.parse_args()
    league = args.league.resolve()
    games = read_league(league, args.unfinished)
    if args.dry_run:
        folder = Path(tempfile.mkdtemp(prefix="gamelogs-"))
        share(league, games, folder, args.public, dry_run=True)
        return
    if not shutil.which("gh"):
        sys.exit("share.py needs gh, the GitHub CLI: https://cli.github.com")
    with tempfile.TemporaryDirectory(prefix="gamelogs-") as folder:
        share(league, games, Path(folder), args.public, dry_run=False)


if __name__ == "__main__":  # get_games.py uses parts of it
    main()
