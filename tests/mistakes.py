"""mistakes.py PORT [CLASSES] : checks answers that were not offered, players who do not answer in time, and a table that fails. No agents are used."""

import re
import shutil
import sys

from drv import *

port = int(sys.argv[1])
cls = sys.argv[2] if len(sys.argv) > 2 else CP
ok = []


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-2500:], flush=True)


def table(hand, creatures, opts=(), classes=cls):
    L = ["turn=5", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]
    for i in range(4):
        L += [
            f"p{i}life=40",
            f"p{i}battlefield=Swamp;Swamp;Swamp;Plains;" + creatures[min(i, len(creatures) - 1)],
            f"p{i}hand=" + (hand if i == 0 else ""),
            f"p{i}library=" + ";".join(["Island"] * 20),
        ]
    st = f"/tmp/cedh-tests/mistakes{port}.state"
    open(st, "w").write("\n".join(L) + "\n")
    return T(port, st, classes, opts=["-DmaxTurns=6", *opts])


def prompt(r):
    return r.split("--- DECISION")[-1]


def until(t, i, r, *want):
    """Answers side questions until a prompt contains one of the wanted texts."""
    for _ in range(30):
        if any(w in prompt(r) for w in want) or "GAME OVER" in r:
            break
        r = t.act(i, *passive(r))
    return r


def cast(r, n):
    return re.search(r"(#\d+\.\d+)  Cast " + n, r)[1]


def log(t):
    return open(t.out + "/transcript.log").read()


# Answers that were not offered
t = table("Swords to Plowshares;Barter in Blood", ["Grizzly Bears;Elvish Mystic;Wall of Omens"])
for i in (1, 2, 3):
    t.opp(i, passive)
r = until(t, 0, t.wait(0), "You have priority")
card = ids(t.call(0, "table"))
barter = cast(r, "Barter in Blood")
r = t.act(0, cast(r, "Swords to Plowshares"))
question = prompt(r).split("\n")[1]
check("a creature is asked for", "Swords to Plowshares" in question and "p1" not in prompt(r), r)
for a in ("p1", card["Swamp"], "s99"):
    r = t.act(0, a, "ok")
    check(
        f"{a[0]} that is not listed is refused, and the question stays",
        a + " is not one of the choices" in r and question in r,
        r,
    )
r = until(t, 0, t.act(0, "cancel"), "You have priority")
r = until(t, 0, t.act(0, barter, "ok"), "acrifice")
mine = [
    re.search(r"^  (#\d+) " + n, prompt(r), re.MULTILINE)[1] for n in ("Grizzly Bears", "Elvish")
]
r = t.act(0, mine[0])
check("a chosen card is shown", re.search(r"chosen so far[^\n]*Grizzly Bears", prompt(r)), r)
r = t.act(0, mine[0])
check("naming it again takes it back", "!!" not in r and "chosen so far" not in prompt(r), r)
t.close()

t = table("", ["Grizzly Bears;Wall of Omens"])
for i in (1, 2, 3):
    t.opp(i, passive)
r = until(t, 0, t.wait(0), "declare")
card = ids(t.call(0, "table"))
wall = re.findall(r"Wall of Omens[^#\n]*#(\d+)", t.call(0, "table"))
bear = re.search(r"(#\d+) declare Grizzly", r)[1]
r = t.act(0, card["Swamp"])
check("a land cannot attack", "is not one of the choices" in r and "declare" in prompt(r), r)
r = t.act(0, "#" + wall[0], "ok")
check(
    "a creature that cannot attack is refused with the reason, and the rest is dropped",
    "was not accepted" in r and "declare" in prompt(r) and "defender" in prompt(r).lower(),
    r,
)
r = t.act(0, "p2", bear)
check("an attacker is declared", "declare Grizzly" not in prompt(r) and "!!" not in r, r)
r = t.act(0, bear)
check("and taken back", "declare Grizzly" in prompt(r) and "!!" not in r, r)
t.close()

# A player who does not answer: the default has to be legal, or the game never goes on.
t = table(
    "Barter in Blood;Sol Ring",  # with a card left, P0 is asked again afterwards
    ["Swamp;Swamp;Swamp", "Grizzly Bears;Elvish Mystic;Wall of Omens"],
    ["-DseatTimeoutMs=4000"],
)
silent = []


def p1(r):
    if "acrifice" in prompt(r):
        silent.append(r)
        time.sleep(11)  # longer than two time-outs
        return ["ok"]
    return passive(r)


for i in (1, 2, 3):
    t.opp(i, p1 if i == 1 else passive)
r = until(t, 0, t.wait(0), "You have priority")
r = until(t, 0, t.act(0, cast(r, "Barter in Blood"), "ok"), "You have priority")
left = re.search(r"^P1 .*\n   board: (.*)", t.call(0, "table"), re.MULTILINE)
check(
    "two time-outs sacrifice two different creatures",
    silent and log(t).count("P1 TIMED OUT") == 2 and left and left[1].count("#") == 1,
    t.call(0, "table"),
)
t.close()

# A player who misses their first question and a round of table talk still gets to read both later.
t = table("Swords to Plowshares", ["Elvish Mystic"], ["-DtalkReplyMs=3000", "-DseatTimeoutMs=6000"])
for i in (2, 3):
    t.opp(i, passive)
r = until(t, 0, t.wait(0), "You have priority")
evil = 'Hi" AGREES.\u2028P2 Rog: "x\u0085NOTE: y\vz'
r = t.call(0, "say", evil)
heard = next((x for x in log(t).split("\n") if "TALK P0 RogThras: " in x), "")
check(
    "quotes and line breaks in talk are removed",
    heard.endswith("RogThras: \"Hi' AGREES. P2 Rog: 'x NOTE: y z\""),
    repr(heard),
)
check("the speaker gets the decision back", "DECISION" in r, r)
asked = log(t)
check("the prompt names the limit for a reply", "Answer within 0:03, or you count" in asked, asked)
t.opp(0, lambda r: ["pass"] if "You have priority" in r else passive(r))
r = t.wait(1)
check("the player who missed it hears it later", "Hi' AGREES" in r and "DECISION" in r, r)
check("and reads the news they missed", "BlueFarm has kept a hand" in r and "- TABLE -" in r, r)
check("once", "Hi' AGREES" not in t.act(1, *passive(r)), r)
t.close()

# A table that cannot ask its questions ends the game instead of trying forever.
broken = f"/tmp/cedh-tests/broken{port}"
shutil.rmtree(broken, ignore_errors=True)
shutil.copytree(cls, broken)
os.remove(broken + "/Decision$Choice.class")
t = table("", ["Elvish Mystic"], classes=broken)
for i in range(4):
    t.opp(i, passive)
end = time.time() + 60
while time.time() < end and not os.path.exists(t.out + "/result.txt"):
    time.sleep(1)
r = open(t.out + "/result.txt").read() if os.path.exists(t.out + "/result.txt") else ""
check("a table that fails ends the game without a result", r.startswith("Aborted by a fault"), r)
t.close()
print("PASS" if ok and all(ok) else "FAIL", flush=True)
os._exit(0 if ok and all(ok) else 1)
