"""turns.py PORT [CLASSES] : a turn is one trip around the table, also with extra turns and after the player who went first is out. No agents are used."""

import re
import sys
import threading

from drv import *

port = int(sys.argv[1])
cls = sys.argv[2] if len(sys.argv) > 2 else CP
L = ["turn=8", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]  # P2 began
for i in range(4):
    L += [f"p{i}life={3 if i == 1 else 40}", f"p{i}library=" + ";".join(["Island"] * 20)]
    L += [f"p{i}hand=" + ("Time Warp;Time Warp;Lightning Bolt" if i == 0 else "")]
    L += [f"p{i}battlefield=" + ("Island;" * 5 + "Mountain" if i == 0 else "Island")]
st = f"/tmp/cedh-tests/turns{port}.state"
open(st, "w").write("\n".join(L) + "\n")
t = T(port, st, cls, opts=["-DmaxTurns=3"], quiet=True)
ok = []
prompts = []
end = {}


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-1500:], flush=True)


def answer(i, r):
    d = r.split("--- DECISION")[-1]
    if "You have priority" not in d:
        return ["p2"] if i == 0 and re.search(r"^  p2\b", d, re.MULTILINE) else passive(r)
    for card, target in (("Time Warp", "p1"), ("Lightning Bolt", "p2")):
        if i == 0 and (m := re.search(r"(#\d+\.\d+)  Cast " + card, d)):
            return [m[1], target, "ok"]
    return ["pass"]


def seat(i):
    r = t.wait(i)
    while r and "GAME OVER" not in r:
        prompts.append(r)
        r = t.act(i, *answer(i, r))
    end[i] = r


threads = [threading.Thread(target=seat, args=(i,), daemon=True) for i in range(4)]
for x in threads:
    x.start()
for x in threads:
    x.join(60)
log = t.game_log()
begun = re.findall(r"^TURN: (.*)", log, re.MULTILINE)
check(
    "the number goes up after each trip around the table",
    begun[-6:]
    == [
        "Turn 2, extra turn 1 (P1 RogThras)",
        "Turn 2, extra turn 2 (P1 RogThras)",
        "Turn 3 (P3 RogSi)",  # P2 went first and is out
        "Turn 3 (P4 Yuriko)",
        "Turn 3 (P1 RogThras)",
        "Turn 4 (P3 RogSi)",
    ],
    begun,
)
heads = {x for r in prompts for x in re.findall(r"^TURN \d+ - active: P\d", r, re.MULTILINE)}
check(
    "prompts show the same number",
    {"TURN 2 - active: P1", "TURN 3 - active: P1"}
    <= heads
    <= {f"TURN {n} - active: P{p}" for n, p in ((2, 1), (3, 3), (3, 4), (3, 1), (4, 3))},
    heads,
)
check(
    "a player who was not asked in between sees both extra turns",
    any(all(f"  Turn 2, extra turn {n} (P1 RogThras)\n" in r for n in (1, 2)) for r in prompts),
    prompts,
)
check("so does the result", "Draw by turn limit. Turn 4." in end.get(0, ""), end)
check(
    "no faults", not re.search("HARNESS|TIMED|ngine error", open(t.out + "/transcript.log").read())
)
print("PASS" if all(ok) else "FAIL", flush=True)
t.close()
os._exit(0 if all(ok) else 1)
