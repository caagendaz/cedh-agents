"""tables.py : opens tables 1 and 10 with start.sh, as for real games. Tokens reach their own table, finish.sh closes only one and saves its logs, and shorten.py can read what the table writes. No agents are used."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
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


def start(table, game, *seed, **env):
    _, text = run("scripts/start.sh", str(table), game, *seed, **env)
    out = re.search(r"^OUT (\S+)", text, re.MULTILINE)
    if not out:
        sys.exit(f"Table {table} did not open:\n{text}")
    prompts.append(text)
    notebooks.extend(re.findall(r"Your notebook is (\S+)\.", text))
    return out[1], re.findall(r"your token is (\S+)\.", text)


def read(path):
    return open(path).read()


def answer(token, *answers):
    """Answers this player's open prompt, and returns that prompt. The next one can need another player first."""
    prompt = TableClient(token).wait()
    code = re.search(r"^Answer code: (\d+)$", prompt, re.MULTILINE)[1]
    TableClient(token, wait_ms=500).act(code, answers)
    return prompt


def check_short_logs(out, tokens):
    """The first moves of a game: scripts/shorten.py looks for words that table/*.java writes."""
    answer(tokens[0], "nonsense")
    for token in tokens:
        answer(token, "ok")
    prompt = TableClient(tokens[0]).wait()
    # Something in its hand that P1 can play: a land, or a spell that costs nothing.
    play = r"^  (#\S+)  ((?:Play land|Cast) ([^\[{\n]+?))(?: \{cost: .*)?$"
    code, label, card = re.search(play, prompt, re.MULTILINE).groups()
    answer(tokens[0], code)
    with tempfile.TemporaryDirectory() as temp:
        source, short = Path(temp, "source"), Path(temp, "short")
        source.mkdir()
        short.mkdir()
        shutil.copy(out + "/transcript.log", source)
        Path(source, "game.log").touch()  # the table writes it when the game ends
        failed, text = run("scripts/shorten.py", str(source), str(short))
        check("the transcript of a table can be shortened", not failed, text)
        text = "" if failed else (short / "transcript.log").read_text()
    hands = re.findall(r"^\[.*?\] (P\d) HAND: (.+)", text, re.MULTILINE)
    check("it shows all four hands", {seat for seat, _ in hands} == {"P1", "P2", "P3", "P4"}, text)
    check("with their cards", hands and card in hands[0][1].split("; "), (card, hands))
    check(
        "why an answer was refused",
        re.search(r"^\[.*?\] P1 !! 'nonsense' ", text, re.MULTILINE),
        text,
    )
    said = re.findall(r"^\[.*?\] (P\d.*) -> (.*)", text, re.MULTILINE)
    check("every answer", len(said) == 6, said)
    kept = [question for question, meaning in said if meaning == "ok [Keep]"]
    check(
        "the question before it", len(kept) == 4 and all("keep your hand?" in q for q in kept), said
    )
    check("and its meaning", ("P1", f"{code} [{label}]") in said, said)


# The seeds give table 10 the same hands every time.
DECKS = ("blue-farm", "kinnan", "kinnan", "rog-si", "rog-thras", "sisay", "winota", "yuriko")
pilots = [f"pilot-{n:02}/{deck}" for n, deck in enumerate(DECKS, 1)]
with open(ROOT + "/league/pilots.txt", "w") as f:
    f.writelines(f"{pilot} claude:model-{i}\n" for i, pilot in enumerate(pilots))
print(run("scripts/draw.py", "--seed", "1", "--games", "2")[1])
# Time is called in the first game after 20 seconds, so that it ends by itself.
games = {1: start(1, "0", JOPT="-DtimeLimitMs=20000 -DovertimeMs=1"), 10: start(10, "1", "1")}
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
    want = {(str(i + 1), way, str(table), str(i)) for i in range(4) for way in ("mcp", "mtg")}
    check(f"table {table} hears its own four players and no others", set(heard) == want, heard)

out, tokens = games[10]
check_short_logs(out, tokens)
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
