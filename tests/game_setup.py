#!/usr/bin/env python3
"""game_setup.py : checks what scripts/game_setup.py takes from the setup of a game, and what it refuses. Needs no container."""

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from schedule import Entrant, Tournament, schedule

GOOD = (ROOT / "examples/setup.toml").read_text("utf-8")
PILOTS = ["pilot-05/kinnan", "pilot-02/yuriko", "pilot-03/winota", "pilot-08/rog-si"]
ok = []


def check(n, c, x=""):
    ok.append(bool(c))
    if not c:
        print("BAD", n, str(x)[-1200:], flush=True)


with tempfile.TemporaryDirectory() as folder:
    league = Path(folder, "league")
    scripts = [
        f"scripts/{x}.py" for x in ("game_setup", "league", "schedule", "seat_numbers", "standings")
    ]
    for file in (*scripts, "table/pilot_tools.py"):
        Path(folder, file).parent.mkdir(exist_ok=True)
        shutil.copy(ROOT / file, Path(folder, file))
    shutil.copytree(ROOT / "decks", Path(folder, "decks"))
    (league / "setups").mkdir(parents=True)
    Path(folder, "rules").mkdir()
    shutil.copy(ROOT / "rules/notebook-template.md", Path(folder, "rules"))
    blank = (ROOT / "rules/notebook-template.md").read_text("utf-8")

    def write(name, text):
        (league / name).parent.mkdir(parents=True, exist_ok=True)
        (league / name).write_text(text, "utf-8")

    def run(game="12"):
        command = [sys.executable, "scripts/game_setup.py", game]
        r = subprocess.run(command, cwd=folder, capture_output=True, text=True)
        return r.returncode, r.stdout, r.stderr

    def refuses(what, why, old="", new=""):
        assert old in GOOD
        write("setups/13.toml", GOOD.replace(old, new, 1) if old else GOOD + new)
        code, out, text = run("13")
        check(f"refuses {what}", code and not out and why in text, (code, out, text))

    for pilot in PILOTS[:3]:
        write(f"notebooks/pilots/{pilot}.md", blank + f"\n- a lesson of {pilot}\n")
    write("notebooks/pilots/pilot-05/matchups.md", "RogSi: keep a counterspell.\n")
    write("handover/pilot-02/yuriko.md", "Watch Winota.\n")

    write("setups/12.toml", GOOD)
    for time in ("once", "again, after a table that failed"):
        code, out, text = run()
        models = ["claude:opus", "claude:fable", "claude:opus", "claude:haiku"]
        want = ["seed=7"]
        want += [
            f"pilot={p} model={m} guides={g}"
            for p, m, g in zip(PILOTS, models, ["yes", "yes", "yes", "no"], strict=True)
        ]
        check(
            f"the seed, the seats in their order and the models, {time}",
            out.splitlines() == want,
            out + text,
        )
    seating = (league / "seating.csv").read_text().splitlines()
    check("one row for the game", seating[1:] == ["12," + ",".join(PILOTS) + ","], seating)
    logs = [x.name for x in league.glob("[0-9]*")]
    good = len(logs) == 1 and re.fullmatch(r"\d{8}-\d{4}-[0-9a-f]{4}", logs[0])
    check("and one folder for the logs of the league, as from a draw", good, logs)
    for memory in ("notebooks/pilots/pilot-05/kinnan.md", "notebooks/pilots/pilot-05/matchups.md"):
        check(f"names the memory {memory}", memory in text, text)
    check("also a handover", "handover/pilot-02/yuriko.md" in text, text)

    refuses("a missing seed", "seed", "seed = 7", "")
    refuses("a seed that is no number", "seed", "seed = 7", 'seed = "7"')
    refuses("a deck that does not exist", "'kinan'", 'deck = "kinnan"', 'deck = "kinan"')
    refuses("a pilot twice", "pilot-05", 'pilot = "pilot-02"', 'pilot = "pilot-05"')
    refuses("a missing model", "model", 'model = "claude:opus" #', "#")
    refuses("a model that is not Claude's", "'codex'", 'model = "claude:fable"', 'model = "codex"')
    refuses("a misspelled key", "memroy", 'memory = "all"', 'memroy = "all"')
    refuses("three seats", "four", GOOD[GOOD.rindex("[[seats]]") :], "")
    refuses("a memory that does not exist", "'some'", 'memory = "none"', 'memory = "some"')
    for word in ("all", "own"):
        old, new = 'memory = "none"', f'memory = "{word}"'
        refuses(f"memory {word} that is not here", "pilot-08/rog-si", old, new)
    for word in ("guides", "none"):
        old, new = 'memory = "all"', f'memory = "{word}"'
        refuses(f"to forget memory with {word}", "pilot-05/kinnan", old, new)
    write("setups/12.toml", GOOD.replace('"all"', '"own"', 1).replace('"none"', '"guides"'))
    code, out, text = run()
    guides = [x.rsplit("=", 1)[1] for x in out.splitlines()[1:]]
    check("takes own and guides", guides == ["no", "yes", "yes", "yes"], out + text)
    told = [x.rsplit(", ", 1)[1] for x in text.splitlines()]
    want = ["without guides", "with guides", "with guides", "with guides"]
    check("says who has guides", told == want, text)
    write("setups/12.toml", GOOD.replace("pilot-08", "pilot-09"))
    code, _, text = run()
    check("refuses other pilots for a game that is seated", code and "seating.csv" in text, text)
    write("setups/12.toml", GOOD)
    write("notebooks/pilots/pilot-08/rog-si.md", blank.replace("{PILOT}", "pilot-08/rog-si"))
    check("an empty notebook is no memory", run()[0] == 0, run())
    write("notebooks/pilots/pilot-08/my notes.md", "a lesson")
    code, _, text = run()
    check("refuses a file that its pilot cannot open", code and "my notes.md" in text, text)
    (league / "notebooks/pilots/pilot-08/my notes.md").unlink()
    entrants = "".join(
        f'{{ pilot = "pilot-9{i}", deck = "kinnan", model = "codex" }},' for i in range(4)
    )
    write(
        "tournaments/cup.toml",
        f"seed = 1\nrounds = 1\ncut = 0\nfirst_game = 20\nentrants = [{entrants}]\n",
    )
    pod = schedule(
        Tournament("cup", 1, 1, 0, [Entrant(f"pilot-9{i}/kinnan", "codex") for i in range(4)], 20)
    )[0]
    with (league / "seating.csv").open("a") as f:
        f.write("20," + ",".join(f"pilot-9{e}/kinnan" for e in pod[0][0]) + ",\n")
    write("setups/21.toml", GOOD)
    code, out, text = run("21")
    check(
        "refuses a number that a tournament has reserved",
        code and not out and "tournament cup" in text,
        (code, text),
    )
    seating = (league / "seating.csv").read_text().splitlines()
    (league / "seating.csv").write_text("\n".join(seating[:-1]) + "\n")
    write("results.csv", "game,seat1\n12,x\n")
    code, _, text = run()
    check("refuses a game that has been played", code and "results.csv" in text, text)
    code, _, text = run("14")
    check("says that there is no setup", code and "league/setups/14.toml" in text, text)
    for game in ("../setups/12", "exact", "012"):
        code, _, text = run(game)
        check(f"a game is a number, not {game}", code and "the number of a game" in text, text)
    check("no second folder for the logs", [x.name for x in league.glob("[0-9]*")] == logs)
    check("refused setups seat nobody", len((league / "seating.csv").read_text().splitlines()) == 2)

print("PASS" if all(ok) else "FAIL", flush=True)
sys.exit(not all(ok))
