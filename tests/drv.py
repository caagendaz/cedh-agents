import glob
import os
import re
import signal
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORGE = os.environ.get("FORGE_DIR", ROOT + "/forge")
os.makedirs("/tmp/cedh-tests", exist_ok=True)
CP = ROOT + "/build/classes"
JAR = glob.glob(FORGE + "/forge-gui-desktop/target/*-jar-with-dependencies.jar")[0]


class T:
    def __init__(s, port, state, cls=CP, opts=(), quiet=False):
        s.port = port
        s.quiet = quiet  # every seat says nothing in table talk
        s.out = f"/tmp/cedh-tests/t{port}"
        subprocess.run(["rm", "-rf", s.out])
        s.toks = ["a0", "a1", "a2", "a3"]
        n = ["rog-thras", "blue-farm", "rog-si", "yuriko"]
        s.j = subprocess.Popen(
            [
                "java",
                "-Djava.awt.headless=true",
                "-Dlinger=12000",
                "-Dseed=1",  # the same opening hands every time
                "-DdevState=" + os.path.join(ROOT, "tests", state),
                *opts,
                "-Xmx3g",
                "-cp",
                cls + ":" + JAR,
                "MtgTable",
                str(port),
                s.out,
                ROOT + "/league/decks",
            ]
            + [
                f"{d}:{m}:a{i}"
                for i, (d, m) in enumerate(zip(n, ["RogThras", "BlueFarm", "RogSi", "Yuriko"]))
            ],
            cwd=FORGE + "/forge-gui",
            stdout=open(s.out + ".log", "w"),
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        for _ in range(90):
            time.sleep(0.5)
            log = open(s.out + ".log").read()
            if "table open" in log or s.j.poll() is not None:
                break
        if "table open" not in log:
            s.close()
            sys.exit("The table did not open:\n" + log[-3000:])
        s.log = []
        s.codes = {}
        s.closed = False

    def call(s, i, cmd, *a, code=None):  # act and say quote the code of the last prompt
        if s.closed:  # the next table may use the same port
            return ""
        if cmd in ("act", "say"):
            a = (code or s.codes.get(i, "0000"), *a)
        r = subprocess.run(
            [ROOT + "/table/mtg", f"a{i}", cmd, *a],
            capture_output=True,
            text=True,
            env={**os.environ, "MTG_PORT": str(s.port)},
        ).stdout
        if m := re.search(r"^Answer code: (\d+)$", r, re.MULTILINE):
            s.codes[i] = m[1]
        if s.quiet and "--- TABLE TALK ---" in r:
            return s.call(i, "say", "nothing")
        return r

    def wait(s, i):
        r = s.call(i, "wait")
        while "STILL WAITING" in r:
            r = s.call(i, "wait")
        return r

    def act(s, i, *a):
        r = s.call(i, "act", *a)
        while "STILL WAITING" in r:
            r = s.call(i, "wait")
        return r

    def opp(s, i, f):  # background player: f(prompt)->answers
        def run():
            r = s.wait(i)
            while r and "GAME OVER" not in r:
                if "Answer code:" not in r:
                    r = s.wait(i)
                    continue
                a = f(r)
                s.log.append((i, time.time(), r, a))
                "LOOP" in r + " ".join(a) and print(i, r[-1500:], a, flush=True)
                "proposes" in r and print(i, r[-1800:], a, flush=True)
                r = s.act(i, *a)

        t = threading.Thread(target=run, daemon=True)
        t.start()

    def game_log(s):
        """The public log. The table writes it just after the players hear of the end, and result.txt after it."""
        for _ in range(50):
            if os.path.exists(s.out + "/result.txt"):
                break
            time.sleep(0.2)
        return open(s.out + "/game.log").read()

    def close(s):
        s.closed = True
        try:
            os.killpg(s.j.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def passive(r):
    d = r.split("--- DECISION")[-1]
    if "proposes a shortcut" in d:
        return os.environ.get(
            "VOTE" + d[d.find("--") + 0 : 0], os.environ.get("VOTE", "agree")
        ).split()
    if "You have priority" in d:
        return ["resolve" if "| resolve" in d else "pass"]
    if "ORDER MATTERS" in d:
        return ["ok"]
    if "Answer with one number" in d:
        return ["1" if "Yes" in d and "No" in d else "0"]
    if "  ok =" not in d:
        chosen = re.findall(r"#\d+", "".join(re.findall(r"chosen so far.*", d)))
        left = [x for x in re.findall(r"^  (#\d+|p\d)", d, re.MULTILINE) if x not in chosen]
        return left[:1] or ["cancel"]
    return ["ok"]


def ids(txt):
    m = {}
    for n, i in re.findall(r"([A-Z][A-Za-z',\- ]+?)#(\d+)", txt):
        m.setdefault(n.strip(), "#" + i)
    return m
