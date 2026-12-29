"""seat_numbers.py : checks that a league from when the seats were P0 to P3 is read correctly, also if it goes on with P1 to P4. Needs no container."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import seat_numbers
import share
from schedule import Entrant, Tournament, schedule
from standings import course
from tournament_reports import _game_reviews

ok = []


def check(n, c, x=""):
    ok.append(bool(c))
    if not c:
        print("BAD", n, str(x)[-1200:], flush=True)


for text, want in (
    ("P0 Kinnan", (1, "Kinnan")),
    ("P1 Kinnan", (2, "Kinnan")),
    ("P3 Kinnan", (4, "Kinnan")),
    ("seat 1 Kinnan", (1, "Kinnan")),
    ("seat 4 Kinnan", (4, "Kinnan")),
    ("P4 Kinnan", None),
    ("seat 0 Kinnan", None),
    ("draw", None),
    ("aborted", None),
):
    check(f"the winner in {text!r}", seat_numbers.winner(text) == want, seat_numbers.winner(text))

for first in (0, 1):
    names = [f"P{i}" for i in range(first, first + 4)]
    row = {f"p{i}_model": f"m{n}" for n, i in enumerate(range(first, first + 4), 1)}
    got = seat_numbers.models(row)
    check(f"the models from {names[0]} on", got == ["m1", "m2", "m3", "m4"], got)
    seats = [{"seat": name} for name in reversed(names)]
    got = seat_numbers.in_order(seats)
    check(f"the seats from {names[0]} on", got == seats[::-1], got)
check("three seats are not a game", seat_numbers.in_order([{"seat": "P1"}] * 3) is None)
check("nor is a seat that is there twice", seat_numbers.in_order([{"seat": "P1"}] * 4) is None)

# One deck in every seat, so that only the numbers can tell who won.
t = Tournament("cup", 1, 2, 0, [Entrant(f"pilot-0{i}/kinnan", "codex") for i in range(1, 5)])
pods = [[t.entrants[e].pilot for e in games[0]] for games, _ in schedule(t)]
rounds = course(t, {"0": (pods[0], "P1 Kinnan"), "1": (pods[1], "seat 2 Kinnan")}).rounds
won = [stage.games[0].winner for stage in rounds]
want = [schedule(t)[r][0][0][1] for r in (0, 1)]
check("a tournament that went on has the right winners", won == want, (won, want))

with tempfile.TemporaryDirectory() as folder:
    league = Path(folder)
    header = "game,seat1,seat2,seat3,seat4,sits_out,result,turn,seed\n"
    rows = f"0,{','.join(pods[0])},,P1 Kinnan,5,11\n1,{','.join(pods[1])},,seat 1 Kinnan,4,12\n"
    (league / "results.csv").write_text(header + rows)
    header = "game,p0_pilot,p0_model,p1_pilot,p1_model,p2_pilot,p2_model,p3_pilot,p3_model,result,turn,seed\n"
    rows = f"0,{','.join(f'{x},m{i}' for i, x in enumerate(pods[0], 1))},P1 Kinnan,5,11\n"
    (league / "pilot_results.csv").write_text(header + rows)
    (league / "pilots.txt").write_text("")
    for game, first in ((0, 0), (1, 1)):
        (league / f"game-{game}").mkdir()
        lines = [f"OUTCOME P{i} Kinnan: loss\n" for i in range(first, first + 4)]
        (league / f"game-{game}/result.txt").write_text("".join(lines))
    page = share.page(league, sorted(league.glob("game-*")))
    lines = page.splitlines()
    check("the page counts from 1", "| Game | P1 | P2 | P3 | P4 |" in page, page)
    check("also in an older game", "| P2 Kinnan won |" in lines[-2], page)
    check("with its models", "<br>m1 |" in lines[-2] and "<br>m4 |" in lines[-2], page)
    check("and in a newer one", "| P1 Kinnan won |" in lines[-1], page)
    check("it says which logs count from 0", "the seats are P0 to P3 instead: 0." in page, page)

    game = rounds[0].games[0]
    review = {"smart_plays": ["x"], "mistakes": [], "interface": ""}
    saved = league / "20261225-0000-abcd/game-0"
    saved.mkdir(parents=True)
    (saved / "result.txt").write_text("")
    for first in (0, 1):
        seats = []
        for i, e in enumerate(game.seats, first):
            ident, deck = t.entrants[e].pilot.split("/")
            seats.append({"seat": f"P{i}", "id": ident, "deck": deck, "status": "ok"})
            seats[-1]["final_reply"] = json.dumps(review)
        (saved / "pilots.json").write_text(json.dumps({"game": "0", "seats": seats}))
        found = _game_reviews(league, game, t, ["kinnan"])
        check(f"reviews are found with seats from P{first}", len(found) == 4, found)

    # The line of finish.sh that takes the winner from result.txt
    script = (ROOT / "scripts/finish.sh").read_text("utf-8").splitlines()
    winner = "\n".join(x for x in script if "WINNER=$(sed" in x) + '\necho "$WINNER"'
    for first in (0, 1):
        text = [
            f"OUTCOME P{i} Kinnan: {'win' if i == 2 else 'loss'}\n" for i in range(first, first + 4)
        ]
        (league / "result.txt").write_text("".join(text))
        if bash := shutil.which("bash"):
            run = [bash, "-c", f"DIR='{league}'\n{winner}"]
            said = subprocess.run(run, capture_output=True, text=True, check=False).stdout.strip()
            want = ("P2 Kinnan", "seat 2 Kinnan")[first]
            check(f"finish.sh writes the winner of a game from P{first}", said == want, said)

print("PASS" if ok and all(ok) else "FAIL")
sys.exit(not ok or not all(ok))
