"""start_json.py : start.sh --json, which scripts/play.py reads, opens table 2 and says who sits where.

start.sh opens the table itself here, not T from drv.py. It also stops and shows the log if the table does not open.
It runs in a copy of the repository, because tables.py draws games in league/ at the same time."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ROOT = Path(tempfile.mkdtemp(prefix="cedh-start-json-"))
for folder in ("league", "scripts"):
    shutil.copytree(REPO / folder, ROOT / folder)
(ROOT / "build").symlink_to(REPO / "build")
DECKS = ["blue-farm", "rog-si", "kinnan", "yuriko"]
# Numbers that tables.py does not draw, because start.sh lets nobody play at two tables.
PILOTS = [f"pilot-{i}/{deck}" for i, deck in enumerate(DECKS, 91)]
ok = []


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-1500:], flush=True)


def start(game):
    command = [ROOT / "scripts/start.sh", "--json", "2", game, "7"]
    env = {"FORGE_DIR": str(REPO / "forge"), **os.environ}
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
    done = start("json")
    check("the table opens", done.returncode == 0, done.stderr)
    if done.returncode:
        sys.exit(done.stderr)
    said = json.loads(done.stdout)
    got = (said["table"], said["game"], said["port"], os.path.isdir(said["out"]))
    check("the table, the game, the port and OUT", got == (2, "json", 8100, True), got)
    seats = said["seats"]
    got = [(x["seat"], x["index"], x["pilot"], x["deck"], x["name"]) for x in seats]
    names = ["BlueFarm", "RogSi", "Kinnan", "Yuriko"]
    want = [(f"P{i}", i, PILOTS[i], DECKS[i], names[i]) for i in range(4)]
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
finally:
    subprocess.run(["pkill", "-f", "MtgTable 8100"])
    shutil.rmtree(ROOT)
print("PASS" if ok and all(ok) else "FAIL", flush=True)
sys.exit(not (ok and all(ok)))
