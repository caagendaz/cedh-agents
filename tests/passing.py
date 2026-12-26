"""passing.py PORT [CLASSES] : checks who is asked for priority and who is passed for, from turn 2 to turn 4. No agents are used."""

import os
import re
import sys
import threading
from typing import ClassVar

from drv import *

port = int(sys.argv[1])
cls = sys.argv[2] if len(sys.argv) > 2 else CP


def islands(n):
    return ";".join(["Island"] * n)


HAND = "Sol Ring;Reach Through Mists;Opt;Grizzly Bears;Elvish Mystic;Runeclaw Bear;Runeclaw Bear;Runeclaw Bear;Thassa's Oracle"
SEATS = [  # hand and board. Kambal triggers on each noncreature spell of an opponent and asks nothing.
    (HAND, islands(10) + ";Forest" * 8 + ";Soul Warden;Reliquary Tower"),
    ("Opt", islands(3)),
    ("Opt;Swan Song", islands(3)),
    ("Opt", islands(3) + ";Kambal, Consul of Allocation"),
]
L = ["turn=5", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]
for i, (hand, board) in enumerate(SEATS):
    L += [f"p{i}life=60", f"p{i}battlefield={board}", f"p{i}hand={hand}"]
    L += [f"p{i}library={islands(40)}"]
state = f"/tmp/cedh-tests/passing{port}.state"
open(state, "w").write("\n".join(L) + "\n")
t = T(port, state, cls, opts=["-DmaxTurns=4"])
ok = []
seen = {i: [] for i in range(4)}
talks = {i: [] for i in range(4)}
did = set()


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-1500:], flush=True)


def once(k):
    return k not in did and not did.add(k)


class Prompt:
    """One prompt: its turn and active player, phase, the stack and the name on top of it, and the answer."""

    now: ClassVar = {i: ("", "") for i in range(4)}

    def __init__(self, i, r):
        if m := re.search(r"TURN (\d+ - active: P\d) - ([^\n]+)", r):
            Prompt.now[i] = m.groups()
        turn, self.phase = Prompt.now[i]
        self.turn = turn.replace(" - active: ", " ")  # such as "2 P0"
        self.r = r
        self.last = r.split("--- DECISION")[-1]
        self.prio = "You have priority" in self.last
        self.empty = self.prio and "(moves to the next step)" in self.last
        m = re.search(r"STACK \(top first\):\n((?:\s+[^\[\n]*\[P\d\] [^\n]*\n)+)", r)
        self.stack = m[1] if m and self.prio and not self.empty else ""
        self.top = re.search(r"\] ([^\n]*)", self.stack)[1] if self.stack else ""
        self.answer = None


def cast(i, p, name, *rest):
    m = re.search(r"^  (#\d+\.\d+)  Cast " + re.escape(name), p.last, re.MULTILINE)
    if p.empty and m and p.turn.endswith(f"P{i}") and once((name, p.turn)):
        return [m[1], "ok", *rest]


def p0(p):
    if p.turn == "2 P0":
        for c in (
            ("Sol Ring",),
            ("Reach Through Mists", "hold"),
            ("Grizzly Bears",),
            ("Runeclaw Bear",),
            ("Elvish Mystic",),
            ("Thassa's Oracle",),
        ):
            if a := cast(0, p, *c):
                return a
        if p.empty and once("upkeep"):
            return ["upkeep:on"]
    if p.turn in ("3 P0", "4 P0"):
        return cast(0, p, "Runeclaw Bear")


def p1(p):
    if p.top.startswith(("Grizzly", "Elvish", "Thassa's Oracle -")):
        return ["yield"]
    if p.top.startswith("Runeclaw"):
        return ["ignore"]
    if p.turn == "2 P1" and p.empty and once("hello"):
        return ["SAY", "Hello table."]
    if p.turn == "2 P1" and p.empty and once("draw"):
        return ["SAY", "draw", "Shall we?"]
    if p.turn == "3 P1" and p.empty and once("unignore"):
        return ["unignore"]


def p2(p):
    if p.top and p.turn == "2 P0":
        return ["nextturn"]


def p3(p):
    if p.top and once("p3 nextturn"):
        return ["nextturn"]


