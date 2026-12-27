"""bot.py SEED SECONDS TOKEN... : one player for each token, all of them making random moves. Port in MTG_PORT."""

import os
import random
import re
import subprocess
import sys
import threading
import time
from collections import Counter

MTG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../table/mtg")
CAN_TAKE_BACK = re.compile("say takeback|add takeback")
rejects = []
codes = {}


def call(token, *args):
    """Runs mtg. act and say quote the answer code of the last prompt."""
    if args[0] in ("act", "say"):
        args = (args[0], codes.get(token, "0000"), *args[1:])
    r = subprocess.run([MTG, token, *args], capture_output=True, text=True).stdout
    if m := re.search(r"^Answer code: (\d+)$", r, re.MULTILINE):
        codes[token] = m[1]
    return r


def talk(prompt):
    if "Nothing was said" in prompt:
        return ["nothing"]  # a talking bot must not repeat a refused answer for ever
    if "say agree" in prompt:
        if "Open request" in prompt:
            return [random.choice(["agree", "agree", "agree", "refuse", "nothing"])]
        return [random.choice(["agree", "agree", "refuse", "nothing", "words"])]
    if CAN_TAKE_BACK.search(prompt):
        return ["takeback", "please"]
    options = [["nothing"], ["nothing"], ["leave"], ["some words"], ["words", "draw"]]
    if hand := re.search(r"YOUR HAND: ([^#\n]+)#", prompt):
        options.append(["show=" + hand[1], "look"])
    return random.choice(options)


def answer_question(d):
    """An answer to a question with a number or a list, or None if the prompt is not one."""
    if m := re.search(r"whole number from (-?\d+) to (\d+)", d):
        low, high = int(m[1]), int(m[2])
        return str(random.randint(low, min(high, low + 4)))
    if m := re.search(r"\((\d+) options, too many to list", d):
        return str(random.randrange(int(m[1])))
    options = re.findall(r"^  (\d+): ", d, re.MULTILINE) or re.findall(
        r"(?:^  |; )(\d+) ", d, re.MULTILINE
    )
    if m := re.search(r"Answer with (\d+)( to (\d+))? numbers", d):
        n = random.randint(int(m[1]), int(m[3] or m[1]))
        return ",".join(random.sample(options, n)) or "none"
    if "Answer with one number" in d:
        return random.choice(options)
    return None


def choose(prompt):
    d = prompt.split("--- DECISION")[-1]
    if a := answer_question(d):
        return a
    if "You have priority" in d:
        actions = re.findall(r"^  (#\d+\.\d+) ", d, re.MULTILINE)
        if actions and random.random() < 0.75:
            return random.choice(actions)
        return random.choice(
            ["pass", "pass", "pass", "resolve", "yield", "ignore", "endstep", "nextturn"]
        )
    if "keep your hand" in d:
        return "ok"
    can_ok, can_cancel = "  ok =" in d, "  cancel =" in d
    if "Sources:" in d:
        if can_ok:
            return "ok"
        sources = re.findall(r"(#\d+(?:\.m\d+)?) ", d.split("Sources:")[1])
        if sources and random.random() < 0.7:
            return random.choice(sources)
        return "cancel" if can_cancel else random.choice(list("wubrgc") + sources)
    if "  ok = finish declaring" in d and random.random() < 0.5:
        return "ok"
    listed = re.findall(r"^  (#\d+|p\d|s\d+) ", d, re.MULTILINE)
    options = ["ok"] * can_ok + ["cancel"] * can_cancel
    if listed:
        options += [random.choice(listed)] * 2
    return random.choice(options or ["ok"])


def play(token):
    r = call(token, "wait")
    moves = silent = 0
    while "GAME OVER" not in r:
        silent = 0 if r.strip() else silent + 1
        if silent > 3:
            print(token, "server gone")
            break
        rejects.extend(line[:200] for line in r.split("\n") if line.startswith("!!"))
        if "Answer code:" not in r:
            r = call(token, "wait")
            continue
        chatty = random.random() < (0.3 if CAN_TAKE_BACK.search(r) else 0.03)
        if "--- TABLE TALK ---" in r or chatty:
            r = call(token, "say", *talk(r))
        else:
            r = call(token, "act", choose(r))
        moves += 1
    print(token, moves, r[:200], flush=True)


if __name__ == "__main__":
    random.seed(int(sys.argv[1]))
    end = time.time() + float(sys.argv[2])
    threads = [threading.Thread(target=play, args=(t,), daemon=True) for t in sys.argv[3:]]
    for t in threads:
        t.start()
    for t in threads:
        t.join(max(0, end - time.time()))
    print(Counter(re.sub(r"#\d+(\.\d+)?", "#", x) for x in rejects).most_common(12), flush=True)
    os._exit(0)  # do not wait for calls that are still open
