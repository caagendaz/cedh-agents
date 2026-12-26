"""dialogs.py PORT [CLASSES] : checks that questions show what Forge's own window shows and keep its limits. No agents are used."""

import re
import sys

from drv import *

port = int(sys.argv[1])
cls = sys.argv[2] if len(sys.argv) > 2 else CP
L = ["turn=8", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]
for i in range(4):
    L += [f"p{i}life=40", f"p{i}battlefield=Island", f"p{i}hand="]
    L += [f"p{i}library=" + ";".join(["Island"] * 20)]
L[5] = "p0battlefield=Kinnan, Bonder Prodigy;Firemind Vessel;" + ";".join(["Tropical Island"] * 7)
L[6] = "p0hand=Summoner's Pact;Boros Charm"
# Four creatures and four other cards: any five of them have at least one card that cannot be chosen.
L[7] = (
    "p0library=Birds of Paradise;Elvish Mystic;Llanowar Elves;Fyndhorn Elves;Brainstorm;Brainstorm;Force of Will;Counterspell"
)
# Wonder gives P0's creatures flying. The Archetype gives them first strike and takes it from the Archers.
L[5] += ";Archetype of Courage"
L += ["p0graveyard=Wonder"]
L[L.index("p1battlefield=Island")] += ";Elvish Archers"
st = f"/tmp/cedh-tests/dialogs{port}.state"
open(st, "w").write("\n".join(L) + "\n")
t = T(port, st, cls, opts=["-DmaxTurns=2"])
ok = []


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-2500:], flush=True)


for i in (1, 2, 3):
    t.opp(i, passive)


def until(r, want, *stop):
    """Answers side questions until a prompt contains one of the wanted texts."""
    for _ in range(12):
        d = r.split("--- DECISION")[-1]
        if os.environ.get("V"):
            print(d[:900])
        if any(w in d for w in (want,) + stop) or "GAME OVER" in r:
            break
        r = t.act(0, *(["ok"] if "Pay Mana" in d else passive(r)))
    return r


def code(r, n, kind=r"\d+"):
    return re.search(r"(#\d+\." + kind + r")[^#]*?" + n, r.split("--- DECISION")[-1])[1]


r = until(t.wait(0), "Cast Summoner's Pact")
board = t.call(0, "table")
check(
    "gained abilities are shown",
    re.search(r"Kinnan[^[]*\[has first strike,has flying\]", board),
    board,
)
check(
    "lost abilities are shown", re.search(r"Elvish Archers[^[]*\[lost first strike\]", board), board
)
r = until(t.act(0, code(r, "Summoner's Pact")), "Birds of Paradise #", "Birds of Paradise (")
look = next((x for x in r.split("\n") if "You look at your library" in x), "")
check("a search shows the whole library", "8 cards" in look and "Force of Will" in look, r)
check("cards are counted and sorted", "2 Brainstorm; Counterspell; Elvish Mystic" in look, look)
r = until(t.act(0, "=Birds of Paradise"), "You have priority")

r = until(t.act(0, code(r, "Kinnan")), "Answer with one number, or none")
look = next((x for x in r.split("\n") if "You look at your library" in x), "")
check("looking at the top five shows all five", "5 cards" in look, r)
r = until(t.act(0, "none"), "You have priority")

m = re.search(r"(#\d+\.m\d+) Firemind Vessel", r)
r = t.act(0, m[1]) if m else r
seen = r.split("--- DECISION")[-1]
check("mana of different colors is asked for", "Distribute 2 mana" in seen, seen)
check("at most one of each color", "from 0 to 1." in seen, seen)
for _ in range(6):
    if "Distribute" not in r:
        break
    r = t.act(0, "0")
pool = re.search(r"floating ([^\n|]*)", t.call(0, "table"))
check("two different colors were made", pool and "R" in pool[1] and "G" in pool[1], pool)
t.close()
print("PASS" if all(ok) else "FAIL", flush=True)
os._exit(0 if all(ok) else 1)