def talk(i, r):
    talks[i].append(r)
    if "say agree" in r:
        return "refuse"
    return "I hear you." if i == 3 and len(talks[3]) == 1 else "nothing"


def seat(i, rule):
    r = t.wait(i)
    while r and "GAME OVER" not in r and len(seen[i]) < 200:
        if "--- TABLE TALK ---" in r:
            Prompt(i, r)
            r = t.call(i, "say", talk(i, r))
        elif "Answer code:" not in r:
            r = t.wait(i)
        else:
            p = Prompt(i, r)
            seen[i].append(p)
            p.answer = rule(p) or (["pass"] if p.prio else passive(r))
            if p.answer[0] == "SAY":
                r = t.call(i, "say", *p.answer[1:])
            else:
                r = t.act(i, *p.answer)


threads = [
    threading.Thread(target=seat, args=(i, f), daemon=True) for i, f in enumerate([p0, p1, p2, p3])
]
for x in threads:
    x.start()
for x in threads:
    x.join(280)


def tops(i, turn=None):
    return [p.top for p in seen[i] if p.top and turn in (None, p.turn)]


def has(names, start):
    return any(x.startswith(start) for x in names)


def show(i):
    return [(p.turn, p.phase, p.top[:40], p.answer) for p in seen[i]]


def after(i, answer):
    """The prompt that follows the first one with this answer."""
    k = next(k for k, p in enumerate(seen[i]) if answer(p.answer))
    return seen[i][k + 1]


check(
    "caster is not asked about their own new spell",
    not has(tops(0), ("Grizzly", "Runeclaw")),
    show(0),
)
check(
    "but is asked again when a trigger above it has resolved",
    has(tops(0), "Sol Ring") and has(tops(0), "Reach Through Mists"),
    show(0),
)
check(
    "and is back in the main phase after it",
    any(p.empty and p.turn == "2 P0" and "Sol Ring#" in p.r for p in seen[0]),
    show(0),
)
z = after(0, lambda a: a[-1] == "hold")
check(
    "hold keeps priority, also under an opponent's trigger",
    z.top.startswith("Whenever an opponent casts")
    and "Reach Through Mists" in z.stack
    and "dropped" not in z.r,
    z.r,
)
check(
    "opponents are asked about a spell",
    all(any("Sol Ring" in p.stack for p in seen[i]) for i in (1, 2, 3)),
    show(1),
)

x = tops(1, "2 P0")
grizzly = next(k for k, n in enumerate(x) if n.startswith("Grizzly"))
elvish = next(k for k, n in enumerate(x) if n.startswith("Elvish"))
check(
    "yield is stopped by a trigger the first time in a player's turn, not again",
    "gain 1 life" in x[grizzly + 1] and x[elvish + 1].startswith("Thassa's Oracle -"),
    show(1),
)
check("yield is stopped by the next spell", has(x, "Runeclaw"), show(1))
check(
    "yield is stopped by the trigger that could win",
    any(n.startswith("When") and "Oracle" in n for n in x),
    show(1),
)

check(
    "ignore lasts into later turns",
    not has(tops(1, "3 P0"), "Runeclaw") and has(tops(3, "3 P0"), "Runeclaw"),
    show(1),
)
check(
    "what is ignored is listed",
    any("You ignore: " in p.r and "Runeclaw Bear" in p.r for p in seen[1] if p.turn == "3 P1"),
    show(1),
)
check("unignore works", has(tops(1, "4 P0"), "Runeclaw"), show(1))

z = after(2, lambda a: a == ["nextturn"])
check(
    "nextturn passes until the player's own next turn, even with a usable answer",
    z.turn == "2 P2" and any("Swan Song" in p.r for p in seen[2] if p.turn == "2 P0"),
    show(2),
)
check("and shows what was missed", "Thassa's Oracle" in z.r, z.r)
check(
    "nextturn players still hear table talk",
    any("Hello table." in r for r in talks[2]) and any("Open vote" in r for r in talks[2]),
    talks[2],
)
z = [p.r for i in range(4) for p in seen[i] if p.prio and '  say "TEXT" = speak' not in p.last]
check("every priority prompt offers to speak", not z, z[:1])
z = after(3, lambda a: a == ["nextturn"])
check("saying something there ends nextturn", z.turn == "2 P1" and z.prio, show(3))


