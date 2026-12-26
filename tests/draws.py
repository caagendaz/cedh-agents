"""draws.py : checks who draw.py puts at which table, and how it numbers games and leagues. Needs no container."""

import calendar
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from schedule import Entrant, Tournament, schedule

# Always these seven, so that a new deck in the league does not change what the checks count.
DECKS = ("blue-farm", "kinnan", "rog-si", "rog-thras", "sisay", "winota", "yuriko")
ok = []


def check(n, c, x=""):
    ok.append(bool(c))
    if not c:
        print("BAD", n, str(x)[-1200:], flush=True)


class League:
    """An empty league with seven real decks."""

    def __init__(self, folder, pilots=None):
        self.root = Path(folder)
        (self.root / "scripts").mkdir()
        for script in ("draw.py", "league.py", "schedule.py", "standings.py"):
            shutil.copy(ROOT / "scripts" / script, self.root / "scripts")
        (self.root / "league/decks").mkdir(parents=True)
        for name in DECKS:
            shutil.copy(ROOT / f"league/decks/{name}.txt", self.root / "league/decks")
        if pilots:
            (self.root / "league/pilots.txt").write_text("\n".join(pilots) + "\n")

    def draw(self, *args):
        command = [sys.executable, "scripts/draw.py", *map(str, args)]
        r = subprocess.run(command, cwd=self.root, capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    def ids(self):
        return [
            p.name for p in (self.root / "league").iterdir() if p.is_dir() and p.name != "decks"
        ]

    def games(self):
        rows = (self.root / "league/seating.csv").read_text().splitlines()[1:]
        return {row.split(",")[0]: row.split(",")[1:5] for row in rows}


def league(pilots=None):
    return League(tempfile.mkdtemp(dir=TEMP), pilots)


def deck(pilot):
    return pilot.split("/")[1]


with tempfile.TemporaryDirectory() as TEMP:
    for seed in range(20):
        x = league()
        for first in (1, 5, 9):
            pilots = ["--pilots", 16] if first == 1 else []
            code, text = x.draw("--seed", seed, *pilots, *range(first, first + 4))
            check("sixteen pilots can play four games at once", code == 0, text)
            seats = [p for g in range(first, first + 4) for p in x.games()[str(g)]]
            check("everyone plays once in a round", len(set(seats)) == 16, seats)
        for game, pilots in x.games().items():
            check(f"game {game} has four decks", len({deck(p) for p in pilots}) == 4, pilots)
        pilots = (x.root / "league/pilots.txt").read_text().split()
        copies = Counter(map(deck, pilots)).values()
        check("the decks are shared evenly", set(copies) == {2, 3}, copies)

    x = league(
        [
            f"pilot-{n}/{d} claude:opus"
            for n, d in enumerate(4 * ("kinnan", "yuriko", "winota", "sisay"))
        ]
    )
    for first in (1, 5):
        code, text = x.draw(*range(first, first + 4))
        check("four decks fill four tables", code == 0, text)
    tables = [{deck(p) for p in pilots} for pilots in x.games().values()]
    check("each table has all four decks", all(len(t) == 4 for t in tables), tables)

    x = league()
    for game in range(7):
        x.draw(game)
    played = Counter(p for pilots in x.games().values() for p in pilots)
    one_each = len(played) == 7 == len({*map(deck, played)})
    check("without --pilots there is one for each deck", one_each, played)
    check("games are shared evenly", set(played.values()) == {4}, played)
    code, text = x.draw(7, 8)
    check("seven pilots cannot play two games at once", code and "need 8 pilots" in text, text)
    code, text = x.draw(6)
    check("a game is drawn once", code and "already drawn" in text, text)
    check("a refused draw writes nothing", len(x.games()) == 7, x.games())

    same = [league().draw("--seed", 3, "--pilots", 16, 1, 2, 3, 4)[1] for _ in range(2)]
    check("the same seed gives the same draw", same[0] == same[1], same)
    code, text = league([f"pilot-{n}/kinnan" for n in range(8)]).draw(1)
    check("no deck twice at a table", code and "need 4 pilots" in text, text)
    code, text = league(["pilot-1/kinnan", "pilot-2/no-such-deck"]).draw(1)
    check("a pilot needs a deck that exists", code and "no such deck" in text, text)
    code, text = league(["opus/kinnan"]).draw(1)
    check("an ID does not tell the model", code and "is not pilot-NUMBER" in text, text)
    code, text = league(["pilot-1/kinnan", "pilot-1/yuriko"]).draw(1)
    check("an ID belongs to one pilot", code and "same ID twice" in text, text)
    code, text = league(["pilot-1/kinnan"]).draw("--pilots", 16, 1)
    check("--pilots does not replace the list", code and "already lists" in text, text)

    x = league()
    for args, numbers in (([], ["0"]), ([], ["1"]), ([9], ["9"]), ([], ["10"])):
        before = x.games() if numbers != ["0"] else {}
        code, text = x.draw(*args)
        check("a draw takes the next number", [*x.games()] == [*before, *numbers], text)
    x = league()
    x.draw("--pilots", 16, "--games", 2)
    x.draw("--games", 3)
    check("--games draws the next ones", [*x.games()] == ["0", "1", "2", "3", "4"], x.games())
    seats = [p for g in "234" for p in x.games()[g]]
    check("which are played at once", len(set(seats)) == 12, seats)
    for bad in (["first"], ["01"], ["-1"], ["--games", 0], ["--games", 2, 7]):
        code, text = x.draw(*bad)
        check(f"{bad} is refused", code and len(x.games()) == 5, text)

    x = league()
    (x.root / "league/tournaments").mkdir()
    entrants = "".join(
        f'{{ pilot = "pilot-9{i}", deck = "kinnan", model = "codex" }},' for i in range(4)
    )
    text = f"seed = 1\nrounds = 2\ncut = 0\nfirst_game = 2\nentrants = [{entrants}]\n"
    (x.root / "league/tournaments/cup.toml").write_text(text)
    x.draw("--pilots", 16, "--games", 2)
    x.draw()
    check(
        "a tournament that has not begun reserves nothing",
        [*x.games()] == ["0", "1", "2"],
        x.games(),
    )
    # Its first game is now seated with its own pilots, so it may use 2 games at 9 tries each, from 2 to 19.
    seating = x.root / "league/seating.csv"
    rows = seating.read_text().splitlines()[:-1]
    pod = schedule(
        Tournament("cup", 1, 2, 0, [Entrant(f"pilot-9{i}/kinnan", "codex") for i in range(4)], 2)
    )[0]
    rows.append("2," + ",".join(f"pilot-9{e}/kinnan" for e in pod[0][0]) + ",")
    seating.write_text("\n".join(rows) + "\n")
    code, text = x.draw("--games", 2)
    check("a draw passes over the numbers of a tournament", [*x.games()][3:] == ["20", "21"], text)
    code, text = x.draw(19)
    check("and refuses one of them", code and "reserved for tournament cup" in text, text)

    x, y = league(), league()
    draws = [z.draw("--seed", 3, *number)[0] or z.games() for z, number in ((x, []), (y, [0]))]
    check("a seed gives the same draw without a number", draws[0] == draws[1], draws)
    (ident,), (other,) = x.ids(), y.ids()
    check("a league has an ID", re.fullmatch(r"\d{8}-\d{4}-[0-9a-f]{4}", ident), ident)
    age = time.time() - calendar.timegm(time.strptime(ident[:13], "%Y%m%d-%H%M"))
    check("with the time in UTC", 0 <= age < 300, (ident, age))
    check("the seed does not give the random part", ident[-4:] != other[-4:], (ident, other))
    x.draw()
    check("a league keeps its ID", x.ids() == [ident], x.ids())

print("PASS" if all(ok) else "FAIL", flush=True)
sys.exit(not all(ok))
