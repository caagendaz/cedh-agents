"""sequence.py PORT [CLASSES] : several answers at once do what the player wrote, and the table says when it goes on without asking. No agents are used."""

import re
import sys

from drv import *

port = int(sys.argv[1])
cls = sys.argv[2] if len(sys.argv) > 2 else CP
# Giant Growth is castable all the time, so P0 could always answer its own spells.
HAND = "Young Wolf;Birds of Paradise;Giant Growth;Opt;Opt;Counterspell;Counterspell;Ethersworn Canonist;Runeclaw Bear;Runeclaw Bear"
BOARD = ";".join(["Forest"] * 6 + ["Island"] * 8 + ["Plains"] * 2 + ["Grizzly Bears"])
L = ["turn=5", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]
for i in range(4):
    L += [f"p{i}life=40", f"p{i}battlefield=" + (BOARD if i == 0 else "Island")]
    L += [f"p{i}hand=" + (HAND if i == 0 else "")]
    L += [f"p{i}library=" + ";".join(["Evermind"] * 40)]  # a card that nobody can cast from hand
st = f"/tmp/cedh-tests/sequence{port}.state"
open(st, "w").write("\n".join(L) + "\n")
t = T(port, st, cls, opts=["-DmaxTurns=3"])
ok = []


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-2500:], flush=True)


def prompt(r):
    return r.split("--- DECISION")[-1]


def until(r, *want):
    for _ in range(40):
        if any(w in prompt(r) for w in want) or "GAME OVER" in r:
            break
        r = t.act(0, *passive(r))
    return r


def cast(r, name):
    return re.search(rf"^  (#\d+\.0)  Cast {name}", prompt(r), re.MULTILINE)[1]


def targets(r):
    return re.findall(r"^  (s\d+) Opt", prompt(r), re.MULTILINE)


for i in (1, 2, 3):
    t.opp(i, passive)
MAIN = "(moves to the next step)"
r = until(t.wait(0), "Cast Young Wolf")

r = t.act(0, cast(r, "Young Wolf"), "ok", cast(r, "Birds of Paradise"), "ok")
board = t.call(0, "table")
check(
    "the second creature waits for the first one, also with an instant in hand",
    "Birds of Paradise#" in board and "not an available action" not in r,
    r,
)

r = until(r, MAIN)
r = t.act(0, cast(r, "Opt"), "ok", "hold")
r = t.act(0, cast(r, "Counterspell"), "ok", "ok", "hold")
check(
    "ok takes the only target there is",
    "[P0] Counterspell" in r and "!!" not in r,
    r,
)
r = until(r, MAIN)
r = t.act(0, cast(r, "Opt"), "ok", "hold")
growth = cast(r, "Giant Growth")
bears = ids(t.call(0, "table"))["Grizzly Bears"]
r = t.act(0, growth, bears, "ok", "hold")
r = t.act(0, cast(r, "Counterspell"), "ok", "ok")
check(
    "inside a sequence, ok does not take one of several targets that the player did not name",
    "has not been named by you" in r and "Select" in prompt(r),
    r,
)
if named := targets(r):
    r = t.act(0, named[0], "ok")
    r = until(r, MAIN)
    board = t.call(0, "table")
    check("and the named one is taken", "Grizzly Bears#" in board and " 5/5" in board, board)

r = t.act(0, cast(r, "Ethersworn Canonist"), "ok")
for _ in range(40):  # nothing is left to cast in turn 2, so this goes on to turn 3
    if "Cast Runeclaw Bear {cost" in prompt(r) and MAIN in prompt(r):
        break
    r = t.act(0, *passive(r))
r = t.act(0, cast(r, "Runeclaw Bear"), "ok")
check(
    "a player hears that the rest of the main phase was passed, and which card forbids the rest",
    "declare" in prompt(r)
    and "main phase went on" in r
    and "Ethersworn Canonist" in r.split("main phase went on")[-1].split("\n")[0],
    r,
)
log = open(t.out + "/transcript.log").read()
check("no faults", not re.search("HARNESS|CHECK FAILED|TIMED|ngine error", log))
t.close()
print("PASS" if all(ok) else "FAIL", flush=True)
os._exit(0 if all(ok) else 1)
