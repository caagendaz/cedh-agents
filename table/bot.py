import subprocess, random, re, sys, threading, os

MTG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mtg")
random.seed(int(sys.argv[1]))
toks = sys.argv[2:]
rejects = []


def call(*a):
    return subprocess.run([MTG, *a], capture_output=True, text=True, start_new_session=True).stdout


CAN = re.compile("say takeback|add takeback")


def talk(t):
    if "Nothing was said" in t:
        return ["nothing"]  # a talking bot must not repeat a refused answer for ever
    if "say agree" in t and "Open request" in t:
        return [random.choice(["agree", "agree", "agree", "refuse", "nothing"])]
    if "say agree" in t and os.environ.get("NODRAW"):
        return ["refuse"]
    if "say agree" in t:
        return [random.choice(["agree", "agree", "refuse", "nothing", "words"])]
    h = re.findall(r"YOUR HAND: ([^#\n]+)#", t)
    o = [["nothing"], ["nothing"], ["leave"], ["some words"], ["words", "draw"]]
    if CAN.search(t):
        return ["takeback", "please"]
    if h:
        o.append(["show=" + h[0], "look"])
    return random.choice(o)


def choose(t):
    d = t.split("--- DECISION")[-1]
    ls = d.split("\n")
    if "whole number" in d:
        m = re.search(r"from (-?\d+) to (\d+)", d)
        return [str(random.randint(int(m[1]), min(int(m[2]), int(m[1]) + 4)))]
    if "too many to list" in d:
        return ["=Storm Crow"]
    opts = [re.match(r"  (\d+): ", l)[1] for l in ls if re.match(r"  (\d+): ", l)] or re.findall(
        r"(?:^  |; )(\d+) ", d, re.M
    )
    m = re.search(r"Answer with (\d+)( to (\d+))? numbers", d)
    if m:
        lo = int(m[1])
        hi = int(m[3] or lo)
        n = random.randint(lo, hi)
        return [",".join(random.sample(opts, n)) or "none"]
    if "Answer with one number" in d:
        return [random.choice(opts)]
    if "coin toss" in d:
        return ["p1"]
    if "You have priority" in d and os.environ.get("PASSIVE"):
        return ["done" if "  done = " in d else "pass"]
    if "keep your hand" in d or os.environ.get("PASSIVE") and "  ok =" in d:
        return ["ok"]
    if "You have priority" in d:
        a = [l.split()[0] for l in ls if re.match(r"  #\d+\.\d+ ", l) and "engine thinks" not in l]
        if a and random.random() < 0.75:
            return [random.choice(a)]
        p = "done" if "  done = " in d else "pass"
        return [
            random.choice([p, p, "resolve", "yield"] if p == "pass" else [p, p, p, "yield", "pass"])
        ]
    if "Sources:" in d:
        if "  ok =" in d:
            return ["ok"]
        src = re.findall(r"(#\d+(?:\.m\d+)?) ", d.split("Sources:")[1])
        return (
            [random.choice(src)]
            if src and random.random() < 0.7
            else ["cancel"]
            if "  cancel" in d
            else [random.choice(list("wubrgc") + src)]
        )
    if "  ok = finish declaring" in d and random.random() < 0.5:
        return ["ok"]
    a = re.findall(r"^  ((?:#\d+|p\d|s\d+)) ", d, re.M)
    c = []
    if "  ok =" in d:
        c.append("ok")
    if a:
        c += [random.choice(a)] * 2
    if "  cancel =" in d:
        c.append("cancel")
    return [random.choice(c or ["ok"])]


def run(t):
    r = call(t, "wait")
    n = 0
    bad = 0
    while "GAME OVER" not in r:
        bad = 0 if r.strip() else bad + 1
        if bad > 3:
            print(t, "server gone")
            break
        if "STILL WAITING" in r or "not your decision" in r or not r.strip():
            r = call(t, "wait")
            continue
        for l in r.split("\n"):
            if l.startswith("!!"):
                rejects.append(l[:200])
        if "--- TABLE TALK ---" in r:
            r = call(t, "say", *talk(r))
            n += 1
            continue
        if random.random() < float(
            os.environ.get("TAKE", ".3") if CAN.search(r) else os.environ.get("TALK", ".03")
        ):
            r = call(t, "say", *talk(r))
            n += 1
            continue
        a = choose(r)
        r = call(t, "act", *a)
        n += 1
    print(t, n, r[:200], flush=True)


import time

END = time.time() + float(os.environ.get("BOTSEC", "45"))
th = [threading.Thread(target=run, args=(t,), daemon=True) for t in toks]
[x.start() for x in th]
[x.join(max(0, END - time.time())) for x in th]
from collections import Counter

print(Counter(re.sub(r"#\d+(\.\d+)?", "#", x) for x in rejects).most_common(12))

os._exit(0)
