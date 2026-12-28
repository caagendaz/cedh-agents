"""practice.py PORT : scripts/practice.py opens a game alone and a set position, and its opponents never stop the player."""

import os
import re
import signal
import subprocess
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["MTG_PORT"] = sys.argv[1]
ok = []


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-2500:], flush=True)


def practice(*args, deck="yuriko"):
    r = subprocess.run([ROOT + "/scripts/practice.py", deck, *args], capture_output=True, text=True)
    return r.stdout + r.stderr


def act(r, *answers, command="act"):
    code = re.search(r"^Answer code: (\d+)$", r, re.MULTILINE)[1]
    r = subprocess.run(
        [ROOT + "/table/mtg", "me", command, code, *answers], capture_output=True, text=True
    ).stdout
    return act(r, "nothing", command="say") if "--- TABLE TALK ---" in r else r


def hand(r):
    return re.findall(r"([^,#]+)#\d+", re.search(r"^YOUR HAND: (.*)", r, re.MULTILINE)[1])


def cast(r, name):
    return re.search(r"^  (#\d+\.\d+)  Cast " + name, r, re.MULTILINE)[1]


def stand_in(seconds):
    """A process that looks like a table on this port, and goes away by itself."""
    name = "MtgTable " + sys.argv[1]
    return subprocess.Popen(["bash", "-c", f"exec -a '{name}' sleep {seconds}"])


game = stand_in(60)
r = practice("--seed", "1")
check("a game that is not its own is left alone", "A game is open" in r and not game.poll(), r)
game.kill()
game.wait()

hands = practice("--seed", "1", "--hands", "3")
check("three hands of seven", [x.count(";") for x in hands.splitlines()[1:]] == [6] * 3, hands)

first = practice("--seed", "1")
check("asks to keep the opening hand", "keep your hand" in first and len(hand(first)) == 7, first)
r = act(first, "cancel")
check("a mulligan gives another hand", "keep your hand" in r and hand(r) != hand(first), r)
r = act(r, "ok")
for _ in range(20):
    if "TURN 4" in r:
        break
    discard = re.search(r"^  (#\d+) ", r.split("--- DECISION")[-1], re.MULTILINE)
    r = act(r, "nextturn" if "You have priority" in r else discard[1])
check("reaches turn 4 against opponents who do nothing", "TURN 4" in r, r)

threading.Thread(target=stand_in(2).wait).start()  # a killed table that is slow to go away
again = practice("--seed", "1")
check("the same seed gives the same hand", hand(again) == hand(first), again)

check(
    "before the first turn it is turn 0, and nobody is active", "TURN 0 - pregame" in again, again
)

r = practice("--hand", "Black Lotus")
check("a card that is not in the deck is refused", "Black Lotus: not in the deck" in r, r)

for line in (
    "p1hand=Black Lotus",
    "P1Hand=Black Lotus",
    "humanprecast=Black Lotus",
    "p1lifehand=Black Lotus",
    "p0life=5",  # no such seat
):
    r = practice("--set", line)
    check("and cannot come in through --set " + line, "not a line --set takes" in r, r)

r = practice(
    *("--hand", "Thassa's Oracle; Demonic Consultation", "--top", "Gush"),
    *("--play", "Underground Sea; Island; Swamp|Tapped; Snow-Covered Swamp"),
    *("--set", "p2life=5", "--set", "p2battlefield=Grizzly Bears"),
)
check("the position is on the table", "Swamp#" in r and "Grizzly Bears#" in r, r)
check("cards enter tapped if asked", re.search(r"(?<!-Covered )Swamp#\d+\[T\]", r), r)
check("the commander is in the command zone", "command zone: Yuriko" in r, r)
check("extra lines set the opponents", re.search(r"Opponent2 \| life 5 ", r), r)
r = act(r, cast(r, "Thassa's Oracle"), "ok", "pass")
r = act(r, cast(r, "Demonic Consultation"), "ok", "=Black Lotus", "pass", "pass")
check("the line wins", "Me has won" in r, r)

WIN = "Thassa's Oracle; Demonic Consultation|=Black Lotus"


def their_turn(r, stop="STACK"):
    """Passes until Opponent2 has a spell on the stack, or until the game ends or the next turn starts."""
    for _ in range(20):
        if stop in r or "GAME OVER" in r or "TURN 3" in r:
            break
        r = act(r, "pass" if "You have priority" in r.split("--- DECISION")[-1] else "ok")
    return r


HOLD = ("--play", "Island; Snow-Covered Swamp; Underground Sea", "--hand", "Force of Will; Gush")
r = their_turn(practice(*HOLD, "--threat", WIN))
check("Opponent2 tries to win on their turn", "Thassa's Oracle" in r and "active: P2" in r, r)
r = act(r, "pass")
check("and goes on in response to the trigger", "[P2] Demonic Consultation" in r, r)
r = act(act(r, "pass"), "pass")
check("and wins if nobody answers", "P2 Opponent2 has won" in r, r)
r = their_turn(practice(*HOLD, "--threat", WIN))
gush = re.search(r"Gush(#\d+)", r)[1]
r = their_turn(act(r, cast(r, "Force of Will"), "ok", "ok", gush), "TURN 3")
check("an answer stops them", "TURN 3" in r and "GAME OVER" not in r, r)
r = practice("--threat", "Toxic Deluge|2", "--set", "p3battlefield=Grizzly Bears", *HOLD)
r = act(their_turn(r), "pass")
check("they pay for their own spell", re.search(r"Opponent2 \| life 3[0-7]", r), r)
r = practice("--threat", WIN, "--set", "p2hand=Wastes", "--set", "p2life=7")
check("and --set can replace what they hold", re.search(r"Opponent2 \| life 7 \| hand 1 ", r), r)

