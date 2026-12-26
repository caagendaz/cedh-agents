#!/usr/bin/env python3
"""practice.py DECK [--seed N] [--hands N | --hand CARDS --play CARDS ...] : one deck alone at a table, to try it out.

Plain, it opens a game with an opening hand to keep or mulligan. The three opponents play nothing and answer nothing.
With any of the zone options, it opens in the main phase of the deck's own turn, with those cards in those zones.
Then play with `table/mtg me act CODE ANSWER...`. A new run closes the last table.

Run it in a container of its own, never in the container of a game. The skill deck-to-guide says how."""

import argparse
import os
import random
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FORGE = Path(os.environ.get("FORGE_DIR", ROOT / "forge"))
PORT = os.environ.get("MTG_PORT", "8099")
OUT = Path(f"/tmp/practice-{PORT}")
PID = OUT / "pid"
ZONES = ("hand", "play", "graveyard", "exile", "top")
OPPONENTS = ("p1", "p2", "p3")  # their tokens. The deck's own is "me"


def mtg(token, *args):
    return subprocess.run(
        [ROOT / "table/mtg", token, *args], capture_output=True, text=True, check=False
    ).stdout


def code(prompt):
    return re.search(r"^Answer code: (\d+)$", prompt, re.MULTILINE)


def passive(prompt):
    """The answer of a player who does nothing: passes, declines, agrees to loops, and else picks what is listed first."""
    question = prompt.split("--- DECISION")[-1]
    if "You have priority" in question:
        return "nextturn"
    if "proposes a shortcut" in question:
        return "agree"
    if "  cancel = No" in question or "Pay Mana Cost" in question:
        return "cancel"
    if "  ok =" in question:
        return "ok"
    if lowest := re.search(r"whole number from (-?\d+)", question):
        return lowest[1]
    if picks := re.search(r"Answer with (\d+)(?: to \d+)? numbers", question):
        return ",".join(map(str, range(int(picks[1])))) or "none"
    if "Answer with one number" in question:
        return "1" if re.search(r"^  1: No$", question, re.MULTILINE) else "0"
    chosen = re.findall(r"#\d+|p\d", "".join(re.findall(r"chosen so far.*", question)))
    listed = re.findall(r"^  (#\d+|p\d)", question, re.MULTILINE)
    return next((x for x in listed if x not in chosen), "cancel")


def play_opponent(token):
    prompt = mtg(token, "wait")
    while prompt and "GAME OVER" not in prompt:
        if not code(prompt):
            prompt = mtg(token, "wait")
        elif "--- TABLE TALK ---" in prompt:
            prompt = mtg(token, "say", code(prompt)[1], "nothing")
        else:
            prompt = mtg(token, "act", code(prompt)[1], passive(prompt))


def read_deck(name):
    path = ROOT / f"league/decks/{name}.txt"
    if not path.is_file():
        sys.exit(f"{path} does not exist. Import the deck with scripts/new_deck.py first.")
    commanders, main, cards = [], [], []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("["):
            cards = commanders if line == "[Commander]" else main
        elif line and not line.startswith("#"):
            count, card = line.split(" ", 1)
            cards += [card] * int(count)
    return commanders, main


def position(args, commanders, main):
    """The lines of a Forge game state. Every card must be in the deck, so that a line cannot use one that it lacks."""
    command, library, zones = list(commanders), list(main), {}
    for zone in ZONES:
        zones[zone] = []
        for entry in filter(None, (x.strip() for x in (getattr(args, zone) or "").split(";"))):
            name, *details = (x.strip() for x in entry.split("|"))
            if name in library:
                library.remove(name)
            elif name in command:
                command.remove(name)
                details.append("IsCommander")
                print(
                    f"{name} starts outside the command zone, as if it had never been cast: no tax."
                )
            else:
                sys.exit(f"{name}: not in the deck, or used twice. Copy names from the decklist.")
            if zone == "play":  # else Forge asks for its choices halfway through the setup
                details.append("NoETBTrigs")
            zones[zone].append("|".join([name, *details]))
    random.Random(args.seed).shuffle(library)
    lines = ["turn=5", "activeplayer=p0", "activephase=MAIN1"]
    lines += [
        "p0life=40",
        "p0command=" + ";".join(f"{name}|IsCommander" for name in command),
        "p0battlefield=" + ";".join(zones["play"]),
        "p0hand=" + ";".join(zones["hand"]),
        "p0graveyard=" + ";".join(zones["graveyard"]),
        "p0exile=" + ";".join(zones["exile"]),
        "p0library=" + ";".join(zones["top"] + library),
    ]
    for p in OPPONENTS:
        lines += [f"{p}life=40", f"{p}hand=" + ";".join(["Wastes"] * 7)]
        lines.append(f"{p}library=" + ";".join(["Wastes"] * 85))
    for line in args.set:
        if re.match(r"p0(command|battlefield|play|hand|graveyard|exile|library)=", line):
            sys.exit(f"{line}: use the options for the deck's own zones, which check the cards.")
    return lines + args.set


