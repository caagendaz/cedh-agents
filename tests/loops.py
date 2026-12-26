# loops.py PORT CASE [CLASSES] : checks one loop case and prints PASS or FAIL
import sys

from drv import *

port, case, cls = int(sys.argv[1]), sys.argv[2], (sys.argv + [CP])[3]
state = {
    "swords": "snap",
    "spent": "breeze",
    "thrasios": "snap",
    "bad": "snap",
    "rhystic": "rhystic",
}[case]
t = T(port, state + ".state", cls, quiet=True)
seen, ignores = [], []


def p1(r):
    d = r.split("--- DECISION")[-1]
    if case == "swords" and "proposes a shortcut" in d:
        return ["stop:4"]
    if case == "swords" and "STACK" in r and not any("stop:4" in x[3] for x in t.log):
        ignores.append(r)
        return ["ignore"]
    if (
        case == "swords"
        and "Cast Swords to Plowshares" in d
        and any("stop:4" in x[3] for x in t.log)
        and "Snap (" in r
    ):
        i = re.search(r"(#\d+\.0)  Cast Swords", d)[1]
        seen.append(i)
        return [i]
    if seen and "target creature" in d.lower():
        return [(re.search(r"(#\d+) Eternal Witness", d) or re.search(r"^  (#\d+) ", d, re.M))[1]]
    if seen and "Pay Mana" in d:
        return ["ok"]
    return passive(r)


def stop(r):
    return ["stop:3"] if "proposes a shortcut" in r else passive(r)


for i in (1, 2, 3):
    t.opp(i, p1 if i == 1 and case == "swords" else stop if case == "spent" and i < 3 else passive)
r = t.wait(0)
for _ in range(6):
    if "You have priority" in r and "TURN 2" in r:
        break
    r = t.act(0, *passive(r))
m = ids(r)
ok = []


def check(n, c):
    ok.append(bool(c))
    print("  ", "ok " if c else "BAD", n, flush=True)


def lp(*a):
    return t.act(0, "loop", *a)


(
    W,
    S,
    C,
    T_,
) = [m.get(x) for x in ("Eternal Witness", "Snap", "Gaea's Cradle", "Tropical Island")]
snap = (
    [f"{W}.0", C, "pass", "pass", "ok", f"{S}.0", W, f"{T_}.m0", "g", "pass", T_, C, "ok"]
    if W
    else []
)
votes = lambda: sum("proposes a shortcut" in x[2] for x in t.log)
if case == "swords":
    r = lp("100", *snap)
    check(
        "loop ended because P1 acted", "ended after 4 complete repetitions: an opponent acted" in r
    )
    check("Swords was cast", bool(seen))
    check("owner is back in control", "--- DECISION" in r)
    check(
        "P2, who agreed to the loop, is asked about Swords",
        # They see Swords in the talk about it, and get priority before the owner does.
        re.search(
            r"with Swords to Plowshares\. Everyone(?:(?!LOOP by P0 ended).)*P2 ASKED \(RogSi\)",
            open(t.out + "/transcript.log").read(),
            re.DOTALL,
        ),
    )
    # P1 ignored every spell of the loop before it ran: they are still asked at their stop, and go on ignoring it
    for _ in range(30):
        if any(i == 1 and "active: P1" in d for i, _, d, _ in t.log) or "GAME OVER" in r:
            break
        r = t.act(0, *(["pass"] if "You have priority" in r else passive(r)))
    check(
        "stopping the loop does not undo P1's ignore",
        ignores and any(i == 1 and re.search("You ignore: .*Snap", d) for i, _, d, _ in t.log),
    )
