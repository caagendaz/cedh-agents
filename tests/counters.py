"""counters.py PORT [CLASSES] : checks costs that remove counters from among several creatures. No agents are used."""

import os
import re
import sys

from drv import *

port = int(sys.argv[1])
cls = sys.argv[2] if len(sys.argv) > 2 else CP
L = ["turn=8", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]
for i in range(4):
    L += [f"p{i}life=40", f"p{i}battlefield=Grizzly Bears|Counters:P1P1=5", f"p{i}hand="]
    L += [f"p{i}library=" + ";".join(["Island"] * 20)]
L[5] = "p0battlefield=" + ";".join(
    [
        "Tayam, Luminous Enigma",
        "Retribution of the Ancients",
        "Runeclaw Bear|Counters:VIGILANCE=1",
        "Balduvian Bears|Counters:P1P1=2,VIGILANCE=1",
        "Forest Bear",
    ]
    + ["Swamp"] * 7
)
st = f"/tmp/cedh-tests/counters{port}.state"
open(st, "w").write("\n".join(L) + "\n")
t = T(port, st, cls, opts=["-DmaxTurns=2"])
ok = []


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-2500:], flush=True)


def last(r):
    return r.split("--- DECISION")[-1]


def listed(r):
    return re.findall(r"^  (#\d+) ", last(r), re.MULTILINE)


def kind(r, name):
    """The number of this kind of counter in the question, or an answer that is refused."""
    m = re.search(rf"(\d+): {name}", last(r))
    return m[1] if m else "missing"


def counters():
    """The counters on Runeclaw Bear and on Balduvian Bears."""
    b = t.call(0, "table")
    return [
        re.search(rf"{n}#\d+ \d/\d(\[.*?\])?", b)[1] for n in ("Runeclaw Bear", "Balduvian Bears")
    ]


for i in (1, 2, 3):
    t.opp(i, passive)
r = t.wait(0)
while "GAME OVER" not in r and "(moves to the next step)" not in r:
    r = t.act(0, *passive(r))
c = ids(t.call(0, "table"))
tayam, one, three = c["Tayam, Luminous Enigma"], c["Runeclaw Bear"], c["Balduvian Bears"]
before = counters()

r = t.act(0, tayam + ".0", "ok")
check("lists your creatures with counters, no others", listed(r) == [one, three], r)
r = t.act(0, "ok")
check("ok picks no creature", "'ok' is not available" in r and "remove 3 counter" in r, r)
r = t.act(0, one)
check("one counter is chosen", "remove 2 counter" in r and listed(r) == [three], r)
r = t.act(0, one)
check("a creature without another counter is refused", f"{one} is not one of" in r, r)
r = t.act(0, three)
r = t.act(0, kind(r, "P1P1"))
check("a second creature adds to the first", "remove 1 counter" in r and listed(r) == [three], r)
check("the choices are the player's own", "pre-selected" not in r, r)
r = t.act(0, "no")
check("no takes the ability back", "was not activated" in r and counters() == before, r)

r = t.act(0, tayam + ".0", "ok", one, three)
r = t.act(0, kind(r, "VIGILANCE"), three)
check("the last kind left needs no question", "milled" in r, r)
check("exactly the named counters are gone", counters() == [None, "[1 +1/+1]"], counters())
r = t.act(0, "0")
check("the ability resolves", "You have priority" in r and "library 17" in t.call(0, "table"), r)

# Forge would still take a counter from a creature when X is 0.
r = t.act(0, c["Retribution of the Ancients"] + ".0", "0", c["Forest Bear"], "ok")
check("X = 0 lists no creature", "remove 0 +1/+1 counter" in r and not listed(r), r)
r = t.act(0, three)
check("X = 0 refuses a creature", f"{three} is not one of" in r, r)
r = t.act(0, "ok")
check("ok then pays nothing", "gets +0/+0" in r and counters()[1] == "[1 +1/+1]", r)
t.close()
print("PASS" if all(ok) else "FAIL", flush=True)
os._exit(0 if all(ok) else 1)
