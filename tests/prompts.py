"""prompts.py PORT [CLASSES] : checks what pilots misread or lost cards to: attacks, blocks, payment, targets, mulligans. No agents are used."""

import re
import sys

from drv import *

port = int(sys.argv[1])
cls = sys.argv[2] if len(sys.argv) > 2 else CP
ok = []
HAND = "Isamaru, Hound of Konda;Hedron Archive;Sanctum Prelate;Talon Gates of Madara"
MINE = "Kinnan, Bonder Prodigy;Llanowar Elves;Llanowar Elves;Delighted Halfling;Sol Ring;Plains;Plains;Plains;Serra Angel;Grizzly Bears"
L = ["turn=5", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]
for i in range(4):
    L += [f"p{i}life=40", f"p{i}hand=" + (HAND if i == 0 else "")]
    L += [f"p{i}library=" + ";".join(["Island"] * 20)]
    L += [f"p{i}battlefield=" + (MINE if i == 0 else "Grizzly Bears;Collector Ouphe")]
st = f"/tmp/cedh-tests/prompts{port}.state"
open(st, "w").write("\n".join(L) + "\n")
t = T(port, st, cls, opts=["-DmaxTurns=2"])


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-2500:], flush=True)


def prompt(r):
    return r.split("--- DECISION")[-1]


def until(r, *want):
    for _ in range(40):
        if any(w in prompt(r) for w in want) or "GAME OVER" in r:
            break
        r = t.act(0, *passive(r))
    return r


def cast(name):
    r = t.call(0, "wait")
    return re.search(r"(#\d+\.\d+)[ ;]+(?:Cast |Play land )?" + name, prompt(r))[1]


blocks = []


def p1(r):
    d = prompt(r)
    if "to block" not in d or blocks:
        return passive(r)
    bear = re.search(r"(#\d+) block with Grizzly", d)[1]
    angel, mine = (
        re.search(rf"(#\d+) choose attacker {n}", d)[1] for n in ("Serra Angel", "Grizzly Bears")
    )
    blocks.append(r)
    for answer in ([angel, bear, "ok"], [mine, "ok"], [mine, bear], [angel]):
        r = t.act(1, *answer)
        blocks.append(r)
    blocks.extend((mine, bear))
    return ["ok"]


for i in (2, 3):
    t.opp(i, passive)
t.opp(1, p1)

r = t.act(0, "cancel", "cancel") if "keep your hand" in (r := t.wait(0)) else r
check("a second cancel does not throw away an unread hand", "would mulligan the hand" in r, r)
r = until(t.act(0, "cancel"), "to the bottom of your library")
check(
    "who puts cards back is told that they can still keep or mulligan",
    "can still keep it or mulligan" in prompt(r),
    r,
)
r = until(r, "(moves to the next step)")

board = t.call(0, "table")
elves = re.findall(r"Llanowar Elves(#\d+)", board)
card = ids(board)
check("a player is named with the seat", "P0 (YOU) RogThras | life" in board, board)
check("and so are the others", re.search(r"^P1 BlueFarm \| life", board, re.MULTILINE), board)

r = t.act(0, cast("Hedron Archive"))
check("a source that a card forbids is not listed", "Sol Ring" not in prompt(r), r)
r = t.act(0, card["Sol Ring"])
check("and is refused with the card's name", "Collector Ouphe forbids the mana" in r, r)
r = t.act(0, elves[0], elves[1])
check("floating mana can pay", "with your floating mana" in prompt(r), r)
r = until(t.act(0, "ok"), "(moves to the next step)")
check("and does", "Hedron Archive#" in t.call(0, "table"), r)

r = t.act(0, cast("Isamaru"), card["Delighted Halfling"] + ".m1", "hold")
r = until(r, "You have priority")
check("the stack says what cannot be countered", "[can't be countered]" in r, r)
r = until(t.act(0, "pass"), "(moves to the next step)")

r = until(t.act(0, cast("Sanctum Prelate")), "ok = pay")
r = until(t.act(0, "ok"), "Choose a number")
r = until(t.act(0, "2"), "(moves to the next step)")
board = t.call(0, "table")
check(
    "a chosen number is shown", re.search(r"Sanctum Prelate#\d+ \S+\[[^]]*chosen 2", board), board
)

r = until(t.act(0, cast("Talon Gates")), "up to one target")
check("ok without a target says so", "so this picks no target" in prompt(r), r)
r = t.act(0, "ok", "pass")
check("and is refused inside a sequence", "you have chosen nothing" in r, r)
r = t.act(0, "none")
check("none picks no target", "is not a valid answer" not in r, r)

r = until(r, "(moves to the next step)")
r = t.act(0, "pass")
r = until(r, "declare")
check("the attacked player has a seat", "p1 attack P1 BlueFarm" in prompt(r), r)
r = t.act(0, "cancel")
check("cancel does not attack with everything", "nothing to cancel" in r, r)
check("nothing is declared", "declared so far: nothing" in prompt(r), r)
r = t.act(0, "p1", card["Serra Angel"], card["Grizzly Bears"])
check(
    "declared attackers are listed",
    prompt(r).count("attacks P1 BlueFarm") == 2 and "cancel = take back" in prompt(r),
    r,
)
r = t.act(0, "cancel")
check("cancel takes them back", "declared so far: nothing" in prompt(r) and "!!" not in r, r)
r = t.act(0, "p1", "ok")
check("a sequence does not attack with nothing", "declared no attackers" in r, r)
r = until(t.act(0, "p1", card["Serra Angel"], card["Grizzly Bears"], "ok"), "You have priority")
if len(blocks) == 7:
    first, flyer, empty, done, _, mine, bear = blocks
    check("a blocker names what it can block", f"can block only {mine}" in prompt(first), first)
    check("a refused block says why", f"(can block only {mine})" in flyer.split("---")[0], flyer)
    check("a sequence does not block with nothing", "declared no blockers" in empty, empty)
    check("a block is listed", f"{bear} blocks Grizzly Bears {mine}" in prompt(done), done)
else:
    check("P1 was asked to block", False, blocks or r)
t.close()
print("PASS" if all(ok) else "FAIL", flush=True)
os._exit(0 if all(ok) else 1)
