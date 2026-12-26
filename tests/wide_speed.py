"""wide_speed.py PORT [CLASSES] : checks that two wide boards from real games stay fast, one for each file in forge-patches/.

Tayam gives each creature a vigilance counter, and Forge compared the effect of each such counter with all the others.
Samut gives each creature haste, and Forge then searched the whole board for the text that its window shows on each one.
The checks compare two boards of the same size and not seconds, so that a slow machine does not fail them."""

import re
import sys

from drv import *

port = int(sys.argv[1])
cls = sys.argv[2] if len(sys.argv) > 2 else CP
MANY, REPS = 200, 10
ok = []


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-2500:], flush=True)


def table(name, mine, *zones):
    lines = ["turn=5", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]
    lines += zones
    for i in range(4):
        lines += [f"p{i}life=40", f"p{i}battlefield=" + (";".join(mine) if i == 0 else "Island")]
        lines += [f"p{i}hand=", f"p{i}library=" + ";".join(["Island"] * 20)]
    state = f"/tmp/cedh-tests/{name}{port}.state"
    with open(state, "w") as f:
        f.write("\n".join(lines) + "\n")
    t = T(port, state, cls, opts=["-DmaxTurns=2"])
    for i in (1, 2, 3):
        t.opp(i, passive)
    r = t.wait(0)
    for _ in range(10):
        if "You have priority" in r.split("--- DECISION")[-1]:
            break
        r = t.act(0, *passive(r))
    return t, r


def loop_seconds(name, counters):
    """How long the engine takes for REPS repetitions of a loop from a real game, beside MANY creatures."""
    board = [f"Grizzly Bears{counters}"] * MANY
    board += ["Tayam, Luminous Enigma", "Faeburrow Elder|Counters:P1P1=1"]
    board += ["Agatha's Soul Cauldron|Id:900"]
    t, r = table(name, board, "p0exile=Patrol Signaler|ExiledWith:900")
    elder = ids(r)["Faeburrow Elder"]
    r = t.act(0, "loop", str(REPS), f"{elder}.m0", f"{elder}.0", "w", "b", "resolve")
    check(f"{name}: the loop runs", f"ended after {REPS} complete repetitions" in r, r)
    check(f"{name}: one soldier for each repetition", f"x{REPS} identical" in r, r)
    with open(t.out + "/transcript.log") as f:
        ms = re.search(r"LOOP by P0 ended.* \((\d+) ms\)", f.read())
    t.close()
    time.sleep(1)  # the next table uses the same port
    return int(ms[1]) / 1000 if ms else float("inf")


plain = loop_seconds("plain", "")
counters = loop_seconds("counters", "|Counters:Vigilance=1")
print(
    f"{REPS} repetitions beside {MANY} creatures: {plain} s, with vigilance counters {counters} s"
)
check("keyword counters do not make a wide board slow", counters < 4 * plain)


def token_seconds(name, graveyard):
    """How long the engine takes for 128 Squirrels, when each creature gets haste and this card is in the graveyard."""
    board = ["The Unbeatable Squirrel Girl", "Samut, Hazoret's Champion"]
    t, r = table(name, board, f"p0graveyard={graveyard}", "p0manapool=" + " ".join(["G"] * 28))
    girl = ids(r)["The Unbeatable Squirrel Girl"]
    for _ in range(7):  # she makes 2, then 4, and so on. Only the last time counts
        start = time.time()
        r = t.act(0, f"{girl}.0", "ok")
        seconds = time.time() - start
    check(f"{name}: she makes 128 Squirrels", "creates 128 1/1" in r, r)
    t.close()
    time.sleep(1)
    return seconds


# Fierce Guardianship asks whether you control a commander, and the search asked that again for each creature.
plain = token_seconds("no condition", "Force of Will")
condition = token_seconds("condition", "Fierce Guardianship")
print(f"the last Squirrels: {plain:.2f} s, with a condition in the graveyard {condition:.2f} s")
check("a condition in the graveyard does not make a wide board slow", condition < 4 * plain)

# The Felidar was there first, but what it applies to depends on the counter (CR 613.8).
t, r = table("felidar", ["Frondland Felidar", "Grizzly Bears|Counters:Vigilance=1", "Forest"])
bear = ids(r)["Grizzly Bears"]
check(
    "an older effect still sees the keyword of a counter",
    re.search(rf"{bear}\.\d+  Activate Grizzly Bears .*Tap target creature", r),
    r,
)
t.close()

print("PASS" if all(ok) else "FAIL", flush=True)
os._exit(0 if all(ok) else 1)
