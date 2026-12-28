#!/usr/bin/env python3
"""practice.py DECK [--seed N] [--hands N | --replay [NAME] | --hand CARDS --play CARDS ...] : one deck alone at a table.

Plain, it opens a game with an opening hand to keep or mulligan. The three opponents play nothing and answer nothing.
With any of the zone options, it opens in the main phase of the deck's own turn, with those cards in those zones.
Then play with `table/mtg me act CODE ANSWER...`. A new run closes the last table.

--threat "Thassa's Oracle; Demonic Consultation|=Black Lotus" lets Opponent2 try to win on their next turn, so that you
can practice an answer. They hold these cards and six Mana Confluences, and cast them in this order, each one as soon as
they may, also in response to you. After | come their answers to what the card asks, as in "Ad Nauseam|ok|ok|ok" for
three more cards. A --set line for p2 replaces their hand or lands. Pass once without an answer first: if they do not
win then, stopping them proves nothing.

--replay plays the lines in decks/DECK/lines.txt and says which of them still work. An empty line ends each one:

    # Oracle with Demonic Consultation
    --seed 1 --hand "Thassa's Oracle; Demonic Consultation" --play "Underground Sea; Island; Swamp"
    #405.0 ok pass
    #406.0 ok "=Black Lotus" pass pass

First its name, then the options that open its position, then the answers, one line for each act. The line works if every
answer is accepted and the deck wins, or if the last prompt has the text of a final line such as `shows floating 300G`.
Leave out what you `say` in table talk, because a replay says nothing by itself.

Run it in a container of its own, never in the container of a game. The skill deck-to-guide says how."""

import argparse
import os
import random
import re
import shlex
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
# Forge reads any key that ends in "hand" as a hand, and so on, so this lists the keys that cannot add cards to the deck
SET = r"(turn|activeplayer|activephase|p1(life|counters|landsplayed|manapool)|p[234][a-z]+)=.*"
OPPONENTS = ("p2", "p3", "p4")  # their tokens. The deck's own is "me"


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
    if re.search(r"^  cancel = (No|Cancel|do not pay)\b", question, re.MULTILINE):
        return "cancel"
    if "  ok =" in question:
        return "ok"
    if lowest := re.search(r"whole number from (-?\d+)", question):
        return lowest[1]
    if picks := re.search(r"Answer with (\d+)(?: to \d+)? numbers", question):
        return ",".join(map(str, range(int(picks[1])))) or "none"
    if "or none" in question:
        return "none"
    if "Answer with one number" in question:
        return "1" if re.search(r"^  1: No$", question, re.MULTILINE) else "0"
    chosen = re.findall(r"#\d+|p\d", "".join(re.findall(r"chosen so far.*", question)))
    listed = re.findall(r"^  (#\d+|p\d)", question, re.MULTILINE)
    return next((x for x in listed if x not in chosen), "cancel")


def read_threat(text):
    """The cards of --threat in order, each with the answers to what it asks."""
    steps = (step.split("|") for step in (text or "").split(";") if step.strip())
    return [(name.strip(), [a.strip() for a in answers]) for name, *answers in steps]


def threaten(prompt, main, steps, answers):
    """The next answer of the opponent who tries to win, on their own turn. They cast only in a main phase."""
    question = prompt.split("--- DECISION")[-1]
    if "You have priority" in question:
        spell = (
            main
            and steps
            and re.search(
                rf"^  (#\d+\.\d+)  Cast {re.escape(steps[0][0])}\b", question, re.MULTILINE
            )
        )
        if not spell:
            return "pass"
        answers[:] = steps.pop(0)[1]
        return spell[1]
    if "Pay Mana Cost" in question or re.search(r"Pay \d+ life\?", question):
        return "ok"
    return answers.pop(0) if answers else passive(prompt)


def play_opponent(token, threat):
    steps, answers, mine, main = read_threat(threat), [], False, False
    prompt = mtg(token, "wait")
    while prompt and "GAME OVER" not in prompt:
        if turn := re.search(r"^TURN \d+ - active: (P\d) - (.*)", prompt, re.MULTILINE):
            mine, main = turn[1] == token.upper(), turn[2].startswith("Main phase")
        if not code(prompt):
            prompt = mtg(token, "wait")
        elif "--- TABLE TALK ---" in prompt:
            prompt = mtg(token, "say", code(prompt)[1], "nothing")
        else:
            trying = threat and mine
            answer = threaten(prompt, main, steps, answers) if trying else passive(prompt)
            prompt = mtg(token, "act", code(prompt)[1], answer)


def read_deck(name):
    path = ROOT / f"decks/{name}/main.txt"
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


def for_forge(line):
    """The line of a game state as Forge reads it. It calls the players p0 to p3, and everybody here p1 to p4."""
    return re.sub(r"^(activeplayer=)?p([1-4])", lambda m: f"{m[1] or ''}p{int(m[2]) - 1}", line)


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
    lines = ["turn=5", "activeplayer=p1", "activephase=MAIN1"]
    lines += [
        "p1life=40",
        "p1command=" + ";".join(f"{name}|IsCommander" for name in command),
        "p1battlefield=" + ";".join(zones["play"]),
        "p1hand=" + ";".join(zones["hand"]),
        "p1graveyard=" + ";".join(zones["graveyard"]),
        "p1exile=" + ";".join(zones["exile"]),
        "p1library=" + ";".join(zones["top"] + library),
    ]
    threat = [name for name, _ in read_threat(args.threat)]
    for p in OPPONENTS:
        cards = threat if threat and p == "p2" else ["Wastes"] * 7
        lines += [f"{p}life=40", f"{p}hand=" + ";".join(cards)]
        if cards is threat:
            lines.append(f"{p}battlefield=" + ";".join(["Mana Confluence"] * 6))
        lines.append(f"{p}library=" + ";".join(["Wastes"] * 85))
    for line in args.set:
        if not re.fullmatch(SET, line):
            sys.exit(
                f"{line}: not a line --set takes. The deck's own cards have options, which check them."
            )
    return [for_forge(line) for line in lines + args.set]


