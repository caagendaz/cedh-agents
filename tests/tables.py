"""tables.py : opens tables 1 and 10 with start.sh, as for real games. Tokens reach their own table, and finish.sh closes only one and saves its logs. No agents are used."""

import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT + "/table")
from pilot_tools import TableClient

ok = []
notebooks = []
prompts = []


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-1200:], flush=True)


def run(*command, **env):
    r = subprocess.run(command, cwd=ROOT, env={**os.environ, **env}, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def start(table, game, **env):
    _, text = run("scripts/start.sh", str(table), game, **env)
    out = re.search(r"^OUT (\S+)", text, re.MULTILINE)
    if not out:
        sys.exit(f"Table {table} did not open:\n{text}")
    prompts.append(text)
    notebooks.extend(re.findall(r"Your notebook is (\S+)\.", text))
    return out[1], re.findall(r"your token is (\S+)\.", text)


def read(path):
    return open(path).read()


print(run("scripts/draw.py", "--pilots", "8", "--games", "2")[1])
with open(ROOT + "/league/pilots.txt") as f:
    pilots = f.read().split()
with open(ROOT + "/league/pilots.txt", "w") as f:
    f.writelines(f"{pilot} claude:model-{i}\n" for i, pilot in enumerate(pilots))
# Time is called in the first game after 20 seconds, so that it ends by itself.
games = {1: start(1, "0", JOPT="-DtimeLimitMs=20000 -DovertimeMs=1"), 10: start(10, "1")}
decks = sorted(path.split("/")[-1] for path in notebooks)
check(
    "eight pilots, two of them with the same deck", len(decks) == 8 and len(set(decks)) == 7, decks
)
check("each has its own empty notebook", len(set(notebooks)) == 8, notebooks)
for path in notebooks:
    check(path, read(f"{ROOT}/{path}").endswith("## Game log\n"))
with open(f"{ROOT}/{notebooks[0]}", "a") as f:
    f.write("a lesson")
for i, pilot in enumerate(pilots):
    ident, deck = pilot.split("/")
    text = next(p for p in prompts if f", {pilot}, " in p)
    check(f"{pilot} is started with its model", f"{pilot}, model: claude:model-{i} -" in text, text)
    check("all four at its table see its ID", text.count(f"({deck}, {ident})") == 4, text)
said = [line for p in prompts for line in p.splitlines() if line.startswith("You are the lasting")]
check("no prompt tells a model", len(said) == 8 and "claude:" not in "".join(said), said)
code, text = run("scripts/start.sh", "10", "1")
check("a table that is open is busy", code and "busy" in text, text)

code, text = run("scripts/start.sh", "2", "2", MIN_FREE_MB="99999999")
check("no table opens when memory is short", code and "too little for another table" in text, text)

for table, (out, tokens) in games.items():
    for i, token in enumerate(tokens):
        TableClient(token).note(f"mcp {table} {i}")
        run("table/mtg", token, "note", f"mtg {table} {i}")
    heard = re.findall(r"P(\d) REASON: (\w+) (\d+) (\d)", read(out + "/transcript.log"))
    want = {(str(i), way, str(table), str(i)) for i in range(4) for way in ("mcp", "mtg")}
    check(f"table {table} hears its own four players and no others", set(heard) == want, heard)

out, tokens = games[10]
code, text = run("scripts/finish.sh", "10", "1", out)
check("a running game cannot be finished", code and "still running" in text, text)
out, tokens = games[1]
for _ in range(60):
    if os.path.exists(out + "/result.txt"):
        break
    time.sleep(1)
(league,) = Path(ROOT, "league").glob("[0-9]*")
league.rename(ROOT + "/away")
code, text = run("scripts/finish.sh", "1", "0", out)
make = re.search(r"league/\d{8}-\d{4}-[0-9a-f]{4}", text)
check("a league needs a folder for its logs", code and make and "league/games/" in text, text)
os.mkdir(f"{ROOT}/{make[0]}")
Path(ROOT, "away").rename(league)
code, text = run("scripts/finish.sh", "1", "0", out)
check("but not two", code and "exactly one folder" in text, text)
check("nothing is recorded", not os.path.exists(ROOT + "/league/results.csv"))
os.rmdir(f"{ROOT}/{make[0]}")
about = Path(ROOT, "about.json")
about.write_text("{}\n")
code, text = run("scripts/finish.sh", "--pilots", "a,b,c,d", "--pilots-file", about, "1", "0", out)
check(
    "the first game is recorded",
    re.search("^0,.*,draw,", read(ROOT + "/league/results.csv"), re.MULTILINE),
    text,
)
for log in ("transcript.log", "game.log", "result.txt"):
    saved = league / "game-0" / log
    check(f"{log} is saved in full", saved.read_bytes() == Path(out, log).read_bytes())
saved = league / "game-0/pilots.json"
check("and so is what is known of the pilots", saved.read_bytes() == about.read_bytes())
said = read(ROOT + "/league/pilot_results.csv")
seats = re.search("^0,(.*)", read(ROOT + "/league/seating.csv"), re.MULTILINE)[1].split(",")[:4]
who = ",".join(f"{pilot},{model}" for pilot, model in zip(seats, "abcd"))
check("who played each seat is recorded", f"\n0,{who},draw," in said, said)
check("its table is closed", run("pgrep", "-f", "MtgTable 8099")[0] == 1)
check("the other table is still open", "Noted" in TableClient(games[10][1][0]).note("still here"))
run("scripts/finish.sh", "1", "5", out)  # the same logs again, as another game
folders = sorted(p.name for p in league.iterdir())
check("two games go to one folder", folders == ["game-0", "game-5"], folders)
with open(ROOT + "/league/seating.csv") as f:
    row = next(line for line in f if line.startswith("1,"))
with open(ROOT + "/league/seating.csv", "a") as f:
    f.write("2" + row[1:])
code, text = run("scripts/start.sh", "1", "2")
check("nobody plays at two tables", code and "still plays at another table" in text, text)
mine, *others = notebooks
start(1, "0")
check("a pilot finds its own lessons in its next game", read(f"{ROOT}/{mine}").endswith("a lesson"))
check("nobody else finds them", not any("a lesson" in read(f"{ROOT}/{path}") for path in others))
run("pkill", "-f", "MtgTable 8099")
run("pkill", "-f", "MtgTable 8108")
print("PASS" if all(ok) else "FAIL", flush=True)
sys.exit(0 if all(ok) else 1)
