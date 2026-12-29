"""share.py [CHECK] : checks what scripts/share.py uploads and scripts/get_games.py downloads, with local copies of the repositories and a stand-in for gh. Needs no container and no network.

gamelogs has its own check.py. This uses a small one in its place, or the file CHECK, such as gamelogs/check.py."""

import json
import lzma
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from schedule import Entrant, Tournament, schedule

PR = "https://github.com/someone/gamelogs/pull/7"
ID, NEWER = "20261225-2238-3f9a", "20270102-0915-a07c"
ok = []

CHECK = """\
import argparse, lzma, pathlib, re, sys
args = argparse.ArgumentParser()
args.add_argument("--private", action="append", default=[])
args.add_argument("folders", nargs="*")
args = args.parse_args()
private = [re.compile(rf"(?<!\\w){re.escape(word)}(?!\\w)", re.I) for word in args.private]
found = False
for folder in args.folders:
    for path in sorted(pathlib.Path(folder).rglob("*.*")):
        data = path.read_bytes()
        text = (lzma.decompress(data) if path.suffix == ".xz" else data).decode("utf-8")
        for number, line in enumerate(text.split("\\n"), 1):
            where = f"{path.as_posix()}:{number}: has"
            if "/home/" in line:
                found = print(f"{where} a home folder") or True
            if any(word.search(line) for word in private):
                found = print(f"{where} a private name") or True
sys.exit(found)
"""

RULES = "api repos/github/gamelogs/rules/branches/main"
REQUIRED = {"required_status_checks": [{"context": "check", "integration_id": 15368}]}
FORK = {"url": f"{PR}7", "isCrossRepository": True, "headRefOid": "0" * 40}
GITHUB = {
    RULES: [{"type": "deletion"}, {"type": "required_status_checks", "parameters": REQUIRED}],
    "api user": {"login": "some-login", "id": 1234567, "name": "Some Body"},
    "pr create": PR,
    "forks": [FORK],
    "open": False,  # whether our own pull request is
    "late": 0,  # how often GitHub still gives its old head
    "fails": None,  # the call that does not work
    "calls": [],
}
NOREPLY = "1234567+some-login@users.noreply.github.com"

GH = f"""\
import json, pathlib, subprocess, sys
file = pathlib.Path(__file__).with_name("gh.json")
state = json.loads(file.read_text())
call = " ".join(sys.argv[1:3])
if call == state["fails"]:
    sys.exit("no network")
if call == "pr list":
    branch = sys.argv[sys.argv.index("--head") + 1]
    git = ["git", "rev-parse", branch]
    head = subprocess.check_output(git, cwd=file.parent.parent / "github/gamelogs.git", text=True)
    ours = {{"url": "{PR}", "isCrossRepository": False, "headRefOid": head.strip()}}
    if state["late"]:
        state["late"] -= 1
        ours["headRefOid"] = "1" * 40
    print(json.dumps(state["forks"] + [ours] * state["open"]))
elif call.startswith("api "):
    print(json.dumps(state[call]))
else:
    state["calls"].append(sys.argv[1:])
if call == "pr create":
    state["open"] = True
    print(state[call])
file.write_text(json.dumps(state))
"""

# Python runs this first in every script, so that no check has to wait, and every machine has the same name.
CUSTOMIZE = """\
import socket, time
time.sleep = lambda seconds: None
socket.gethostname = lambda: "Cellar-17.example"
"""

LOGIN = ("LOGNAME", "USER", "LNAME", "USERNAME")  # Python looks here for the name of the login

NAMES = """\
# pilot-01/kinnan notebook
Ask somelogin.
It ran on CELLAR-17,
or on cellar-17.example.
Some body wrote this.
Write to some.body@example.org
The attic-pc has a copy.
Body set this up.
The somelogic of cellar-17x is anybody's.
"""

GIT = """\
[user]
	name = Some Body
	email = some.body@example.org
[gamelogs]
	private = attic-pc
[protocol "file"]
	allow = always
[uploadpack]
	allowFilter = true
[maintenance]
	auto = false
[core]
	autocrlf = true
	excludesFile = {ignored}
"""

