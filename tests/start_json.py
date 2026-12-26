"""start_json.py : start.sh --json, which scripts/play.py reads, opens table 2 and says who sits where.

start.sh opens the table itself here, not T from drv.py. It also stops and shows the log if the table does not open."""

import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEATING = ROOT / "league/seating.csv"
PILOTS = ["pilot-1/blue-farm", "pilot-2/rog-si", "pilot-3/kinnan", "pilot-4/yuriko"]
DECKS = ["blue-farm", "rog-si", "kinnan", "yuriko"]
ok = []


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-1500:], flush=True)


def start(game):
    command = [ROOT / "scripts/start.sh", "--json", "2", game, "7"]
    return subprocess.run(command, capture_output=True, text=True)


def asked(token):
    with urllib.request.urlopen(f"http://127.0.0.1:8100/{token}/note", b"x", timeout=10) as r:
        return r.read().decode()


before = SEATING.read_text() if SEATING.exists() else None
SEATING.write_text(f"game,seat1,seat2,seat3,seat4,sits_out\njson,{','.join(PILOTS)},\n")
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
    check("the seats", got == [(f"P{i}", i, PILOTS[i], DECKS[i], names[i]) for i in range(4)], got)
    tokens = [x["token"] for x in seats]
    good = len(set(tokens)) == 4 and all(x.endswith("-8100") for x in tokens)
    check("each seat has a token of its own, for table 2", good)
    own = [[t for t in tokens if t in x["prompt"]] == [x["token"]] for x in seats]
    check("each prompt has its seat's token and no other", all(own), own)
    own = [f"league/notebooks/pilots/{p}.md" in x["prompt"] for x, p in zip(seats, PILOTS)]
    check("and names its own notebook", all(own), own)
    check("the table knows the tokens", all("Unknown" not in asked(x) for x in tokens))
    check("and no other", asked("bad").strip() == "Unknown token.")
    check("the table has removed its copy", not Path(said["out"], "seats").exists())
finally:
    subprocess.run(["pkill", "-f", "MtgTable 8100"])
    if before is None:
        SEATING.unlink()
    else:
        SEATING.write_text(before)
print("PASS" if ok and all(ok) else "FAIL", flush=True)
sys.exit(not (ok and all(ok)))
