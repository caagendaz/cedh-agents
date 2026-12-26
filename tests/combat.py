"""combat.py PORT [CLASSES] : checks how combat damage is assigned when several creatures block. No agents are used."""

import re
import sys

from drv import *

port = int(sys.argv[1])
cls = sys.argv[2] if len(sys.argv) > 2 else CP
# 10/10 without trample, 2/3 with deathtouch, 6/6 with trample; two 2/2 creatures block each of them
ATT = ["Gigantosaurus", "Gifted Aetherborn", "Colossal Dreadmaw"]
L = ["turn=5", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]
for i in range(4):
    b = ATT if i == 0 else ["Grizzly Bears"] * 6 if i == 1 else ["Island"]
    L += [f"p{i}life=40", f"p{i}battlefield=" + ";".join(b), f"p{i}hand="]
    L += [f"p{i}library=" + ";".join(["Island"] * 20)]
st = f"/tmp/cedh-tests/combat{port}.state"
open(st, "w").write("\n".join(L) + "\n")
t = T(port, st, cls, opts=["-DmaxTurns=2"])
ok, asked = [], []


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-2500:], flush=True)


def p1(r):
    d = r.split("--- DECISION")[-1]
    if "block" in d.lower() and "You have priority" not in d and not asked:
        asked.append(d)
        att = {n: re.search(r"(#\d+)[^\n]*" + n, d) for n in ATT}
        bears = re.findall(r"(#\d+)[^\n]*Grizzly Bears", d)
        if all(att.values()) and len(bears) == 6:
            a = [x for k, n in enumerate(ATT) for x in (att[n][1], bears[2 * k], bears[2 * k + 1])]
            return a + ["ok"]
        return ["ok"]
    return passive(r)


for i in (1, 2, 3):
    t.opp(i, p1 if i == 1 else passive)
r = t.wait(0)
attacked = False
for _ in range(40):
    if not r or "GAME OVER" in r:
        break
    d = r.split("--- DECISION")[-1]
    if "declare" in d and not attacked:
        attacked = True
        a = ["p1"] + re.findall(r"(#\d+) declare", d) + ["ok"]
    elif "combat damage among" in d:
        a = ["1" if "Gigantosaurus #" in d.split("deals")[0] else "0"]
    elif "Damage to" in d:
        a = ["8"]
    else:
        a = passive(r)
    if os.environ.get("V"):
        print(d[:1500], ">>>", a)
    r = t.act(0, *a)
log = open(t.out + "/transcript.log").read()
if os.environ.get("V"):
    print(*asked)
t.close()
check(
    "P1 blocked every attacker with two creatures", asked and log.count("Grizzly Bears") > 6, asked
)
life = re.findall(r"BlueFarm \| life (-?\d+)", log)
check("only the trampler's 2 extra damage reaches P1", life and life[-1] == "38", life)
end = open(t.out + "/game.log").read()
dmg = lambda n: re.findall(n + r" \(\d+\) deals (\d+) damage[^\n]* to Grizzly", end)
check("damage divided by the player", dmg("Gigantosaurus") == ["8", "2"], end)
check("deathtouch gives 1 to each", dmg("Gifted Aetherborn") == ["1", "1"], end)
check("trample gives lethal to each first", dmg("Colossal Dreadmaw") == ["2", "2"], end)
print("PASS" if all(ok) else "FAIL", flush=True)
os._exit(0 if all(ok) else 1)