START = """--seed 1 --hand "Thassa's Oracle; Demonic Consultation" --play "Underground Sea; Island; Swamp"
#405.0 ok pass
"""
END = '#406.0 ok "=Black Lotus" pass pass\n'
ANSWER = f"""--seed 1 --play "{HOLD[1]}" --hand "{HOLD[3]}" --threat "{WIN}"
pass
pass
pass
#405.1 ok ok #406
shows TURN 3
"""
with open(ROOT + "/decks/yuriko/lines.txt", "w") as lines:
    print("# Lines for the check\n# in two lines\n", file=lines)
    print("# Whole\n" + START + END, file=lines)
    print("# Half refused\n" + START.replace("ok pass", "ok nonsense") + END, file=lines)
    print("# Early\n" + START + "shows STACK\n", file=lines)
    print("# Answer\n" + ANSWER, file=lines)
    print("# No answer\n" + ANSWER.replace("#405.1 ok ok #406", "pass\npass\npass"), file=lines)
    print("# Unfinished\n" + START, file=lines)
    print("# Wrong\n" + START + END.replace("#406.0", "#999.0"), file=lines)
r = practice("--replay")
check("a saved line that wins passes", "PASS Whole" in r, r)
check("a line can stop at what it shows", "PASS Early" in r, r)
check("a line can answer a win", "PASS Answer" in r and "FAIL No answer" in r, r)
check("a line that does not win fails", "FAIL Unfinished" in r and "did not end" in r, r)
check("so does one that is refused after others were used", "FAIL Half refused" in r, r)
check("a refused answer fails", "FAIL Wrong" in r and "stopped at: #999.0" in r, r)

LOOP = """--seed 1 --play "Kinnan, Bonder Prodigy; Pili-Pala; Cryptolith Rite"
#503.m0 g
loop 1000 until u:50 #503.m0 g g u #503.m0 g
shows 50U
"""
with open(ROOT + "/decks/kinnan/lines.txt", "w") as lines:
    print("# Mana\n" + LOOP, file=lines)
    print("# Broken\n" + LOOP.replace("g\nshows 50U", "g nonsense\nshows Kinnan"), file=lines)
    print(
        "# Idle\n"
        + LOOP.replace("u:50 #503.m0 g g u #503.m0 g\nshows 50U", "u:50 pass\nshows Kinnan"),
        file=lines,
    )
r = practice("--replay", deck="kinnan")
check("a loop is played again", "PASS Mana" in r, r)
check("a loop that stops early fails", "FAIL Broken" in r and "FAIL Idle" in r, r)

os.mkdir(ROOT + "/decks/questions")
with open(ROOT + "/decks/questions/main.txt", "w") as deck:
    print("[Commander]\n1 Yuriko, the Tiger's Shadow\n[Main]\n90 Island", file=deck)
    cards = [
        "Gifts Ungiven",
        "Smothering Tithe",
        "Mox Diamond",
        "Watery Grave",
        "Birds of Paradise",
    ]
    cards += ["Sol Ring", "Mana Vault", "Lotus Petal", "Llanowar Elves"]
    print("1 " + "\n1 ".join(cards), file=deck)
r = practice(
    *("--hand", "Gifts Ungiven", "--set", "p2battlefield=Island;Island"),
    *("--play", "Smothering Tithe; Mox Diamond; Watery Grave; Birds of Paradise; Island; Island"),
    deck="questions",
)
check("no card asks for anything on the way in", "Cast Gifts Ungiven" in r, r)
r = act(r, cast(r, "Gifts Ungiven"), "p2", "ok", *("=" + card for card in cards[-4:]))
check("an opponent who must pick two cards picks two", len(hand(r)) == 2, r)
r = act(r, "nextturn")
check("an opponent with lands does not pay", r.count("Treasure Token#") >= 3, r)
r = practice(
    *("--hand", "Lotus Petal; Sol Ring", "--play", "Island"),
    *("--set", "p2battlefield=Dreamtide Whale|Counters:TIME=2"),
    deck="questions",
)
r = act(r, cast(r, "Lotus Petal"))
r = act(r, cast(r, "Sol Ring"), "ok")
r = subprocess.run([ROOT + "/table/mtg", "me", "table"], capture_output=True, text=True).stdout
check("an opponent who may proliferate declines", re.search(r"Dreamtide Whale#\d+.*2 Time", r), r)

os.killpg(int(open(f"/tmp/practice-{sys.argv[1]}/pid").read()), signal.SIGKILL)
print("PASS" if all(ok) else "FAIL", flush=True)
sys.exit(not all(ok))