def upkeeps(i):
    return {
        p.turn for p in seen[i] if "Upkeep" in p.phase and not p.turn.endswith(f"P{i}") and p.empty
    }


check("opponents' upkeeps are skipped", not any(upkeeps(i) for i in (1, 2, 3)), show(1))
check("upkeep:on asks there", {"2 P1", "2 P2", "2 P3"} <= upkeeps(0), show(0))
log = open(t.out + "/transcript.log").read()
check("no faults", not re.search("HARNESS|CHECK FAILED|TIMED|ngine error", log))
t.close()

# Nobody has anything but mana abilities. Wall of Roots has five uses, and P0 leaves it alone in P1's turns.
L = ["turn=5", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]
for i in range(4):
    walls = "Wall of Roots;Llanowar Elves;" if i == 0 else "Llanowar Elves;"
    L += [f"p{i}life=60", f"p{i}battlefield={walls}Forest;Forest", f"p{i}hand="]
    L += [f"p{i}library=" + ";".join(["Evermind"] * 40)]  # a card without a mana cost
open(state, "w").write("\n".join(L) + "\n")
t = T(port, state, cls, opts=["-DmaxTurns=3"])
seen = {i: [] for i in range(4)}


def wall(p):
    m = re.search(r"also put a counter.*?: (#\S+) Wall of Roots", p.last)
    return [m[1]] if p.empty and m and not p.turn.endswith("P1") else None


rules = [wall] + [lambda p: None] * 3
threads = [threading.Thread(target=seat, args=(i, f), daemon=True) for i, f in enumerate(rules)]
for x in threads:
    x.start()
for x in threads:
    x.join(280)
z = [(p.turn, p.phase) for p in seen[0] if p.prio]
check(
    "a mana ability that puts a counter is offered once in every player's turn",
    [turn for turn, _ in z] == ["2 P0", "2 P1", "2 P2", "2 P3", "3 P0", "3 P1", "3 P2"],
    show(0),
)
check(
    "in the own main phase and in opponents' end steps",
    all(phase.startswith("Main phase" if turn.endswith("P0") else "End") for turn, phase in z),
    z,
)
check(
    "and the counters stay",
    re.search(r"Wall of Roots#\d+ 0/1", seen[0][-1].r),
    seen[0][-1].r,
)
check(
    "other mana abilities do not get anyone asked",
    not [p for i in (1, 2, 3) for p in seen[i] if p.prio],
    show(1),
)
t.close()