TRANSCRIPT = """\
[   2.4] P1 ASKED (Kinnan)
    --- TABLE ---
    YOUR HAND: Sol Ring#1, Lim-Dûl's Vault#2
    --- DECISION 1 ---
    Keep your hand?
      ok = Keep

[   3.0] P1 REASON: A fine hand.
[   3.1] P1 ANSWERED ok
[   9.0] GAME OVER Winner: Kinnan Turn 5.
"""

SHORT = """\
[   2.4] P1 HAND: Sol Ring; Lim-Dûl's Vault
[   3.0] P1 REASON: A fine hand.
[   3.1] P1: Keep your hand? -> ok [Keep]
[   9.0] GAME OVER Winner: Kinnan Turn 5.
"""

PILOTS = """\
# The pilots of this league
an odd line
pilot-06
pilot-01/kinnan claude:opus
pilot-02/sisay claude:haiku
pilot-03/rog-si
pilot-04/yuriko claude:haiku
pilot-05/winota claude:haiku
"""

SEATING = """\
game,seat1,seat2,seat3,seat4,sits_out
0,pilot-01/kinnan,pilot-02/sisay,pilot-03/rog-si,pilot-04/yuriko,pilot-05/winota
1,pilot-05/winota,pilot-04/yuriko,pilot-01/kinnan,pilot-02/sisay,pilot-03/rog-si
2,pilot-03/rog-si,pilot-01/kinnan,pilot-04/yuriko,pilot-05/winota,pilot-02/sisay
"""

RESULTS = """\
game,seat1,seat2,seat3,seat4,sits_out,result,turn,seed
1,pilot-05/winota,pilot-04/yuriko,pilot-01/kinnan,pilot-02/sisay,pilot-03/rog-si,draw,9,22
0,pilot-01/kinnan,pilot-02/sisay,pilot-03/rog-si,pilot-04/yuriko,pilot-05/winota,seat 1 Kinnan,5,11
"""

GAME_2 = "2,pilot-03/rog-si,pilot-01/kinnan,pilot-04/yuriko,pilot-05/winota,pilot-02/sisay,aborted,3,33\n"

# Game 1 was played with play.py, by other models than pilots.txt has.
PILOT_RESULTS = """\
game,p1_pilot,p1_model,p2_pilot,p2_model,p3_pilot,p3_model,p4_pilot,p4_model,result,turn,seed
1,pilot-05/winota,codex,pilot-04/yuriko,Opus | high,pilot-01/kinnan,ollama:qwen3,pilot-02/sisay,claude:haiku,draw,9,22
"""

PLAYED = {
    "game": "1",
    "table": 1,
    "started": "2026-12-25T23:38:00+0100",
    "mcp_mode": "docker",
    "notebooks": "by-pilot",
    "seats": [
        {
            "seat": "P1",
            "deck": "winota",
            "pilot_label": "codex",
            "kind": "codex",
            "model": None,
            "status": "error",
            "exit_code": 1,
            "duration_s": 61.5,
            "final_reply": "I read /home/someone/notes.txt",
            "error": "someone@example.org is not signed in",
            "usage": {
                "input_tokens": 900,
                "output_tokens": 30,
                "cached_tokens": 700,
                "cost_usd": 2,
            },
            "log": "P1-winota.jsonl",
            "id": "pilot-05",
            "settings": {"timeout_s": 7200},
            "notebook": "notebooks/by-pilot/codex/pilot-05/winota.md",
        }
    ],
}

SHARED = {
    "seats": [
        {
            "seat": "P1",
            "id": "pilot-05",
            "deck": "winota",
            "pilot_label": "codex",
            "kind": "codex",
            "model": None,
            "duration_s": 61.5,
            "input_tokens": 900,
            "cached_tokens": 700,
            "output_tokens": 30,
        }
    ]
}

