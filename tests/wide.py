"""wide.py PORT [CLASSES] : checks that a board of hundreds of identical creatures still fits in a prompt. No agents are used.

An agent does not show its model a tool result of 100 KB, so a pilot whose prompt lists a thousand tokens one by one
cannot read its answer code."""

import re
import sys

from drv import *

port = int(sys.argv[1])
cls = sys.argv[2] if len(sys.argv) > 2 else CP
MANY = 300
L = ["turn=5", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]
for i in range(4):
    b = ["Grizzly Bears"] * MANY + ["Forest"] * 7 if i == 0 else ["Grizzly Bears"] * 6 + ["Island"]
    L += [
        f"p{i}life=40",
        f"p{i}battlefield=" + ";".join(b),
        f"p{i}hand=" + ("Beast Within" if i == 0 else ""),
    ]
    L += [f"p{i}library=" + ";".join(["Island"] * 20)]
st = f"/tmp/cedh-tests/wide{port}.state"
open(st, "w").write("\n".join(L) + "\n")
t = T(port, st, cls, opts=["-DmaxTurns=2"])
ok, seen = [], {}


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-2500:], flush=True)


def defender(r):
    d = r.split("--- DECISION")[-1]
    if "block" in d.lower() and "You have priority" not in d and "blocks" not in seen:
        seen["blocks"] = r
        return ["ok"]
    return passive(r)


for i in (1, 2, 3):
    t.opp(i, defender if i == 1 else passive)
r = t.wait(0)
for _ in range(40):
    if not r or "GAME OVER" in r:
        break
    d = r.split("--- DECISION")[-1]
    if "Cast Beast Within" in d and "target" not in seen:
        seen["first"] = r
        r = t.act(0, re.search(r"(#\d+\.\d+)  Cast Beast Within", d)[1])
        seen["target"] = r
        r = t.act(0, "cancel")
        continue
    if "declare" in d and "attack" not in seen:
        seen["attack"] = r
        line = next(x for x in d.splitlines() if " declare Grizzly Bears as attacker" in x)
        codes = re.findall(r"#\d+", line)
        seen["codes"] = codes
        r = t.act(0, "p1", *codes, "ok")
        continue
    r = t.act(0, *passive(r))
first, attack = seen.get("first", ""), seen.get("attack", "")
check("a prompt with 300 identical creatures is short", 0 < len(first) < 12000, len(first))
check("so is the one that declares the attack", 0 < len(attack) < 12000, len(attack))
board = next((x for x in first.splitlines() if x.startswith("   board: ")), "")
check(
    "the table counts them, and names a few",
    re.fullmatch(
        rf"   board: Grizzly Bears#\d+ 2/2  \(x{MANY} identical; others: (#\d+,){{5}}\.\.\.\)",
        board,
    ),
    board,
)
check(
    "seven identical lands are one entry too",
    re.search(r"   lands: Forest#\d+  \(x7 identical; others: (#\d+,){5}\.\.\.\)\n", first),
    first[:1500],
)
check(
    "six identical creatures are still named one by one",
    first.count("Grizzly Bears#") == 1 + 3 * 6 and "(x6 identical" not in first,
    first[:3000],
)
codes = seen.get("codes", [])
check("the choices keep every code, so each creature can be named", len(set(codes)) == MANY, codes)
target = seen.get("target", "").split("--- DECISION")[-1]
check("a prompt that picks a target among them is short", 0 < len(target) < 12000, len(target))
# 300 and 18 creatures and 10 lands
named = set(re.findall(r"#\d+", target))
check(
    "it keeps every code too", codes and set(codes) < named and len(named) == MANY + 28, len(named)
)
t.close()
blocks = seen.get("blocks", "")
check("the attack was declared with those codes", blocks, r[-2500:])
check("the defender's prompt is short", 0 < len(blocks) < 12000, len(blocks))
combat = next((x for x in blocks.splitlines() if x.startswith("COMBAT: ")), "")
check(
    "combat counts the attackers of one player",
    re.fullmatch(
        rf"COMBAT: Grizzly Bears#\d+ 2/2\[T\] -> P1 BlueFarm  \(x{MANY} identical; others: [#\d,]+\.\.\.\); ",
        combat,
    ),
    combat[:600],
)
# P0 has nothing to do in this combat, so the table does not ask it again. The others hear of it in their next prompt.
after = next((x[2] for x in t.log if "didn't block" in x[2]), "")
check(
    "the log counts the lines that differ only by a card's number",
    re.search(rf"P1 BlueFarm didn't block Grizzly Bears\. \(x{MANY}\)", after),
    after[:3000],
)
check("so the next prompt of the others is short", 0 < len(after) < 12000, len(after))
print("PASS" if ok and all(ok) else "FAIL", flush=True)
sys.exit(not (ok and all(ok)))