# The others have empty hands and mana abilities that sacrifice or exile. P0 plays one spell after another.
BOARDS = [
    ";".join(["Plateau", "Volcanic Island", "Bayou"] * 20),
    "Phyrexian Altar;Phyrexian Tower;Hill Giant;Sol Ring;Spellbook;Runeclaw Bear;Balduvian Bears;Forest Bear",
    "Food Chain;Hill Giant;Krark-Clan Ironworks;Transmogrant Altar;Worn Powerstone;Ivory Tower;Grizzly Bears;Bear Cub;Ashcoat Bear;Alpine Grizzly;Wall of Stone",
    "Lotus Petal;Lotus Bloom;Lion's Eye Diamond;Jeweled Lotus;Blood Pet;Blood Vassal;Skirk Prospector;Elvish Mystic",
]
ALTAR, CHAIN, KCI = "Phyrexian Altar", "Food Chain", "Krark-Clan Ironworks"
PLAYS = [  # a spell, its target, and who must be asked: the outlets on offer and the answer, prompt by prompt
    ("Swords to Plowshares", "Runeclaw Bear", {1: [("Phyrexian Altar; Phyrexian Tower", "use")]}),
    # A player whom a spell targets is always asked once, because they could ask to take it back.
    ("Lightning Bolt", "p1", {1: [("", "pass")]}),
    ("Manic Vandal", "Sol Ring", {}),
    # Each opponent loses the creature with the greatest mana value: a Hill Giant, or P3's Blood Vassal.
    (
        "Flare of Malice",
        None,
        {1: [(ALTAR, "pass")], 2: [(CHAIN, "pass")], 3: [("Blood Vassal", "pass")]},
    ),
    # What could only sacrifice itself is no answer to removal.
    ("Flametongue Kavu", "Elvish Mystic", {}),
    ("Flametongue Kavu", "Blood Pet", {}),
    ("Flametongue Kavu", "Skirk Prospector", {}),
    ("Flametongue Kavu", "Balduvian Bears", {1: [(ALTAR, "yield")]}),
    ("Swords to Plowshares", "Grizzly Bears", {2: [(CHAIN, "use")]}),
    ("Swords to Plowshares", "Bear Cub", {2: [(CHAIN, "ignore")]}),
    ("Swords to Plowshares", "Ashcoat Bear", {}),
    # But it is one where P0 gains from what is there, or makes them sacrifice one of their choice.
    (
        "Dockside Extortionist",
        "Transmogrant Altar",
        {
            2: [(KCI, "use"), (KCI, "pass")],
            3: [
                ("Lotus Petal; Lotus Bloom; Lion's Eye Diamond; Jeweled Lotus", "use"),
                ("Lotus Bloom; Lion's Eye Diamond; Jeweled Lotus", "pass"),
            ],
        },
    ),
    ("Agent of Treachery", "Lotus Bloom", {3: [("Lotus Bloom", "use")]}),
    ("Phantasmal Image", "Alpine Grizzly", {1: [(ALTAR, "pass")], 2: [(CHAIN, "pass")]}),
    (
        "Tribute to the Wild",
        None,
        {2: [(KCI, "pass")], 3: [("Lion's Eye Diamond; Jeweled Lotus", "pass")]},
    ),
    ("Pyroclasm", None, {1: [(ALTAR, "nextturn")], 2: [(CHAIN, "resolve")]}),
    ("Evacuation", None, {2: [(CHAIN, "pass")]}),
    ("Culling Ritual", None, {3: [("Jeweled Lotus", "use")]}),
    ("Cyclonic Rift", "overload", {2: [(KCI, "pass")]}),
]
ENTERS = ("Flametongue Kavu", "Manic Vandal", "Agent of Treachery", "Phantasmal Image")
L = ["turn=5", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]
for i, board in enumerate(BOARDS):
    hand = ";".join(play[0] for play in PLAYS) if i == 0 else ""
    L += [f"p{i}life=60", f"p{i}battlefield={board}", f"p{i}hand={hand}"]
    L += [f"p{i}library=" + ";".join(["Evermind"] * 40)]
open(state, "w").write("\n".join(L) + "\n")
t = T(port, state, cls, opts=["-DmaxTurns=2"])
seen = {i: [] for i in range(4)}
play = -1  # the number of the spell that P0 has cast last
asked = {}  # by play and player: the outlets offered, prompt by prompt
codes = {}


def caster(p):
    global play
    codes.update(ids(p.r))
    if p.empty and p.turn == "2 P0" and play < len(PLAYS) - 1:
        play += 1
        spell, aim, _ = PLAYS[play]
        code = re.findall(rf"^  (#\d+\.\d+)  Cast {spell}", p.last, re.MULTILINE)
        if aim == "overload":
            return [code[1], "ok"]
        if aim is None or spell in (*ENTERS, "Dockside Extortionist"):
            return [code[0], "ok"]
        return [code[0], codes.get(aim, aim), "ok"]
    if not p.prio and codes.get(PLAYS[play][1], "none") in p.last:
        return [codes[PLAYS[play][1]], "ok"]
    if "Distribute" in p.last:  # the mana of Culling Ritual
        return ["0"]


def outlet(i):
    def rule(p):
        if not p.top:
            chosen = codes.get(["Spellbook", "Ivory Tower", "Lion's Eye Diamond"][i - 1], "none")
            return [chosen, "ok"] if not p.prio and chosen in p.last else None
        m = re.search(
            r"would hit, take, copy, count or make you sacrifice, before it resolves: (.*)", p.last
        )
        prompts = asked.setdefault((play, i), [])
        prompts.append(re.sub(r"#\S+ ", "", m[1]) if m else "")
        _, aim, who = PLAYS[play]
        want = who.get(i, [])
        answer = want[len(prompts) - 1][1] if len(prompts) <= len(want) else "pass"
        if answer != "use" or not m:
            return ["pass" if answer == "use" else answer]
        code = m[1].split("; ")[-1 if i == 1 else 0].split()[0]  # P1 has the Tower as the last one
        return [code, codes[aim], "ok"] if i < 3 else [code]  # P3's sacrifice only themselves

    return rule


