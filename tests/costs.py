"""costs.py PORT [CLASSES] : checks that the prompt names the card that forbids a way to pay. No agents are used."""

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
        "Polluted Delta",
        "Flooded Strand|Tapped",
        "Lotus Petal",
        "Mana Confluence",
        "Viscera Seer",
        "Mountain",
    ]
    + ["Swamp"]
    + ["Island"] * 5
)
L[4] = "p0life=3"  # too little for Snuff Out
L[6] = "p0hand=Force of Will;Snuff Out;Ponder;Fireblast"
L[9] = "p1battlefield=Yasharn, Implacable Earth"
L[13] = "p2battlefield=Angel of Jubilation"  # forbids most of the same costs
st = f"/tmp/cedh-tests/costs{port}.state"
open(st, "w").write("\n".join(L) + "\n")
t = T(port, st, cls, opts=["-DmaxTurns=2"])
ok = []
YASHARN = "Yasharn, Implacable Earth"


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-2500:], flush=True)


def free(r):
    """Goes on until the stack is empty and P0 can act."""
    while "GAME OVER" not in r and "(moves to the next step)" not in r:
        r = t.act(0, *passive(r))
    return r


def forbidden(r):
    """The cards on the line of forbidden actions, with their codes and what forbids them."""
    line = re.search(r"You cannot cast or activate these now.*?: (.*)", r)
    return dict(re.findall(r"#\d+(\.\w+ [^;]+) \((.*?)\)", line[1])) if line else {}


for i in (1, 2, 3):
    t.opp(i, passive)
r = free(t.wait(0))
c = ids(t.call(0, "table"))
force = c["Force of Will"]
check(
    "each option that a card forbids is listed, no other",
    forbidden(r)
    == {
        ".1 Force of Will": YASHARN,
        ".0 Polluted Delta": YASHARN,
        ".m0 Lotus Petal": YASHARN,
        ".m0 Mana Confluence": YASHARN,
        ".0 Viscera Seer": YASHARN,
    },
    r,
)
check("the full cost keeps its code", f"{force}.0 Force of Will {{{{3}}{{U}}{{U}}}}" in r, r)
r = t.act(0, force)
check(
    "the number alone means the option that is left",
    "Force of Will was not cast" in r and f"{YASHARN} forbids it" not in r,  # it has no target
    r,
)
r = t.act(0, force + ".1")
check("choosing a forbidden option names the card", f"{YASHARN} forbids it" in r, r)
r = free(t.act(0, c["Ponder"], "ok"))
check("without a blue card to exile it is not listed", ".1 Force of Will" not in forbidden(r), r)
check("the others still are", ".0 Polluted Delta" in forbidden(r), r)
t.close()
print("PASS" if all(ok) else "FAIL", flush=True)
os._exit(0 if all(ok) else 1)
