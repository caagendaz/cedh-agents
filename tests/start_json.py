"""start_json.py : start.sh --json, which scripts/play.py reads, and start.sh --setup open table 2 and say who sits where.
P1 takes the first turn there, whatever the seed.

start.sh opens the table itself here, not T from drv.py. It also stops and shows the log if the table does not open.
It runs in a copy of the repository, because tables.py draws games in league/ at the same time."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ROOT = Path(tempfile.mkdtemp(prefix="cedh-start-json-"))
for folder in ("decks", "league", "rules", "scripts", "table"):
    shutil.copytree(REPO / folder, ROOT / folder)
(ROOT / "build").symlink_to(REPO / "build")
DECKS = ["blue-farm", "rog-si", "kinnan", "yuriko"]
# Numbers that tables.py does not draw, because start.sh lets nobody play at two tables.
PILOTS = [f"pilot-{i}/{deck}" for i, deck in enumerate(DECKS, 91)]
ok = []


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-1500:], flush=True)


def start(game, **more):
    command = [ROOT / "scripts/start.sh", "--json", "2", game, "7"]
    env = {"FORGE_DIR": str(REPO / "forge"), **os.environ, **more}
    return subprocess.run(command, capture_output=True, text=True, env=env)


def asked(token):
    with urllib.request.urlopen(f"http://127.0.0.1:8100/{token}/note", b"x", timeout=10) as r:
        return r.read().decode()


seating = f"game,seat1,seat2,seat3,seat4,sits_out\njson,{','.join(PILOTS)},\n"
(ROOT / "league/seating.csv").write_text(seating)
try:
    done = start("none")
    good = done.returncode == 1 and not done.stdout and "not drawn" in done.stderr
    check("why it cannot start is on stderr", good, done)
    done = start("json", TABLE_HEAP="lots")
    check("TABLE_HEAP must be a size", done.returncode and "such as 768m" in done.stderr, done)
    done = start("json", TABLE_HEAP="999999g")
    check("a bigger heap needs more free memory", "too little for another" in done.stderr, done)
    done = start("json", TABLE_HEAP="1g")
    check("the table opens", done.returncode == 0, done.stderr)
    java = subprocess.run(["pgrep", "-af", "^java .*MtgTable 8100"], capture_output=True, text=True)
    check("with the heap of TABLE_HEAP", " -Xmx1g " in java.stdout, java.stdout)
    if done.returncode:
        sys.exit(done.stderr)
    said = json.loads(done.stdout)
    got = (said["table"], said["game"], said["port"], os.path.isdir(said["out"]))
    check("the table, the game, the port and OUT", got == (2, "json", 8100, True), got)
    seats = said["seats"]
    got = [(x["seat"], x["index"], x["pilot"], x["deck"], x["name"]) for x in seats]
    names = ["BlueFarm", "RogSi", "Kinnan", "Yuriko"]
    want = [(f"P{i + 1}", i + 1, PILOTS[i], DECKS[i], names[i]) for i in range(4)]
    check("the seats", got == want, got)
    tokens = [x["token"] for x in seats]
    good = len(set(tokens)) == 4 and all(x.endswith("-8100") for x in tokens)
    check("each seat has a token of its own, for table 2", good)
    own = [[t for t in tokens if t in x["prompt"]] == [x["token"]] for x in seats]
    check("each prompt has its seat's token and no other", all(own), own)
    own = [f"league/notebooks/pilots/{PILOTS[i]}.md" for i in range(4)]
    good = all(f"Your notebook is {own[i]}." in x["prompt"] for i, x in enumerate(seats))
    check(
        "each prompt names its pilot's notebook, and it is there",
        good and all((ROOT / x).is_file() for x in own),
    )
    check("the table knows the tokens", all("Unknown" not in asked(x) for x in tokens))
    check("and no other", asked("bad").strip() == "Unknown token.")
    check("the table has removed its copy", not Path(said["out"], "seats").exists())

    # What a tournament relies on: P1 takes the first turn whatever the seed, and a deck may be there twice.
    twice = ["pilot-95/kinnan", "pilot-96/kinnan", "pilot-97/yuriko", "pilot-98/rog-si"]
    with (ROOT / "league/seating.csv").open("a") as f:
        f.write(f"first,{','.join(twice)},\n")
    first = []
    for seed in ("7", "8", "9"):
        subprocess.run(["pkill", "-f", "MtgTable 8100"])
        time.sleep(1)
        command = [ROOT / "scripts/start.sh", "--json", "2", "first", seed]
        env = {"FORGE_DIR": str(REPO / "forge"), **os.environ}
        done = subprocess.run(command, capture_output=True, text=True, env=env)
        log = (
            Path(json.loads(done.stdout)["out"], "transcript.log") if done.returncode == 0 else None
        )
        found = re.search(
            r"(P[1-4]) \w+(, you are| is) going first", log.read_text() if log else ""
        )
        first.append(found[1] if found else done.stderr[-300:])
    check("P1 takes the first turn with every seed", first == ["P1"] * 3, first)
    names = [x["name"] for x in json.loads(done.stdout)["seats"]] if done.returncode == 0 else []
    check("a deck can sit at a table twice", names[:2] == ["Kinnan", "Kinnan"], names)

    subprocess.run(["pkill", "-f", "MtgTable 8100"])
    time.sleep(1)
    league = ROOT / "league"
    # A number that tables.py does not draw: its results may be in the copy.
    (league / "setups").mkdir()
    shutil.copy(REPO / "examples/setup.toml", league / "setups/41.toml")
    exact = ["pilot-05/kinnan", "pilot-02/yuriko", "pilot-03/winota", "pilot-08/rog-si"]
    for pilot in exact[:3]:
        (league / f"notebooks/pilots/{pilot}.md").parent.mkdir(parents=True, exist_ok=True)
        (league / f"notebooks/pilots/{pilot}.md").write_text("a lesson")
    more = "league/notebooks/pilots/pilot-05/matchups.md"
    (ROOT / more).write_text("another lesson")
    (league / "notebooks/pilots/pilot-05/blank.md").write_text("")
    # Time is called at once, so that the game ends by itself.
    env = {"FORGE_DIR": str(REPO / "forge"), **os.environ, "JOPT": "-DtimeLimitMs=1 -DovertimeMs=1"}

    def script(*command):
        return subprocess.run(
            [ROOT / "scripts" / command[0], *command[1:]], capture_output=True, text=True, env=env
        )

    done = script("start.sh", "--setup", "2", "41", "8")
    check("--setup takes no other seed", done.returncode and "in the setup" in done.stderr, done)
    with (league / "seating.csv").open("a") as f:
        f.write(f"40,{','.join(PILOTS)},\n")
    done = script("start.sh", "--setup", "2", "40")
    check(
        "--setup needs a setup, also for a drawn game", "no league/setups/40" in done.stderr, done
    )
    done = script("start.sh", "--setup", "2", "json")
    check("and the number of a game", "the number of a game" in done.stderr, done)
    done = script("start.sh", "--setup", "2", "41")
    check("a setup opens the table", done.returncode == 0, done)
    models = ["claude:opus", "claude:fable", "claude:opus", "claude:haiku"]
    want = [f"P{i + 1}, {exact[i]}, model: {models[i]}" for i in range(4)]
    got = [x[17:-6] for x in done.stdout.splitlines() if x.startswith("----- prompt for ")]
    check("with its seats in order and their models", got == want, got)
    prompts = done.stdout.split("----- prompt for ")[1:]
    check(
        "a pilot is told of all its memory, and only that pilot",
        [more in x for x in prompts] == [True] + 3 * [False],
        prompts,
    )
    check("and not of a blank file", "blank.md" not in done.stdout, done.stdout)
    check(
        "a pilot with memory none plays without guides, and only that pilot",
        ["You play without guides" in x for x in prompts] == 3 * [False] + [True],
        prompts,
    )
    out = Path(done.stdout.split()[1])
    check(
        "and the seed of the setup",
        (out / "seed").read_text() == "7\n" and "seed" not in done.stdout,
    )
    for _ in range(60):
        if (out / "result.txt").exists():
            break
        time.sleep(1)
    done = script("finish.sh", "2", "41", out)
    pilots = ",".join(f"{pilot},{model}" for pilot, model in zip(exact, models))
    saved = (league / "pilot_results.csv").read_text() if done.returncode == 0 else ""
    check("finish.sh takes the models from the setup", f"41,{pilots},draw," in saved, (done, saved))
    saved = sorted(x.name for x in league.glob("[0-9]*/game-41/*"))
    check("and saves the logs in the folder of the league", "result.txt" in saved, saved)
    done = script("start.sh", "--setup", "2", "41")
    check("a game is played once", "has been played" in done.stderr, done)
finally:
    subprocess.run(["pkill", "-f", "MtgTable 8100"])
    shutil.rmtree(ROOT)
print("PASS" if ok and all(ok) else "FAIL", flush=True)
sys.exit(not (ok and all(ok)))
