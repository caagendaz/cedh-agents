"""fight.py PORT [CLASSES] : when one player answers another, everyone else is asked once, even with nothing to cast. No agents are used."""

import os
import re
import sys
import threading

from drv import *

port = int(sys.argv[1])
cls = sys.argv[2] if len(sys.argv) > 2 else CP


def islands(n):
    return ";".join(["Island"] * n)


SEATS = [  # hand and board
    ("Night's Whisper;Divination;Dispel", "Swamp;Swamp;Swamp;" + islands(4)),
    ("Counterspell;Counterspell", islands(5)),
    ("Grizzly Bears", "Forest"),
    ("Grizzly Bears", "Forest"),
]
L = ["turn=5", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]
for i, (hand, board) in enumerate(SEATS):
    L += [f"p{i}life=40", f"p{i}battlefield={board}", f"p{i}hand={hand}"]
    L += [f"p{i}library={islands(40)}"]
state = f"/tmp/cedh-tests/fight{port}.state"
open(state, "w").write("\n".join(L) + "\n")
t = T(port, state, cls, opts=["-DmaxTurns=5"])
ok = []
seen = {i: [] for i in range(4)}
did = set()


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-1500:], flush=True)


def once(k):
    return k not in did and not did.add(k)


def last(r):
    return r.split("--- DECISION")[-1]


def castable(r, name):
    m = re.search(r"^  (#\d+\.0)  Cast " + name, last(r), re.MULTILINE)
    return m and m[1]


def answer(i, r):
    d = last(r)
    if i == 0 and "(moves to the next step)" in d:
        if (k := castable(r, "Night's Whisper")) and once("Night's Whisper"):
            return [k, "ok"]
        if (k := castable(r, "Divination")) and once("Divination"):
            return [k, "ok", "hold"]
    # P1 counters the first spell, P0 answers that, and P1 lets the second one go.
    top = re.search(r"STACK \(top first\):\n\s+\S+ \[P(\d)\]", r)
    if i == 1 and top and top[1] == "0" and (k := castable(r, "Counterspell")) and once("counter"):
        return [k]
    if i == 0 and (k := castable(r, "Dispel")) and once("dispel"):
        return [k]
    if "You have priority" in d:
        return ["pass"]
    m = re.search(r"^  (s\d+) ", d, re.MULTILINE)
    return [m[1]] if m else passive(r)


def seat(i):
    r = t.wait(i)
    while r and "GAME OVER" not in r and len(seen[i]) < 100:
        if "STILL WAITING" in r or "not your decision" in r:
            r = t.wait(i)
            continue
        seen[i].append(r)
        r = t.act(i, *answer(i, r))


threads = [threading.Thread(target=seat, args=(i,), daemon=True) for i in range(4)]
for x in threads:
    x.start()
for x in threads:
    x.join(80)

# the prompts of each seat with something on the stack
P = [
    [
        r
        for r in seen[i]
        if "You have priority" in last(r) and "(moves to the next step)" not in last(r)
    ]
    for i in range(4)
]
WHY = "P1 has answered P0's Night's Whisper with Counterspell. You can talk to the table"


def on_stack(name, prompts):
    return [r for r in prompts if re.search(r"^   s\d+ \[P\d\] " + name, r, re.MULTILINE)]


for i in (2, 3):
    check(
        f"P{i}, with nothing to cast, is asked once in the whole fight and told why",
        len(P[i]) == 1 and WHY in P[i][0],
        P[i],
    )
check("so is the player whose spell was answered", sum(WHY in r for r in P[0]) == 1, P[0])
check(
    "each side is told about the other's answer, not about their own",
    not any(WHY in r for r in P[1])
    and any("P0 has answered P1's Counterspell with Dispel." in r for r in P[1]),
    P[1],
)
check(
    "an unanswered spell asks only those who can act",
    not on_stack("Divination", P[2] + P[3]) and on_stack("Divination", P[1]),
    P[2],
)
check("hold keeps priority even with nothing to cast", len(on_stack("Divination", P[0])) == 1, P[0])
log = open(t.out + "/transcript.log").read()
check("no faults", not re.search("HARNESS|TIMED|ngine error", log))
print("PASS" if all(ok) else "FAIL", flush=True)
t.close()
os._exit(0 if all(ok) else 1)