PAGE = f"""\
# League {ID}

P1 to P4 are the seats. Below each pilot is its model, and its name leads to its notebook.
The logs show every hand.
The notebooks of single models are in [notebooks/by-pilot](notebooks/by-pilot).

| Game | P1 | P2 | P3 | P4 | Result | Turn | Logs |
|---|---|---|---|---|---|---|---|
| 0 | [pilot-01/kinnan](notebooks/pilots/pilot-01/kinnan.md)<br>claude:opus | pilot-02/sisay<br>claude:haiku | pilot-03/rog-si | pilot-04/yuriko<br>claude:haiku | P1 Kinnan won | 5 | [transcript](game-0/transcript.log), [talk](game-0/talk.log), [game log](game-0/game.log), [result](game-0/result.txt), [full transcript](game-0/transcript-full.log.xz) |
| 1 | pilot-05/winota<br>codex | pilot-04/yuriko<br>Opus \\| high | [pilot-01/kinnan](notebooks/pilots/pilot-01/kinnan.md)<br>ollama:qwen3 | pilot-02/sisay<br>claude:haiku | Draw | 9 | [transcript](game-1/transcript.log), [game log](game-1/game.log), [result](game-1/result.txt), [full transcript](game-1/transcript-full.log.xz), [time and tokens](game-1/pilots.json) |
"""

LISTED = f"{ID}  2026-12-25  3 games  kinnan, rog-si, sisay, winota, yuriko (Opus | high, claude:haiku, claude:opus, codex, ollama:qwen3)\n"

TABLES = {"README.md", "pilots.txt", "seating.csv", "results.csv", "pilot_results.csv"}
LOGS = {"transcript.log", "transcript-full.log.xz", "game.log", "result.txt"}


def check(n, c, x=""):
    ok.append(bool(c))
    if not c:
        print("BAD", n, str(x)[-1500:], flush=True)


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def paths(folder, *files):
    return {f"leagues/{ID}/{folder}{file}" for file in files}


