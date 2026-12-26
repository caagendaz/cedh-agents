"""paying.py PORT [CLASSES] : checks paying by hand, hold with spells that ask something first, and the texts of the stack. No agents are used."""

import os
import re
import sys

from drv import *

port = int(sys.argv[1])
cls = sys.argv[2] if len(sys.argv) > 2 else CP
L = ["turn=8", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]
for i in range(4):
    L += [f"p{i}life=40", f"p{i}battlefield=Island", f"p{i}hand="]
    L += [f"p{i}library=" + ";".join(["Island"] * 20)]
L[5] = "p0battlefield=" + ";".join(
    [
        "Mana Confluence",
        "Mana Confluence",
        "Relic of Legends",
        "Serra Angel",
        "Isamaru, Hound of Konda",
    ]
    + ["Lotus Petal"] * 5
    + ["Tropical Island"]
    + ["Volcanic Island"] * 8
    + ["Merfolk of the Pearl Trident", "Coral Merfolk", "Botanical Sanctum", "Island"]
)
L[6] = "p0hand=Kiora's Follower;Mind Stone;Red Elemental Blast;Redirect;Clone;Trygon Predator"
st = f"/tmp/cedh-tests/paying{port}.state"
open(st, "w").write("\n".join(L) + "\n")
t = T(port, st, cls, opts=["-DmaxTurns=2"])
ok = []


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-2500:], flush=True)


def last(r):
    return r.split("--- DECISION")[-1]


def cast(r, name):
    return re.search(r"^  (#\d+\.\d+)  Cast " + name, last(r), re.MULTILINE)[1]


def free(r):
    """Goes on until the stack is empty and P0 can act."""
    while "GAME OVER" not in r and "(moves to the next step)" not in r:
        r = t.act(0, *passive(r))
    return r


def life():
    return re.search(r"RogThras \| life (\d+)", t.call(0, "table"))[1]


for i in (1, 2, 3):
    t.opp(i, passive)
r = free(t.wait(0))
board = t.call(0, "table")
confluence = re.findall(r"Mana Confluence(#\d+)", board)
petal = re.findall(r"Lotus Petal(#\d+)", board)
check("a text says untapped once", "Tap an untapped legendary" in r, r)

r = t.act(0, cast(r, "Kiora's Follower"), confluence[0])
check("naming a source agrees to the life", "Select Mana to Produce" in r and life() == "39", r)
check("the prompt names the letters", "Green (or g)" in r and "Blue (or u)" in r, r)
r = t.act(0, "r")
check("a color that is not offered is refused", "not a valid answer" in r, r)
r = t.act(0, "g", petal[0], "u")
check("a color after each source", "!!" not in r and "Kiora's Follower" in t.call(0, "table"), r)
r = free(r)

# Forge asks nothing here: the land can pay both colors, and it would make blue, the first of them.
# The g is the land's color, so the green that floats is not spent with it.
sanctum = re.search(r"Botanical Sanctum(#\d+)", board)[1]
island = re.search(r"(?<!Tropical )(?<!Volcanic )Island(#\d+)", board)[1]
r = t.act(0, petal[2], "g", "hold")
r = t.act(0, cast(r, "Trygon Predator"), sanctum, "g", island)
check("a color after a source that Forge picks for", "!!" not in r and "picked {G}" in r, r)
left = "Pay Mana Cost: {1}" in last(r) and "Floating: 1G" in last(r)
check("that color is not also paid from the pool", left, r)
r = free(t.act(0, "g"))


def automatic(r):
    return re.findall(r"#\d+", re.search(r"ok = pay automatically using (.*)", r)[1])


r = t.act(0, cast(r, "Mind Stone"))
both = automatic(r)
r = t.act(0, both[0] + ".m0")
check("automatic payment lists only what is left to pay", automatic(r) == both[1:], r)
r = t.act(0, "cancel")

r = t.act(0, cast(r, "Mind Stone"), petal[1], "ok", "w", confluence[1], "b")
check("ok after a source still works", "!!" not in r and life() == "38", r)
r = free(r)
check("both were used for one spell", "Mind Stone" in t.call(0, "table"), r)

merfolk = {n: x for n, x in re.findall(r"(\w+ Merfolk|Merfolk of the \w+ \w+)(#\d+)", board)}
blast = cast(r, "Red Elemental Blast")
r = t.act(0, blast, "ok", "hold")
check("hold outlives a refused answer", "Your hold still counts" in r, r)
for _ in range(6):
    if "You have priority" in r:
        break
    d = last(r)
    if "Choose a mode" in d:
        mode = re.search(r"(\d+): [^\n]*Destroy", d)
        r = t.act(0, mode[1] if mode else "none")
    elif "Select target" in d:
        r = t.act(0, merfolk["Coral Merfolk"])
    else:
        r = t.act(0, "ok")
stack = re.search(r"STACK[^\n]*\n([^\n]*)", r)
check("P0 still holds priority", stack and "Coral Merfolk" in stack[1], r)

r = t.act(0, cast(r, "Redirect"))
for _ in range(8):
    d = last(r)
    if "You have priority" in d and "Redirect" not in re.search(r"STACK[\s\S]*", r)[0][:200]:
        break
    if "Select target blue" in d:
        r = t.act(0, merfolk["Merfolk of the Pearl Trident"])
    elif "Do you want to change" in d:
        r = t.act(0, "ok")
    elif "You have priority" in d:
        r = t.act(0, "pass")
    else:
        r = t.act(0, *passive(r))
stack = re.search(r"STACK[^\n]*\n([^\n]*)", r)
check("the stack shows the new target", stack and "Pearl Trident" in stack[1], r)
r = free(r)

r = t.act(0, cast(r, "Clone"), "ok")
for _ in range(8):
    d = last(r)
    if "(moves to the next step)" in d:
        break
    m = re.search(r"(\d+): Serra Angel|(#\d+) Serra Angel", d)
    if m:
        r = t.act(0, m[1] or m[2])
    else:
        r = t.act(0, *(["ok"] if "Yes" in d else passive(r)))
log = open(t.out + "/transcript.log").read()
check("a copy is told as such", "Serra Angel entered as a copy." in log, log)
check("not as Forge words it", "You may have Serra Angel enter" not in log)
t.close()
print("PASS" if all(ok) else "FAIL", flush=True)
os._exit(0 if all(ok) else 1)
