"""copies.py PORT [CLASSES] : a copy keeps the target of the original unless its player picks another. No agents are used."""

import re
import sys
import threading

from drv import *

port = int(sys.argv[1])
cls = sys.argv[2] if len(sys.argv) > 2 else CP
L = ["turn=5", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]
SEATS = [  # hand, lands
    ("Divination;Opt", 12),
    ("Flusterstorm;Flusterstorm;Brain Freeze", 5),
    ("", 1),
    ("", 1),
]
for i, (hand, lands) in enumerate(SEATS):
    L += [f"p{i}life=40", f"p{i}hand={hand}", f"p{i}battlefield=" + ";".join(["Island"] * lands)]
    L += [f"p{i}library=" + ";".join(["Island"] * 40)]
st = f"/tmp/cedh-tests/copies{port}.state"
open(st, "w").write("\n".join(L) + "\n")
t = T(port, st, cls, opts=["-DmaxTurns=2"])
ok = []
asked = []  # what P1 was asked about each copy
did = set()


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-2500:], flush=True)


def once(k):
    return k not in did and not did.add(k)


def castable(d, name):
    m = re.search(r"^  (#\d+\.0)  Cast " + name, d, re.MULTILINE)
    return m and m[1]


def p0(r, d):
    if "You have priority" in d and "(moves to the next step)" in d:
        for name in ("Divination", "Opt"):
            if (k := castable(d, name)) and once(name):
                return [k, "ok"]
    return ["pass"] if "You have priority" in d else passive(r)


def p1(r, d):
    if "ok = keep the target this copy has now" in d:
        asked.append(d)
        if len(asked) == 2:  # the second Flusterstorm: point its first copy at the original
            return [re.search(r"^  (s\d+) Flusterstorm", d, re.MULTILINE)[1]]
        return ["ok"] if len(asked) == 1 else ["ok+"]
    if "Select target instant or sorcery" in d:
        return [re.search(r"^  (s\d+) (?:Divination|Opt)", d, re.MULTILINE)[1]]
    if re.search(r"^  p2 ", d, re.MULTILINE):
        return ["p2"]
    if "You have priority" not in d:
        return passive(r)
    for name in ("Divination", "Opt"):
        on_top = re.search(r"STACK \(top first\):\n\s+\S+ \[P0\] " + name, r)
        if on_top and (k := castable(d, "Flusterstorm")) and once("answer " + name):
            return [k]
    if "End step" in r and (k := castable(d, "Brain Freeze")) and once("freeze"):
        return [k]
    return ["pass"]


def seat(i):
    r = t.wait(i)
    while r and "GAME OVER" not in r:
        if "Answer code:" not in r:
            r = t.wait(i)
        elif "--- TABLE TALK ---" in r:
            r = t.call(i, "say", "nothing")
        else:
            d = r.split("--- DECISION")[-1]
            r = t.act(i, *(p0(r, d) if i == 0 else p1(r, d) if i == 1 else passive(r)))


threads = [threading.Thread(target=seat, args=(i,), daemon=True) for i in range(4)]
for x in threads:
    x.start()
for x in threads:
    x.join(60)
log = open(t.out + "/transcript.log").read()

check(
    "the prompt names the target of the original",
    asked and re.search(r"copy has now: s\d+ Divination\n", asked[0]),
    asked[:1],
)
check("it does not suggest another", asked and "pre-selected" not in asked[0], asked[:1])
check("ok keeps the target", "Flusterstorm (copy) - Counter Divination" in log, log)
check(
    "naming another target changes it",
    re.search(r"Flusterstorm \(copy\) - Counter Flusterstorm", log),
    log,
)
check("ok+ keeps the target of the others", "Flusterstorm (copy) - Counter Opt" in log, log)
check(
    "the prompt names a player as target",
    any("copy has now: p2 P2 RogSi\n" in d for d in asked),
    asked[-1:],
)
check("all of Brain Freeze hits P2", re.search(r"RogSi \| [^\n]*library 25\b", log), log)
check("no faults", not re.search("HARNESS|TIMED|ngine error|CHECK FAILED", log))
print("PASS" if all(ok) else "FAIL", flush=True)
t.close()
os._exit(0 if all(ok) else 1)