class World:
    """GitHub, and somebody's clone of cedh-agents with a league."""

    def __init__(self, top, check_py):
        self.top, self.github, self.temp = top, top / "github/gamelogs.git", top / "temp"
        self.agents, self.league = top / "cedh-agents", top / "cedh-agents/league"
        self.gamelogs = self.agents / "gamelogs"
        self.temp.mkdir()
        write(top / "ignored", "*.log\n")
        write(top / "gitconfig", GIT.format(ignored=(top / "ignored").as_posix()))
        write(top / "bin/gh.py", GH)
        write(top / "bin/gh", f'#!/bin/sh\nexec "{sys.executable}" "{top / "bin/gh.py"}" "$@"\n')
        write(top / "bin/gh.cmd", f'@"{sys.executable}" "{top / "bin/gh.py"}" %*\r\n')
        (top / "bin/gh").chmod(0o755)
        write(top / "python/sitecustomize.py", CUSTOMIZE)
        self.gh(**GITHUB)
        # pre-commit sets variables such as GIT_INDEX_FILE, which are for the real repository
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env |= {"GIT_CONFIG_GLOBAL": str(top / "gitconfig"), "GIT_CONFIG_NOSYSTEM": "1"}
        self.env |= dict.fromkeys(LOGIN, "SomeLogin")
        self.env["GIT_TRACE"] = str(top / "trace")
        self.env |= {"PYTHONPATH": str(top / "python"), "TZ": "XYZ-9"}
        self.env |= dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(self.temp))
        self.env["PATH"] = str(top / "bin") + os.pathsep + self.env["PATH"]

        first = top / "first"
        write(first / ".gitattributes", "* -text\n")
        write(first / "check.py", check_py)
        self.commit(first)
        self.git("clone", "-q", "--bare", first, self.github, cwd=top)

        source = top / "source"
        for script in (
            "share.py",
            "seat_numbers.py",
            "shorten.py",
            "get_games.py",
            "tournament_reports.py",
            "league.py",
            "standings.py",
            "schedule.py",
        ):
            write(source / "scripts" / script, (ROOT / "scripts" / script).read_text("utf-8"))
        modules = (ROOT / ".gitmodules").read_text("utf-8")
        url = "https://github.com/feimaomiao/gamelogs"
        check("the submodule is gamelogs", url in modules, modules)
        write(source / ".gitmodules", modules.replace(url, self.github.as_uri()))
        self.commit(source, link=self.git("rev-parse", "main", cwd=first).strip())
        self.git("clone", "-q", source, self.agents, cwd=top)
        write(self.agents / ".git/info/exclude", "/league/\n__pycache__/\n")

    def git(self, *args, cwd=None):
        command = ["git", *map(str, args)]
        r = subprocess.run(
            command, cwd=cwd or self.github, env=self.env, capture_output=True, encoding="utf-8"
        )
        if r.returncode:
            sys.exit(f"{' '.join(command)}\n{r.stderr}")
        return r.stdout

    def commit(self, folder, link=None):
        self.git("init", "-q", "-b", "main", cwd=folder)
        self.git("add", "-A", cwd=folder)
        if link:
            entry = f"160000,{link},gamelogs"
            self.git("update-index", "--add", "--cacheinfo", entry, cwd=folder)
        self.git("commit", "-q", "-m", "first", cwd=folder)

    def gh(self, **changed):
        file = self.top / "bin/gh.json"
        state = json.loads(file.read_text()) if file.exists() else {}
        file.write_text(json.dumps(state | changed))
        return state

    def finish(self, game, transcript=TRANSCRIPT, talk=True, ident=ID):
        """Saves a game, as finish.sh does."""
        saved = self.league / ident / f"game-{game}"
        write(saved / "transcript.log", transcript)
        write(saved / "game.log", "TURN: Turn 1 (Kinnan)\nPHASE: a\nPHASE: b\nLAND: c\n")
        write(saved / "result.txt", f"Winner of game {game}\n")
        if talk:
            write(saved / "talk.log", 'P1 Kinnan: "Hello"\n')

    def run(self, script, *args, folder=None):
        command = [sys.executable, f"scripts/{script}", *args]
        cwd = folder or self.agents
        r = subprocess.run(command, cwd=cwd, env=self.env, capture_output=True, encoding="utf-8")
        return r.returncode, r.stdout + r.stderr

    def requests(self):
        """How often git downloaded something from GitHub since the last time."""
        trace = self.top / "trace"
        count = trace.read_text("utf-8").count("built-in: git upload-pack")
        trace.unlink()
        return count

    def share(self, *args):
        """Runs share.py. Gives its exit code, its output, and the calls that changed something on GitHub."""
        self.gh(calls=[])
        code, text = self.run("share.py", *args)
        return code, text, self.gh()["calls"]

    def get_games(self, *args, folder=None):
        """Runs get_games.py. Gives its exit code, its output, and the games that are in gamelogs/ afterwards."""
        code, text = self.run("get_games.py", *args, folder=folder)
        leagues = (folder or self.agents) / "gamelogs/leagues"
        games = [p.parent.relative_to(leagues).as_posix() for p in leagues.glob("*/*/result.txt")]
        return code, text, sorted(games)

    def branches(self):
        return self.git("for-each-ref", "--format=%(refname:short) %(objectname)")

    def head(self):
        return self.git("rev-parse", f"share-{ID}").strip()

    def uploaded(self):
        """The files that the pull request changes."""
        return set(self.git("diff", "--name-only", f"main...share-{ID}").split())

    def read(self, path):
        blob = ["git", "cat-file", "blob", f"share-{ID}:leagues/{ID}/{path}"]
        return subprocess.run(blob, cwd=self.github, env=self.env, capture_output=True).stdout

    def merge(self, ident=ID):
        """Merges the pull request and deletes its branch, as GitHub does when its check passes."""
        tree = f"share-{ident}^{{tree}}"
        merged = self.git("commit-tree", tree, "-p", "main", "-m", "merged").strip()
        self.git("update-ref", "refs/heads/main", merged)
        self.git("update-ref", "-d", f"refs/heads/share-{ident}")
        self.gh(open=False)