def open_table(name, seed, state):
    if PID.exists():
        try:
            os.killpg(int(PID.read_text()), signal.SIGKILL)
        except ProcessLookupError:
            pass
        PID.unlink()
    if subprocess.run(["pgrep", "-f", f"MtgTable {PORT}"], capture_output=True, check=False).stdout:
        sys.exit("A game is open in this container. Practice in a container of its own.")
    subprocess.run(["rm", "-rf", OUT], check=True)
    OUT.mkdir()
    opponent = OUT / "opponent.txt"
    opponent.write_text("[Commander]\n1 Isamaru, Hound of Konda\n[Main]\n99 Plains\n")
    options = [f"-Dseed={seed}", "-DseatTimeoutMs=86400000", "-DtimeLimitMs=86400000"]
    if state:
        (OUT / "position.state").write_text("\n".join(state) + "\n", encoding="utf-8")
        options.append(f"-DdevState={OUT}/position.state")
    jar = next((FORGE / "forge-gui-desktop/target").glob("*-jar-with-dependencies.jar"))
    seats = [f"{name}:Me:me"] + [f"{opponent}:Opponent{p[1]}:{p}" for p in OPPONENTS]
    command = ["java", "-Djava.awt.headless=true", *options, "-Xmx3g"]
    command += ["-cp", f"{ROOT}/build/classes:{jar}", "MtgTable", PORT]
    command += [OUT / "logs", ROOT / "league/decks", *seats]
    log = OUT / "stdout.txt"
    with log.open("w") as output:
        table = subprocess.Popen(
            command,
            cwd=FORGE / "forge-gui",
            stdout=output,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    PID.write_text(str(table.pid))
    for _ in range(180):
        time.sleep(0.5)
        if "table open" in log.read_text() or table.poll() is not None:
            break
    if "table open" not in log.read_text():
        sys.exit("The table did not open:\n" + log.read_text()[-3000:])
    for p in OPPONENTS:
        subprocess.Popen(
            [sys.executable, __file__, name, "--opponent", p],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )


parser = argparse.ArgumentParser(
    description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
)
parser.add_argument("deck")
parser.add_argument("--seed", type=int, default=random.randrange(10**6))
parser.add_argument("--hands", type=int, help="only print this many opening hands of seven cards")
parser.add_argument("--hand", help='cards, as "Sol Ring; Island"')
parser.add_argument("--play", help='cards on the battlefield, as "Island|Tapped; Sol Ring"')
parser.add_argument("--graveyard")
parser.add_argument("--exile")
parser.add_argument("--top", help="cards on top of the library, first one first")
parser.add_argument("--set", action="append", default=[], help="any line of a Forge game state")
parser.add_argument("--opponent", help=argparse.SUPPRESS)
args = parser.parse_args()

if args.opponent:
    play_opponent(args.opponent)
    sys.exit()
commanders, main = read_deck(args.deck)
print("seed", args.seed)
if args.hands:
    dealer = random.Random(args.seed)
    for i in range(args.hands):
        print(f"{i + 1}. " + "; ".join(sorted(dealer.sample(main, 7))))
    sys.exit()
zones = args.set or any(getattr(args, zone) for zone in ZONES)
open_table(args.deck, args.seed, position(args, commanders, main) if zones else None)
prompt = mtg("me", "wait")
while "STILL WAITING" in prompt:
    prompt = mtg("me", "wait")
if zones:  # the position replaces the opening hand
    prompt = mtg("me", "act", code(prompt)[1], "ok")
print(prompt)
