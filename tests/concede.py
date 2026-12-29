"""concede.py PORT [CLASSES] : a player concedes and leaves, whoever the table waits for, and the others play on. No agents are used."""

import sys
import time

from drv import *

port = int(sys.argv[1])
cls = sys.argv[2] if len(sys.argv) > 2 else CP
ok = []


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-2500:], flush=True)


def table(hand=""):
    L = ["turn=5", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]
    for i in range(4):
        L += [
            f"p{i}life=40",
            f"p{i}battlefield=Plains;Swamp;Swamp;Swamp;Grizzly Bears;Wall of Omens",
            f"p{i}hand=Swords to Plowshares" + (";" + hand if hand and i == 0 else ""),
            f"p{i}library=" + ";".join(["Island"] * 20),
        ]
    st = f"/tmp/cedh-tests/concede{port}.state"
    open(st, "w").write("\n".join(L) + "\n")
    t = T(port, st, cls, opts=["-DmaxTurns=4"])
    for i in range(4):  # everybody keeps their hand
        t.wait(i)
        threading.Thread(
            target=t.call, args=(i, "act", "ok"), daemon=True
        ).start()  # it waits for the next prompt
    return t


def until(t, i, r, *want):
    for _ in range(40):
        if any(w in r.split("--- DECISION")[-1] for w in want) or "GAME OVER" in r:
            break
        r = t.act(i, *passive(r))
    return r


def out(t, i, seconds=30):
    """Whether P1 to P4 see that player i is out, within some seconds."""
    for _ in range(seconds * 5):
        if "CONCEDES and leaves" in log(t) and f"P{i + 1} " in log(t).split("CONCEDES")[-2][-40:]:
            return True
        time.sleep(0.2)
    return False


def log(t):
    return open(t.out + "/transcript.log").read()


# In turn: the player who holds priority, one the table does not wait for, and the last but one
t = table()
t.opp(2, passive)
t.opp(3, passive)
r = until(t, 0, t.wait(0), "You have priority")
r = t.call(0, "concede", "I cannot go on.")
check("a player who concedes is told GAME OVER at once", re.search("^GAME OVER$", r, re.M), r)
check("and has left the game", out(t, 0), log(t))
check("the reason is only in the transcript", "I cannot go on." in log(t) and "I cannot" not in r)
for cmd in ("wait", "table", "concede"):
    r = t.call(0, cmd)
    check(f"{cmd} still says GAME OVER", "GAME OVER\nYou conceded" in r, r)
r = t.call(0, "act", "ok", code="1234")
check("the player can do nothing more", "Not used" in r or "GAME OVER" in r, r)
r = until(t, 1, t.wait(1), "You have priority")
check("the next player goes on, and has heard it", "GAME OVER" not in r and "DECISION" in r, r)
check("the table shows who is out", "P1 RogThras - OUT" in t.call(1, "table"), r)
t.call(3, "concede", "")
r = t.act(1, "nextturn")
check("a player leaves at their next priority", out(t, 3), log(t))
t.call(2, "concede", "me too")
for _ in range(20):
    if "GAME OVER" in r:
        break
    r = t.act(1, *passive(r)) if "DECISION" in r else t.wait(1)
check("the last player left wins", "OUTCOME P2 BlueFarm: win" in r, r)
t.game_log()
result = open(t.out + "/result.txt").read()
check("the result says who conceded", result.count(", conceded") == 3, result)
check("no fault of the table", not re.search("HARNESS|TIMED OUT|CHECK FAILED", log(t)), log(t))
t.close()

# In the middle of a choice, which the table then makes at once
t = table("Barter in Blood")
t.opp(2, passive)
t.opp(3, passive)


def cast(r):
    spell = re.search(r"^  (\S+)  .*Barter in Blood", r.split("--- DECISION")[-1], re.M)
    return [spell[1], "ok"] if spell else passive(r)


t.opp(0, cast)
r = until(t, 1, t.wait(1), "acrifice")
check("P2 is asked what to sacrifice", "acrifice" in r, r)
t.call(1, "concede", "")
check("the choice is made and the player leaves", out(t, 1), log(t))
check("without a fault", not re.search("HARNESS|TIMED OUT|CHECK FAILED", log(t)), log(t))
t.close()

# In the middle of a choice while a vote is open: the game is paused, so the choice waits
t = table("Barter in Blood")
release = threading.Event()


def hold(r):
    if "--- TABLE TALK ---" in r:
        release.wait()
    return passive(r)


t.opp(2, hold)
t.opp(3, hold)
t.opp(0, lambda r: hold(r) if "--- TABLE TALK ---" in r else cast(r))
r = until(t, 1, t.wait(1), "acrifice")
threading.Thread(target=t.call, args=(1, "say", "draw", "Draw?"), daemon=True).start()
for _ in range(50):
    if "PROPOSES A DRAW" in log(t):
        break
    time.sleep(0.2)
t.call(1, "concede", "")
asked = log(t).count("P3 ASKED (")
time.sleep(3)
check("a vote is open", "PROPOSES A DRAW" in log(t) and "NO DEAL" not in log(t), log(t))
check("nothing is chosen for them while it is", log(t).count("P3 ASKED (") == asked, log(t))
t.quiet = True  # whoever is asked again has nothing to add
for i, vote in ((2, "refuse"), (3, "agree"), (0, "agree")):  # say waits for the others' votes
    threading.Thread(target=t.call, args=(i, "say", vote), daemon=True).start()
release.set()  # the others pass and choose again
check("and the choice is made once it is over", out(t, 1), log(t))
t.close()

# While the others vote on a draw: one who has left does not block it
t = table()
r = until(t, 0, t.wait(0), "You have priority")
t.call(3, "concede", "")
b = threading.Thread(target=lambda: t.call(0, "say", "draw", "show=Swords to Plowshares", "Draw?"))
b.start()
votes = [
    threading.Thread(target=lambda i=i: (t.wait(i), t.call(i, "say", "agree"))) for i in (1, 2)
]
for v in votes:
    v.start()
start = time.time()
while "GAME OVER" not in log(t) and time.time() - start < 60:
    time.sleep(0.5)
check("a draw goes through without waiting for them", "OUTCOME P1 RogThras: draw" in log(t), log(t))
t.close()
print("PASS" if all(ok) else "FAIL", flush=True)
sys.exit(not all(ok))
