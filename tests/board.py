"""board.py PORT [CLASSES] : prompts show only the lines of the table that changed, and still tell a player all of it. No agents are used."""

import random
import re
import sys

import bot
from drv import *

port = int(sys.argv[1])
cls = sys.argv[2] if len(sys.argv) > 2 else CP
random.seed(3)
HAND = "Lotus Petal;Timetwister;Polluted Delta;Grizzly Bears;Opt;Sol Ring;Llanowar Elves"
BOARD = ";".join(["Island", "Forest", "Swamp"] * 3 + ["Runeclaw Bear", "Soul Warden"])
L = ["turn=5", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]
for i in range(4):
    L += [f"p{i}life=40", f"p{i}hand={HAND}", f"p{i}battlefield={BOARD}"]
    L += [f"p{i}graveyard=Island;Opt", f"p{i}library=" + ";".join([HAND] * 6)]
state = f"/tmp/cedh-tests/board{port}.state"
open(state, "w").write("\n".join(L) + "\n")
ok = []
known = [
    {} for _ in range(4)
]  # what each player has read: the lines about each player and the rest
seen = {"full": 0, "changes": 0, "none": 0, "shown": 0, "whole": 0}
wrong, late = [], []
wholes = [set() for _ in range(4)]  # the turns in which each player has read the whole table
new = [False] * 4  # whether a player has read something about the table since their last answer


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-2500:], flush=True)


def lines(text):
    """The table by what each line is about: (P1, graveyard), (P1, ) for the player, (TURN, ) and so on."""
    found, who = {}, ""
    for line in text.splitlines():
        if line.startswith("   "):
            found[who, line.split(":")[0].strip() if who[0] == "P" else line] = line
        elif line:
            who = re.split("[ :]", line)[0]
            found[who, ""] = line
    return found


def read(i, r):
    """Brings what player i knows up to date with a reply. One reply can show the table more than once."""
    for some, text in re.findall(
        r"^--- TABLE( \(changed lines only\))? ---\n(.*?)(?=^(?:CARD TEXT|SINCE|NOTE|!!|---)|\Z)",
        r,
        re.MULTILINE | re.DOTALL,
    ):
        new[i] = True
        if not some:
            known[i].clear()
            wholes[i].add(text.split(" - ")[1] + text.split(" - ")[0])
        seen["changes" if some else "full"] += 1
        seen["none"] += ": none\n" in text
        seen["shown"] += len(text)
        for k in [k for k in known[i] if k[0] == "STACK" or k[0] == "COMBAT" and "COMBAT:" in text]:
            del known[i][k]
        for key, line in lines(text).items():
            if line.endswith(": none"):
                known[i].pop(key, None)
            elif (
                key[1] or " | " in line or key[0][0] != "P"
            ):  # a name alone means that its line is as it was
                known[i][key] = line


class Reader(T):
    """Says nothing in table talk, but reads the table that such a question shows."""

    def call(s, i, cmd, *a, code=None):
        r = super().call(i, cmd, *a, code=code)
        if cmd != "table":
            read(i, r)
        return s.call(i, "say", "nothing") if "--- TABLE TALK ---" in r else r


def play(i):
    def answer(r):
        # The game can end, or talk can take the prompt away, before table is asked. Then the next prompt is compared.
        if new[i] and (whole := t.call(i, "table")).startswith("TURN"):
            new[i] = False
            seen["whole"] += len(whole)
            now = {k: v for k, v in lines(whole).items() if k[0] != "COMBAT"}
            if now != {k: v for k, v in known[i].items() if k[0] != "COMBAT"}:
                wrong.append((r, whole, known[i].copy()))
            turn = whole.split(" - ")[1] + whole.split(" - ")[0]
            if turn.startswith(f"active: P{i}") and turn not in wholes[i]:
                late.append(r)
        return [bot.choose(r)]

    return answer


t = Reader(port, state, cls, opts=["-DmaxTurns=4"])
for i in range(1, 4):
    t.opp(i, play(i))
r, mine = t.wait(0), play(0)
for _ in range(400):
    if not r or "GAME OVER" in r:
        break
    r = t.act(0, *mine(r)) if "Answer code:" in r else t.wait(0)
print(seen)
check("the game had whole tables, changes and zones that became empty", all(seen.values()), seen)
check("what a player has read is always the whole table", not wrong, wrong[:1])
check("a player's own turn begins with the whole table", not late, late[:1])
check("that takes much less than the whole table", seen["shown"] * 2 < seen["whole"], seen)
t.close()
print("PASS" if all(ok) else "FAIL")
sys.exit(not all(ok))
