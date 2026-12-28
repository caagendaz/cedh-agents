"""fight.py PORT [CLASSES] : when one player answers another, everyone talks before anyone passes, and talk gives players who had passed a second chance. No agents are used."""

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
    ("Sol Ring;Night's Whisper;Divination;Counsel of the Soratami;Dispel", "Swamp;" + islands(12)),
    ("Counterspell;Counterspell", islands(5)),
    ("Opt", "Island"),
    ("Opt", "Island"),
]
L = ["turn=8", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]
for i, (hand, board) in enumerate(SEATS):
    L += [f"p{i}life=40", f"p{i}battlefield={board}", f"p{i}hand={hand}"]
    L += [f"p{i}library={islands(40)}"]
state = f"/tmp/cedh-tests/fight{port}.state"
open(state, "w").write("\n".join(L) + "\n")
t = T(port, state, cls, opts=["-DmaxTurns=2"])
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


def on_top(i, r):
    """Whose spell is on top of the stack, and which one it is."""
    if m := re.search(r"STACK \(top first\):\n\s+\S+ \[P(\d)\] ([^\n(]*)", r):
        stack[i] = (m[1], m[2].strip())
    elif "--- TABLE" in r.replace("--- TABLE TALK ---", ""):
        stack[i] = ("", "")
    return stack[i]


AGAIN = "so you can still act on it although you passed before"
stack = {i: ("", "") for i in range(4)}  # a prompt leaves the stack out if it has not changed


def answer(i, r, by, top):
    if "--- TABLE TALK ---" in r:
        if i == 3 and "with Counterspell. Everyone" in r and once("hello"):
            return ("say", "Good, that has to go.")
        return ("say", "nothing")
    d = last(r)
    if "You have priority" not in d:
        m = re.search(r"^  (s\d+) ", d, re.MULTILINE)
        return ("act", *([m[1]] if m else passive(r)))
    if i == 0 and "(moves to the next step)" in d:
        for name in ("Sol Ring", "Night's Whisper", "Divination", "Counsel of the Soratami"):
            if (k := castable(r, name)) and once(name):
                return ("act", k, "ok")
    if i == 0 and top == "Counterspell" and (k := castable(r, "Dispel")) and once("dispel"):
        return ("act", k)
    if i == 1 and by == "1":
        k = castable(r, "Counterspell")
        if top.startswith("Night's Whisper") and k and once("counter"):
            return ("act", k)
        if AGAIN in r and top.startswith("Divination") and once("no"):
            return ("say", "No, I keep it.")
        if AGAIN in r and top.startswith("Counsel") and k and once("counter 2"):
            return ("act", k)
        return ("act", "resolve")
    if i == 2 and top == "Sol Ring":
        return ("act", "nextturn")
    if i == 3 and top.startswith(("Divination", "Counsel")) and once("ask " + top):
        return ("say", "BlueFarm, please counter this.")
    return ("act", "pass")


def seat(i):
    r = t.wait(i)
    while r and "GAME OVER" not in r and len(seen[i]) < 100:
        if "Answer code:" not in r:
            r = t.wait(i)
            continue
        by, top = on_top(i, r)
        cmd, *a = answer(i, r, by, top)
        seen[i].append((top, r))
        r = t.act(i, *a) if cmd == "act" else t.call(i, "say", *a)


threads = [threading.Thread(target=seat, args=(i,), daemon=True) for i in range(4)]
for x in threads:
    x.start()
for x in threads:
    x.join(80)

log = open(t.out + "/transcript.log").read()
talks = [[r for _, r in seen[i] if "--- TABLE TALK ---" in r] for i in range(4)]
P = [[x for x in seen[i] if "You have priority" in last(x[1]) and x[0]] for i in range(4)]
ASKED = "Everyone is asked now, before anyone passes."
FIRST = "P2 has answered P1's Night's Whisper with Counterspell. " + ASKED
SECOND = "P1 has answered P2's Counterspell with Dispel. " + ASKED


def about(i, name):
    """The priority prompts of a player with this spell on top of the stack."""
    return [r for top, r in P[i] if top.startswith(name)]


for i in (0, 2, 3):
    check(
        f"P{i + 1} is asked to talk when P2 answers P1",
        sum(FIRST in r for r in talks[i]) == 1,
        talks,
    )
    check(
        f"P{i + 1} is not asked again when that is answered", not any(SECOND in r for r in talks[i])
    )
check("the player who answered is not", not any(FIRST in r for r in talks[1]), talks[1])
check("but is asked when they are answered", sum(SECOND in r for r in talks[1]) == 1, talks[1])
check("and hears what was said", any("that has to go" in r for _, r in seen[1]), seen[1])
a = log.index(FIRST)
check(
    "nobody gets priority before the talk is over",
    not re.search(r"P\d ASKED \(", log[a : log.index("conversation ends", a)]),
    log[a : a + 3000],
)
check("nextturn stays on for a player who says nothing", len(P[2]) == 1, P[2])
check(
    "a fight nobody talks about leaves no trace",
    SECOND[:40] not in open(t.out + "/talk.log").read(),
)

# P2 speaks about Divination in their second chance, so they get that decision back once.
for name, want in (("Divination", [False, True, True]), ("Counsel", [False, True])):
    x = about(1, name)
    check(
        f"{name}: a player who passed is asked again after talk, once",
        [AGAIN in r for r in x] == want,
        x,
    )
x = about(3, "Divination")
check("more talk about the same spell does not ask again", len(x) == 2 and AGAIN not in x[1], x)
check("Divination resolves", re.search(r"graveyard: [^\n]*Divination", log), log[-3000:])
check(
    "the second chance can be used",
    "Counter Counsel of the Soratami" in log,
    log[-3000:],
)
check("no faults", not re.search("HARNESS|TIMED|ngine error", log))
print(open(t.out + "/talk.log").read())
print("PASS" if all(ok) else "FAIL", flush=True)
t.close()
os._exit(0 if all(ok) else 1)
