"""tables.py : opens tables 1 and 10 with start.sh, as for real games. Tokens reach their own table, and finish.sh closes only one. No agents are used."""

import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT + "/table")
from pilot_tools import TableClient

ok = []
notebooks = []
prompts = []


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-1200:], flush=True)


def post(token, command, *lines):
    return TableClient(token).dispatch_tool(command, dict(zip(["reason"], lines, strict=True)))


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


print(run("scripts/draw.py", "--pilots", "8", "first", "second")[1])
with open(ROOT + "/league/pilots.txt") as f:
    pilots = f.read().split()
with open(ROOT + "/league/pilots.txt", "w") as f:
    f.writelines(f"{pilot} claude:model-{i}\n" for i, pilot in enumerate(pilots))
# Time is called in the first game after 20 seconds, so that it ends by itself.
games = {1: start(1, "first", JOPT="-DtimeLimitMs=20000 -DovertimeMs=1"), 10: start(10, "second")}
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
code, text = run("scripts/start.sh", "10", "second")
check("a table that is open is busy", code and "busy" in text, text)

code, text = run("scripts/start.sh", "2", "third", MIN_FREE_MB="99999999")
check("no table opens when memory is short", code and "too little for another table" in text, text)

for table, (out, tokens) in games.items():
    for i, token in enumerate(tokens):
        post(token, "note", f"mcp {table} {i}")
        run("table/mtg", token, "note", f"mtg {table} {i}")
    heard = re.findall(r"P(\d) REASON: (\w+) (\d+) (\d)", read(out + "/transcript.log"))
    want = {(str(i), way, str(table), str(i)) for i in range(4) for way in ("mcp", "mtg")}
    check(f"table {table} hears its own four players and no others", set(heard) == want, heard)

out, tokens = games[10]
code, text = run("scripts/finish.sh", "10", "second", out)
check("a running game cannot be finished", code and "still running" in text, text)
out, tokens = games[1]
for _ in range(60):
    if os.path.exists(out + "/result.txt"):
        break
    time.sleep(1)
code, text = run("scripts/finish.sh", "1", "first", out)
check(
    "the first game is recorded",
    re.search("^first,.*,draw,", read(ROOT + "/league/results.csv"), re.MULTILINE),
    text,
)
check("its table is closed", run("pgrep", "-f", "MtgTable 8099")[0] == 1)
check("the other table is still open", "Noted" in post(games[10][1][0], "note", "still here"))
with open(ROOT + "/league/seating.csv") as f:
    second = next(line for line in f if line.startswith("second,"))
with open(ROOT + "/league/seating.csv", "a") as f:
    f.write(second.replace("second", "third"))
code, text = run("scripts/start.sh", "1", "third")
check("nobody plays at two tables", code and "still plays at another table" in text, text)
mine, *others = notebooks
start(1, "first")
check("a pilot finds its own lessons in its next game", read(f"{ROOT}/{mine}").endswith("a lesson"))
check("nobody else finds them", not any("a lesson" in read(f"{ROOT}/{path}") for path in others))
run("pkill", "-f", "MtgTable 8099")
run("pkill", "-f", "MtgTable 8108")
print("PASS" if all(ok) else "FAIL", flush=True)
sys.exit(0 if all(ok) else 1)