def check_share(x):
    write(x.league / "pilots.txt", PILOTS)
    write(x.league / "seating.csv", SEATING)
    write(x.league / "results.csv", RESULTS)
    write(x.league / "notebooks/pilots/pilot-01/kinnan.md", "# pilot-01/kinnan notebook\n")
    write(x.league / "notebooks/by-pilot/codex/pilot-05/winota.md", "# pilot-05/winota notebook\n")
    write(x.league / "notebooks/ephemeral/1-20261225-233800/p1-winota.md", "for one game\n")
    write(x.league / "notebooks/_template.md", "# {PILOT} notebook\n")
    write(x.league / "pilot-logs/1-20261225-233800/P1-winota.jsonl", "{}\n")
    write(x.league / "pilot_results.csv", PILOT_RESULTS)
    x.finish(0)
    x.finish(1, talk=False)
    write(x.league / ID / "game-1/pilots.json", json.dumps(PLAYED))
    write(x.league / ID / "game-2/transcript.log", "[   2.4] P1 HAND: a game without a result")
    before = x.branches()

    code, text, calls = x.share()
    check("a league that is still played is refused", code and "finished: game-2." in text, text)
    lost = (x.league / "pilots.txt", x.league / ID / "game-1/game.log")
    for file in lost:
        file.rename(x.top / file.name)
    code, text, calls = x.share("--unfinished")
    check("missing files are named", code and all(str(file) in text for file in lost), text)
    for file in lost:
        (x.top / file.name).rename(file)
    write(x.league / "results.csv", RESULTS[: RESULTS.index("0,pilot-01")])
    code, text, calls = x.share("--unfinished")
    check("so is a missing result", code and "no row for game-0." in text, text)
    write(x.league / "results.csv", RESULTS)
    check("all before anything is downloaded", not any(x.temp.iterdir()))

    code, text, calls = x.share("--unfinished", "--dry-run")
    (kept,) = x.temp.iterdir()
    shown = (kept / "leagues" / ID / "README.md").read_text("utf-8")
    check("a dry run shows the files", code == 0 and shown == PAGE and kept.name in text, text)
    check("and uploads nothing", x.branches() == before and calls == [], calls)

    x.gh(**{RULES: [{"type": "deletion"}, {"type": "pull_request", "parameters": {}}]})
    code, text, calls = x.share("--unfinished")
    check("without the rule for main, nothing is shared", code and "does not require" in text, text)
    x.gh(**GITHUB | {"fails": RULES})
    code, text, calls = x.share("--unfinished")
    check("nor if nobody can tell", code and "no network" in text, text)
    check("before anything is uploaded", x.branches() == before and calls == [], calls)
    x.gh(**GITHUB)

    code, text, calls = x.share("--unfinished")
    check("a league that was given up is shared", code == 0 and PR in text, text)
    want = paths("", *TABLES)
    want |= paths("notebooks/", "pilots/pilot-01/kinnan.md", "by-pilot/codex/pilot-05/winota.md")
    want |= paths("game-0/", *LOGS, "talk.log") | paths("game-1/", *LOGS, "pilots.json")
    check("with these files", x.uploaded() == want, x.uploaded() ^ want)
    packed = x.read("game-0/transcript-full.log.xz")
    check("the whole transcript comes back", lzma.decompress(packed) == TRANSCRIPT.encode())
    short = x.read("game-0/transcript.log").decode()
    check("the other one is short", short == SHORT, short)
    page = x.read("README.md").decode()
    check("the page lists the games", page == PAGE, page)
    about = json.loads(x.read("game-1/pilots.json"))
    check("only who played, time and tokens are shared", about == SHARED, about)
    seating, two = x.read("seating.csv").decode(), SEATING[: SEATING.index("2,pilot-03")]
    check("a game that is not finished stays out", seating == two, seating)
    create, merge = calls
    title = ["--title", f"Add 2 games of league {ID}"]
    want = ["pr", "create", *title, "--body", "Made by scripts/share.py of cedh-agents."]
    want += ["--repo", "github/gamelogs", "--base", "main", "--head", f"share-{ID}"]
    check("a pull request is opened, although a fork has one of this name", create == want, create)
    want = ["pr", "merge", PR, "--auto", "--squash", "--match-head-commit", x.head()]
    check("which merges by itself, with this commit", merge == want, merge)
    made = x.git(
        "log", "-1", "--format=%an <%ae> %ad, %cn <%ce> %cd, %B", "--date=format:%z", x.head()
    )
    want = f"some-login <{NOREPLY}> +0000, some-login <{NOREPLY}> +0000, {title[1]}\n\n"
    check("the commit says nothing about the machine", made == want, made)
    check("the clone is deleted", [*x.temp.iterdir()] == [kept], [*x.temp.iterdir()])
    check("cedh-agents stays as it was", not x.git("status", "--porcelain", cwd=x.agents))
    check("gamelogs too", not any(x.gamelogs.iterdir()))

    result, game = x.league / ID / "game-0/result.txt", x.league / ID / "game-1"
    for where in ("a pull request", "main"):
        before = x.branches()
        write(result, "Another game 0\n")
        code, text, calls = x.share("--unfinished")
        check(f"another game 0 than in {where} is refused", code and "another game-0" in text, text)
        check("before anything is uploaded", x.branches() == before and calls == [], calls)
        write(result, "Winner of game 0\n")
        game.rename(x.top / "game-1")
        code, text, calls = x.share("--unfinished")
        check(
            f"a game that is only in {where} is named", code and "not here: game-1." in text, text
        )
        check("and it stays there", x.branches() == before and calls == [], calls)
        (x.top / "game-1").rename(game)
        if where == "a pull request":
            x.merge()

    before = x.branches()
    x.requests()
    code, text, calls = x.share("--unfinished")
    check("nothing new", code == 0 and "nothing new" in text, text)
    asked = x.requests()
    check(
        "git downloads the clone, its first files and the league, not each game", asked == 3, asked
    )
    check("so nothing is opened", calls == [] and x.branches() == before, calls)

    notebook = x.league / "notebooks/pilots/pilot-01/kinnan.md"
    write(notebook, NAMES)
    code, text, calls = x.share("--unfinished")
    lines = [n for n in range(1, 10) if f"/pilot-01/kinnan.md:{n}: " in text]
    check(
        "the names of the machine and its user are found",
        code and lines == [2, 3, 4, 5, 6, 7, 8],
        text,
    )
    check("before they are uploaded", x.branches() == before and calls == [], calls)
    told = ("somelogin", "cellar", "some body", "some.body", "attic")
    check(
        "and not printed", "private name" in text and not any(w in text.lower() for w in told), text
    )
    write(notebook, "Kinnan is somelogin.\n")
    code, text, calls = x.share("--unfinished", "--dry-run")
    check("the message names the way out", code and "--public NAME" in text, text)
    code, text, calls = x.share("--unfinished", "--dry-run", "--public", "SomeLogin")
    check("a name can be allowed", code == 0, text)
    write(notebook, "The root of the plan. The user is al.\n")
    for login in ("root", "al"):
        x.env |= dict.fromkeys(LOGIN, login)
        code, text, calls = x.share("--unfinished", "--dry-run")
        check(f"the login {login} stops no game", code == 0, text)
    x.env |= dict.fromkeys(LOGIN, "SomeLogin")
    write(notebook, "# pilot-01/kinnan notebook\n")

    write(x.league / "results.csv", RESULTS + GAME_2)
    x.finish(2, TRANSCRIPT.replace("YOUR HAND:", "IN HAND:"))
    code, text, calls = x.share()
    where = str(x.league / ID / "game-2")
    check("a game that cannot be shortened is named", code and f"{where}: This" in text, text)
    x.finish(2, TRANSCRIPT + "[  10.0] P2 REASON: I read /home/someone/notes.txt\n")
    code, text, calls = x.share()
    check(
        "a personal path is found", code and "transcript-full.log.xz:11: has a home" in text, text
    )
    check("before it is uploaded", calls == [] and x.branches() == before, calls)

    x.finish(2)
    x.gh(fails="pr create")
    code, text, calls = x.share()
    check("a run stops after the push", code and calls == [] and x.branches() != before, text)
    write(notebook, "# A new lesson\n")
    x.gh(fails="pr merge")
    code, text, calls = x.share()
    check("the next one opens the pull request, and stops", code and len(calls) == 1, calls)
    x.gh(fails=None, late=99)
    code, text, calls = x.share()
    check("nothing merges before GitHub has the new commit", code and calls == [], (text, calls))
    x.gh(late=2)
    code, text, calls = x.share()
    made = [" ".join(call[:2]) for call in calls]
    check("the last one opens no other", code == 0 and made == ["pr merge"], (text, made))
    check("and merges the new commit", x.head() in calls[0], calls)
    want = paths("game-2/", *LOGS, "talk.log")
    want |= paths(
        "", "README.md", "seating.csv", "results.csv", "notebooks/pilots/pilot-01/kinnan.md"
    )
    check("one more game adds one", x.uploaded() == want, x.uploaded() ^ want)
    page = x.read("README.md").decode()
    check("the page has it too", page.startswith(PAGE) and "| Aborted | 3 |" in page, page)
    x.merge()

    (x.league / NEWER).mkdir()
    code, text, calls = x.share()
    check("two leagues at once are refused", code and "It has 2" in text, text)
    (x.league / ID).rename(x.top / ID)
    code, text, calls = x.share()
    check("so is a league without a finished game", code and "no finished game" in text, text)


