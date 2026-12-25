"""deals.py PORT [CLASSES] : a deal is offered, answered, shown to the players in it and ended, and the table does not enforce it. No agents are used."""

import re
import sys
import threading

from drv import *

port = int(sys.argv[1])
cls = sys.argv[2] if len(sys.argv) > 2 else CP
L = ["turn=5", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]
for i in range(4):
    L += [f"p{i}life=40", f"p{i}hand=Opt", f"p{i}library=" + ";".join(["Island"] * 20)]
    L += [f"p{i}battlefield=Island;Island" + (";Grizzly Bears" if i == 0 else "")]
st = f"/tmp/cedh-tests/deals{port}.state"
open(st, "w").write("\n".join(L) + "\n")
t = T(port, st, cls, opts=["-DmaxTurns=7"])
ok = []
seen = {i: [] for i in range(4)}
said = {}
did = set()
FIRST, SECOND = "P0 does not attack P1", "P1 and P2 do not attack P0"


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-2000:], flush=True)


def once(k):
    return k not in did and not did.add(k)


REFUSED = [  # what P0 tries first, and why the table does not take it
    (("deal=p0", "x"), "to yourself"),
    (("deal=p7", "x"), "name the players"),
    (("deal=p1",), "needs its terms"),
    (("deal=p1", "until=4", "x"), "This is turn 5"),
    (("deal=p1", "until=99", "x"), "until turn 17 at most"),
    (("until=6", "x"), "belongs to a deal"),
]


def talk(i, r):
    if "say agree" in r and "deal" in r:
        if FIRST in r:
            return ("agree", "Fine.")
        return ("refuse",) if i == 2 else ("agree",)
    if i == 3 and "Open offer" in r and once("P3 votes"):
        said["other"] = t.call(3, "say", "agree")
    return ("nothing",)


def seat(i):
    r = t.wait(i)
    while r and "GAME OVER" not in r:
        if "Answer code:" not in r:
            r = t.wait(i)
            continue
        seen[i].append(r)
        d = r.split("--- DECISION")[-1]
        if "--- TABLE TALK ---" in r:
            r = t.call(i, "say", *talk(i, r))
        elif i == 0 and "You have priority" in d and "Cast Opt" in d and once("offers"):
            for words, _ in REFUSED:
                said[words] = t.call(0, "say", *words)
            r = t.call(0, "say", "deal=p1", "until=5", FIRST)
        elif i == 0 and "You have priority" in d and FIRST in d and once("second"):
            r = t.call(0, "say", "deal=p1,p2", SECOND)
        elif i == 0 and "declare Grizzly Bears" in d and once("attack"):
            r = t.act(0, "p1", re.search(r"(#\d+) declare", d)[1], "ok")
        else:
            r = t.act(i, *(["pass"] if "You have priority" in d else passive(r)))
    said["end", i] = r


threads = [threading.Thread(target=seat, args=(i,), daemon=True) for i in range(4)]
for x in threads:
    x.start()
for x in threads:
    x.join(60)
log = open(t.out + "/transcript.log").read()
talks = open(t.out + "/talk.log").read()


def last(r):
    return re.split("--- DECISION|--- TABLE TALK", r)[-1]


for words, why in REFUSED:
    check(f"say {' '.join(words)} is refused", why in said.get(words, ""), said.get(words))
check(
    "everyone hears the offer",
    f'P0 OFFERS P1 A DEAL until the end of turn 5: "{FIRST}". Only P1 decides.' in talks,
    talks,
)
offers = [[last(r) for r in seen[i] if "Open offer" in r and FIRST in last(r)] for i in range(4)]
check(
    "P1 is asked, and warned that nothing enforces it",
    offers[1] and "say agree" in offers[1][0] and "Nothing enforces a deal" in offers[1][0],
    offers[1],
)
check("the others are not asked to agree", offers[2] and "say agree" not in offers[2][0], offers[2])
check("and cannot", "only P1 can answer" in said.get("other", ""), said.get("other"))
check(
    "the deal is recorded",
    f'DEAL between P0, P1 until the end of turn 5: "{FIRST}".' in talks,
    talks,
)
MINE = "  Your deal with P{} until the end of turn 5, which any of you can break: "
prompts = [[last(r) for r in seen[i] if "--- DECISION" in r] for i in range(4)]
check(
    "P0 is reminded at priority and in the attack",
    {("You have priority" in d, "declare Grizzly" in d) for d in prompts[0] if MINE.format(1) in d}
    >= {(True, False), (False, True)},
    prompts[0],
)
check("P1 is reminded", any(MINE.format(0) in d for d in prompts[1]), prompts[1])
check("the others are not", not any("Your deal" in d for i in (2, 3) for d in prompts[i]))
check("the table lets P0 break it", re.search(r"BlueFarm \| life 38\b", log), log)
check(
    "everyone hears that it ended",
    f'DEAL ENDED between P0, P1: "{FIRST}".' in talks,
    talks,
)
after = [d for r in seen[1] if "TURN 6" in r for d in [last(r)]]
check("no reminder after that", after and not any("Your deal" in d for d in after), after)
check(
    "a deal with two players needs both",
    "until the end of turn 9" in talks
    and "NO DEAL: P0's offer of a deal to P1, P2 fails, because P2 did not agree" in talks
    and f'between P0, P1, P2 until the end of turn 9: "{SECOND}"' not in talks,
    talks,
)
end = [said.get(("end", i), "") for i in range(4)]
check(
    "GAME OVER lists the deals that were made",
    all(f'DEALS IN THIS GAME:\n  P0, P1, turns 5 to 5: "{FIRST}"\n' in r for r in end)
    and not any(SECOND in r.split("DEALS IN THIS GAME")[-1] for r in end),
    end[0],
)
check("no faults", not re.search("HARNESS|TIMED|ngine error|CHECK FAILED", log))
print(talks)
print("PASS" if all(ok) else "FAIL", flush=True)
t.close()
os._exit(0 if all(ok) else 1)
