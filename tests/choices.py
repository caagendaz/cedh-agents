"""choices.py PORT [CLASSES] : checks that "ok" and "no" never pick a card the player did not name. No agents are used."""

import sys, re, threading
from drv import *

port = int(sys.argv[1])
cls = sys.argv[2] if len(sys.argv) > 2 else CP
INIT = "Glory-Bound Initiate"  # may be exerted as it attacks
L = ["turn=5", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]
for i in range(4):
    L += [f"p{i}life=40", f"p{i}battlefield=Island", f"p{i}hand="]
    # P0 has two cards left, so Adventurous Impulse offers a choice of up to one from exactly two.
    L += [
        f"p{i}library="
        + ("Birds of Paradise;Elvish Mystic" if i == 0 else ";".join(["Island"] * 20))
    ]
L[5] = f"p0battlefield=Forest;{INIT};{INIT};{INIT}"
L[6] = "p0hand=Adventurous Impulse"
st = f"/tmp/cedh-tests/choices{port}.state"
open(st, "w").write("\n".join(L) + "\n")
t = T(port, st, cls, opts=["-DmaxTurns=6"])
ok = []


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-1500:], flush=True)


for i in (1, 2, 3):
    t.opp(i, passive)
r = t.wait(0)
cast = attacked = False
picks, exerts = ["no", "ok", "none"], ["ok", "0,2"]
refused = []
for _ in range(60):
    if not r or "GAME OVER" in r:
        break
    d = r.split("--- DECISION")[-1]
    m = re.search(r"(#\d+\.\d+)  Cast Adventurous Impulse", d)
    if "You have priority" in d:
        a = [m[1]] if m and not cast else ["pass"]
        cast = cast or bool(m)
    elif "into hand" in d and picks or "Exert Attackers" in d and exerts:
        a = [(picks if "into hand" in d else exerts).pop(0)]
    elif "declare" in d and not attacked:
        attacked = True
        a = re.findall(r"(#\d+) declare", d) + ["ok"]
    else:
        a = passive(r)
    if "Exert Attackers" in d and a == ["ok"]:
        check("the exert prompt does not offer ok", "ok =" not in d and "ORDER" not in d, d)
    r = t.act(0, *a)
    if a in (["no"], ["ok"]) and ("into hand" in d or "Exert Attackers" in d):
        check(f"'{a[0]}' refused", "needs numbers" in r and d.split("\n")[1] in r, r)
    if a == ["none"]:
        check("none takes no card", "hand 0" in t.call(0, "table"), t.call(0, "table"))
# An exerted Glory-Bound Initiate deals 4 with lifelink, the other one 3.
log = open(t.out + "/transcript.log").read()
check("exactly two are exerted", "RogThras | life 48" in log and "BlueFarm | life 29" in log, log)
check("every question was asked", not picks and not exerts, (picks, exerts))
t.close()
passed = bool(ok) and all(ok)
print("PASS" if passed else "FAIL", flush=True)
os._exit(0 if passed else 1)