def open_practice(args):
    """Opens the table and returns the first prompt."""
    zones = args.set or args.threat or any(getattr(args, zone) for zone in ZONES)
    state = position(args, *read_deck(args.deck)) if zones else None
    open_table(args.deck, args.seed, state, args.threat)
    prompt = mtg("me", "wait")
    while "STILL WAITING" in prompt:
        prompt = mtg("me", "wait")
    if zones:  # the position replaces the opening hand
        prompt = mtg("me", "act", code(prompt)[1], "ok")
    return prompt


def play_line(args, answers):
    """Returns the last prompt, and the first answer that the table refused or that came after the end."""
    prompt = open_practice(args)
    for answer in answers:
        if not code(prompt):
            return prompt, answer
        prompt = mtg("me", "act", code(prompt)[1], *shlex.split(answer))
        while "STILL WAITING" in prompt or "--- TABLE TALK ---" in prompt:
            talk = "--- TABLE TALK ---" in prompt
            prompt = mtg("me", "say", code(prompt)[1], "nothing") if talk else mtg("me", "wait")
        ends = re.findall(r"^NOTE: LOOP by P1 ended after (.*)", prompt, re.MULTILINE)
        finished = all(re.search("is reached|all repetitions are done", end) for end in ends)
        if not finished or re.search("^!!", prompt, re.MULTILINE):
            return prompt, answer
    return prompt, None


def replay(deck, wanted):
    """Plays the saved lines whose name contains wanted. Returns whether all of them work."""
    path = ROOT / f"decks/{deck}/lines.txt"
    if not path.is_file():
        sys.exit(f"{path} does not exist. See --help for its format.")
    results = []
    for block in re.split(r"\n\s*\n", path.read_text(encoding="utf-8").strip()):
        if re.fullmatch(r"(#( .*)?\n?)*", block):  # a comment, or an empty file
            continue
        if block.count("\n") < 2:
            sys.exit(f"{block}: needs a name, options and answers, each on its own line")
        name, options, *answers = block.splitlines()
        if wanted.lower() not in name.lower():
            continue
        args = parser.parse_args([deck, *shlex.split(options)])
        if args.seed is None:
            sys.exit(f"{name}: needs --seed, or its cards get other numbers each time")
        goal = "Me has won"
        if answers[-1].startswith("shows "):
            goal = answers.pop().removeprefix("shows ")
        prompt, refused = play_line(args, answers)
        works = not refused and goal in prompt
        results.append(works)
        print("PASS" if works else "FAIL", name.removeprefix("# "), flush=True)
        if not works:
            print(f"stopped at: {refused}" if refused else f'did not end with "{goal}"')
            print(prompt[-3000:])
    if not results:
        sys.exit(f"{path} has no line with this name: {wanted}")
    return all(results)


def table_runs():
    return bool(
        subprocess.run(["pgrep", "-f", f"MtgTable {PORT}"], capture_output=True, check=False).stdout
    )


def open_table(name, seed, state, threat):
    if PID.exists():
        try:
            os.killpg(int(PID.read_text()), signal.SIGKILL)
        except ProcessLookupError:
            pass
        PID.unlink()
        for _ in range(300):  # a killed table takes a moment to go away
            if not table_runs():
                break
            time.sleep(0.1)
    if table_runs():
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
    command += [OUT / "logs", ROOT / "decks", *seats]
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
        threatens = ["--threat", threat] if threat and p == "p2" else []
        subprocess.Popen(
            [sys.executable, __file__, name, "--opponent", p, *threatens],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )


parser = argparse.ArgumentParser(
    description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
)
parser.add_argument("deck")
parser.add_argument("--seed", type=int)
parser.add_argument("--hands", type=int, help="only print this many opening hands of seven cards")
parser.add_argument("--replay", nargs="?", const="", metavar="NAME", help="play the saved lines")
parser.add_argument("--hand", help='cards, as "Sol Ring; Island"')
parser.add_argument("--play", help='cards on the battlefield, as "Island|Tapped; Sol Ring"')
parser.add_argument("--graveyard")
parser.add_argument("--exile")
parser.add_argument("--top", help="cards on top of the library, first one first")
parser.add_argument("--set", action="append", default=[], help="any line of a Forge game state")
parser.add_argument("--threat", metavar="CARDS", help="Opponent2 casts these on their next turn")
parser.add_argument("--opponent", help=argparse.SUPPRESS)
args = parser.parse_args()

if args.opponent:
    play_opponent(args.opponent, args.threat)
    sys.exit()
if args.replay is not None:
    sys.exit(not replay(args.deck, args.replay))
if args.seed is None:
    args.seed = random.randrange(10**6)
print("seed", args.seed)
if args.hands:
    dealer = random.Random(args.seed)
    _, main = read_deck(args.deck)
    for i in range(args.hands):
        print(f"{i + 1}. " + "; ".join(sorted(dealer.sample(main, 7))))
    sys.exit()
print(open_practice(args))