if case == "spent":
    G, B = m["Talon Gates of Madara"], m["Oboro Breezecaller"]
    r = t.act(0, f"{C}.m0", f"{G}.m0", f"{B}.0", C, "g", "c", G, "pass", f"{G}.0", "none", "pass")
    time.sleep(1)
    body = [
        f"{C}.m0",
        f"{G}.m0",
        f"{B}.0",
        C,
        "g",
        "c",
        G,
        "pass",
        f"{G}.0",
        "g",
        "g",
        "g",
        "g",
        "pass",
        "none",
        "pass",
    ]
    r = lp("50", *body)
    check("both stoppers named", "ended after 4 complete repetitions: P1 and P2 stopped" in r)
    v = votes()
    check("three votes", v == 3)
    r = lp("50", *body)
    check("second time runs through", "ended after 50 complete" in r)
    time.sleep(1)
    check("only P3 asked again", votes() == v + 1)
if case == "thrasios":
    r = lp("1000", "until", "g:150", *snap)
    check("goal g:150", "floating 150G" in r)
    r = lp(
        "100",
        "until",
        "hand:Fierce Guardianship",
        f"{m['Thrasios, Triton Hero']}.0",
        "g",
        "g",
        "g",
        "g",
        "pass",
        "ok",
    )
    n = 0
    while "LOOP paused" in r and n < 30:
        n += 1
        d = r.split("--- DECISION")[-1]
        print("  paused:", d.split("\n")[1][:110])
        r = t.act(0, "=Elf" if "creature type" in d else "0" if "Answer with" in d else "ok")
    print(re.findall("LOOP.*", r))
    check("paused for side questions and went on", n > 0)
    check("found the named card", "Fierce Guardianship#" in r)
if case == "bad":
    r = lp("5", "until", "nonsense:4", "pass")
    check("bad goal refused", "Unknown goal" in r)
    r = lp("2", "pass")
    check("count too small", "more than 2" in r)
    for word in ("yield", "ignore", "unignore", "nextturn", "hold", "upkeep:on", "watch:on"):
        r = lp("10", word, "pass")
        check(word + " refused in a loop", "cannot be used inside a loop" in r)
    r = t.act(0, "loop")
    check("empty loop refused", "Write loop COUNT" in r)
    r = lp("10", "pass")
    check("a loop that does nothing is refused", "changes nothing" in r)
    check("still main phase", "Main phase, precombat" in t.call(0, "table"))
    r = lp("10", "#99999.0")
    check("unknown card stops it", "was not available" in r)
    b = ids(t.call(0, "table"))
    r = lp("10", f"{m['Brain Freeze']}.0", "p1", f"{T_}.m0", "ok", "pass")
    check("one-shot spell is not a loop", "ended after" in r and not votes())
    check("no votes were asked", votes() == 0)
if case == "rhystic":
    r = lp(
        "12",
        f"{W}.0",
        C,
        "pass",
        "cancel",
        "pass",
        "pass",
        "ok",
        f"{S}.0",
        W,
        f"{T_}.m0",
        "g",
        "pass",
        "cancel",
        "pass",
        T_,
        C,
        "ok",
    )
    n = 0
    while "LOOP paused" in r and n < 40:
        n += 1
        d = r.split("--- DECISION")[-1]
        print(
            "  paused:",
            re.findall("LOOP paused.*", r)[0][:150],
            "|",
            " ".join(d.split("\n")[1:4])[:200],
        )
        r = t.act(0, "cancel" if "cancel" in d else "ok")
    print(re.findall("LOOP by.*", r))
    time.sleep(1)
    asked = [x for x in t.log if x[0] == 1 and "You have priority" in x[2]]
    check("loop finished", n < 3 and "after 12 complete" in r)
    check("P1 drew 24 cards", "hand 26" in t.call(0, "table"))
    print(
        "  P1 priority prompts:",
        len(asked),
        re.findall("P1 BlueFarm.*", t.call(0, "table"))[0][:80],
    )
passed = bool(ok) and all(ok)
print(case, "PASS" if passed else "FAIL", flush=True)
os.system(
    f"grep '^\\[.*LOOP' /tmp/cedh-tests/t{port}/transcript.log | cut -c1-260; grep -c 'HARNESS\\|Engine error' /tmp/cedh-tests/t{port}/transcript.log"
)
t.close()
os._exit(0 if passed else 1)