def check_get_games(x):
    """After check_share: one league with games 0 to 2, and another that has begun."""
    code, text, games = x.get_games()
    check("the leagues are listed", code == 0 and text.startswith(LISTED), text)
    check("which gets no game", games == [], games)
    code, text, games = x.get_games(f"{ID}/1")
    folder = x.gamelogs / "leagues" / ID
    check("one game", code == 0 and text == f"{folder / 'game-1'}\n", text)
    check("and not another", games == [f"{ID}/game-1"], games)
    check("with the tables of its league", all((folder / name).exists() for name in TABLES))
    objects = x.git("rev-list", "--objects", "--missing=print", "HEAD", cwd=x.gamelogs)
    check("the others are not even downloaded", "\n?" in objects, objects)
    check("cedh-agents stays as it was", not x.git("status", "--porcelain", cwd=x.agents))
    for bad, why in (("ffff", "no league ffff"), (f"{ID}/7", "no game 7. It has 0, 1, 2.")):
        code, text, games = x.get_games(bad)
        check(f"{bad} is refused", code and why in text and len(games) == 1, text)
    code, text, games = x.get_games("3f9a")
    whole = [f"{ID}/game-{n}" for n in range(3)]
    check("the end of an ID gets the league", code == 0 and games == whole, (text, games))

    write(x.league / "seating.csv", SEATING)
    write(x.league / "results.csv", RESULTS)
    (x.league / "pilot_results.csv").unlink()  # a league that never used play.py
    x.finish(0, ident=NEWER)
    x.finish(1, ident=NEWER)
    code, text, _ = x.share("--unfinished")
    check("another league is shared", code == 0, text)
    x.merge(NEWER)
    code, text, games = x.get_games()
    newer = f"{NEWER}  2027-01-02  2 games  kinnan, rog-si, sisay, winota, yuriko (claude:haiku, claude:opus)\n"
    check("the newest league comes first", text.startswith(newer), text)
    check("then the other one", text.endswith(LISTED) and games == whole, text)
    code, text, games = x.get_games("20")
    check("20 fits both", code and "more than one" in text, text)
    code, text, games = x.get_games("2027/0", "2027/1")
    both = [*whole, f"{NEWER}/game-0", f"{NEWER}/game-1"]
    check("two games of the new league", code == 0 and games == both, (text, games))

    plain, everything, worktree = (x.top / name for name in ("plain", "everything", "worktree"))
    for folder in (plain, everything):
        x.git("clone", "-q", x.agents, folder, cwd=x.top)
    x.git("submodule", "--quiet", "update", "--init", "--remote", cwd=plain)
    code, text, games = x.get_games("--all", folder=everything)
    check("--all gets everything", code == 0 and games == both, (text, games))
    for folder in (plain, everything):
        code, text, games = x.get_games("2027/1", folder=folder)
        check(f"in {folder.name}, one game hides no other", code == 0 and games == both, text)
    x.git("worktree", "add", "-q", worktree, cwd=x.agents)
    code, text, games = x.get_games("2027/1", folder=worktree)
    check("a worktree has games of its own", games == [f"{NEWER}/game-1"], (text, games))