rules = [caster] + [outlet(i) for i in (1, 2, 3)]
threads = [threading.Thread(target=seat, args=(i, f), daemon=True) for i, f in enumerate(rules)]
for x in threads:
    x.start()
for x in threads:
    x.join(100)
check("every spell was played", play == len(PLAYS) - 1, show(0))
for n, (spell, aim, who) in enumerate(PLAYS):
    want = {i: [offer for offer, _ in prompts] for i, prompts in who.items()}
    got = {i: v for (k, i), v in sorted(asked.items()) if k == n}
    check(f"who is asked, and offered which outlet: {spell}, {aim}", got == want, (got, want))
lives = re.findall(r"Life: P([12]) \w+ (6\d) > (\d+)", t.game_log())
want = [("1", "60", "57"), ("2", "60", "62"), ("2", "62", "64")]
check("no life from Swords for what was given up", lives == want, lives)
log = open(t.out + "/transcript.log").read()
check("no faults here", not re.search("HARNESS|CHECK FAILED|TIMED|ngine error", log))
t.close()

# P1 and P3 watch every spell from the Lightning Bolt on. P3 has only lands. P2 has a Lotus Petal but does not watch.
BOARDS = [
    ";".join(["Taiga"] * 12) + ";Soul Warden",
    "Lotus Petal;Forest",
    "Lotus Petal;Forest",
    "Forest",
]
SPELLS = [("Lightning Bolt", "p1"), ("Lightning Bolt", "p3"), ("Grizzly Bears",)]
SPELLS += [("Runeclaw Bear",), ("Forest Bear",), ("Balduvian Bears",)]
L = ["turn=5", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]
for i, board in enumerate(BOARDS):
    hand = ";".join(spell[0] for spell in SPELLS) if i == 0 else ""
    L += [f"p{i}life=60", f"p{i}battlefield={board}", f"p{i}hand={hand}"]
    L += [f"p{i}library=" + ";".join(["Evermind"] * 40)]
open(state, "w").write("\n".join(L) + "\n")
t = T(port, state, cls, opts=["-DmaxTurns=2"])
seen = {i: [] for i in range(4)}
left = iter(SPELLS)


def spells(p):
    if p.empty and p.turn == "2 P0" and (spell := next(left, None)):
        code = re.search(rf"^  (#\d+\.\d+)  Cast {spell[0]}", p.last, re.MULTILINE)[1]
        return [code, *spell[1:], "ok"]


def watcher(i):
    def rule(p):
        if p.top.startswith("Lightning Bolt") and once(f"P{i} watches"):
            return ["watch:on"]
        if p.top.startswith("Forest Bear"):
            return ["watch:off", "pass"]

    return rule


rules = [spells, watcher(1), lambda p: None, watcher(3)]
threads = [threading.Thread(target=seat, args=(i, f), daemon=True) for i, f in enumerate(rules)]
for x in threads:
    x.start()
for x in threads:
    x.join(60)
bolt, gain = "Lightning Bolt", "Whenever another creature"
z = [next((n for n in (bolt, gain) if x.startswith(n)), x.split(" - ")[0]) for x in tops(1)]
check(
    "watch:on asks about every spell, and once in a player's turn about a trigger, until watch:off",
    z == [bolt, bolt, "Grizzly Bears", gain, "Runeclaw Bear", "Forest Bear"],
    (z, show(1)),
)
check("nobody else with a Lotus Petal is asked", not tops(2), show(2))
check("watching without such a mana ability changes nothing", len(tops(3)) == 1, show(3))
log = open(t.out + "/transcript.log").read()
check("no faults while watching", not re.search("HARNESS|CHECK FAILED|TIMED|ngine error", log))
print("PASS" if all(ok) else "FAIL", flush=True)
t.close()
os._exit(0 if all(ok) else 1)