def check_tournament_reports(x):
    """Exercise the real public export, including its refusal to upload personal details."""
    names = ["kinnan", "sisay", "rog-si", "yuriko"]
    entrants = [Entrant(f"pilot-0{i}/{deck}", "claude:haiku") for i, deck in enumerate(names, 1)]
    tournament = Tournament("review-test", 7, 2, 0, entrants)
    definition = ["seed = 7", "rounds = 2", "cut = 0", "entrants = ["]
    for entrant in entrants:
        ident, deck = entrant.pilot.split("/")
        definition.append(f'{{ pilot = "{ident}", deck = "{deck}", model = "claude:haiku" }},')
        write(x.agents / f"decks/{deck}/main.txt", "Open decklist")
    definition.append("]")
    write(x.league / "tournaments/review-test.toml", "\n".join(definition))
    write(x.league / "pilots.txt", "\n".join(f"{e.pilot} {e.model}" for e in entrants) + "\n")
    games = [pods[0] for pods, _ in schedule(tournament)]
    rows = [f"{i}," + ",".join(entrants[e].pilot for e in pod) + "," for i, pod in enumerate(games)]
    header = "game,seat1,seat2,seat3,seat4,sits_out"
    write(x.league / "seating.csv", header + "\n" + "\n".join(rows) + "\n")
    result_header = header + ",result,turn,seed\n"
    results = [row + ",draw,4,42\n" for row in rows]
    review = {
        "smart_plays": ["Held interaction for a visible threat."],
        "mistakes": [
            {"category": "reasonable-risk", "explanation": "Took a sound risk with a bad outcome."}
        ],
        "rankings": [{"deck": deck, "reason": f"Strength of {deck}."} for deck in names],
        "interface": "",
    }

    def saved_review(game, private=False):
        seats = []
        for i, entrant in enumerate(games[game]):
            ident, deck = entrants[entrant].pilot.split("/")
            reply = review | {"interface": "SomeLogin" if private and i == 0 else ""}
            seats.append(
                {
                    "seat": f"P{i + 1}",
                    "id": ident,
                    "deck": deck,
                    "status": "ok",
                    "final_reply": json.dumps(reply) if i < 2 else "INTERNAL UNSTRUCTURED REPLY",
                }
            )
        saved = {"game": str(game), "seats": seats}
        write(x.league / ID / f"game-{game}/pilots.json", json.dumps(saved))

    x.finish(0)
    saved_review(0)
    write(x.league / "results.csv", result_header + results[0])
    code, said, _ = x.share("--unfinished")
    check("unfinished tournament reviews stay private", code == 0, said)
    check(
        "no aggregate before completion", b"aggregate decklist rankings" not in x.read("README.md")
    )

    x.finish(1)
    write(x.league / "results.csv", result_header + "".join(results))
    saved_review(1, private=True)
    before = x.branches()
    code, said, calls = x.share()
    check("a personal detail in a tournament review blocks sharing", code != 0, said)
    check("nothing with that detail was uploaded", x.branches() == before and not calls, calls)

    saved_review(1)
    code, said, _ = x.share()
    check("the completed tournament's reviews can be shared", code == 0, said)
    page = x.read("README.md").decode("utf-8")
    expected = (
        "aggregate decklist rankings",
        "after-action report",
        "Held interaction for a visible threat.",
        "Reasonable risk / unlucky outcome",
        "Strength of kinnan.",
    )
    check(
        "the aggregate and pilot reviews appear on the league page",
        all(t in page for t in expected),
        page,
    )
    check("unstructured replies are not published", "INTERNAL UNSTRUCTURED REPLY" not in page, page)
    check(
        "raw final replies stay out of public metadata",
        b"final_reply" not in x.read("game-1/pilots.json"),
    )


with tempfile.TemporaryDirectory() as temp:
    check_py = Path(sys.argv[1]).read_text("utf-8") if sys.argv[1:] else CHECK
    world = World(Path(temp).resolve(), check_py)
    check_share(world)
    check_get_games(world)
with tempfile.TemporaryDirectory() as temp:
    check_tournament_reports(World(Path(temp).resolve(), check_py))
print("PASS" if all(ok) else "FAIL", flush=True)
sys.exit(not all(ok))
