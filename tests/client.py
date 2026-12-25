"""client.py PORT [CLASSES] : checks commands sent from one open shell, text the client must not change, and a crash of the engine. No agents are used."""

import re
import sys
import threading
import urllib.request

from drv import *

port = int(sys.argv[1])
cls = sys.argv[2] if len(sys.argv) > 2 else CP
L = ["turn=5", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]
for i in range(4):
    L += [f"p{i}life=40", f"p{i}battlefield=Island;Island;Island", f"p{i}hand="]
    L += [f"p{i}library=" + ";".join(["Island"] * 20)]
L[6] = "p0hand=Sol Ring;Opt"
st = f"/tmp/cedh-tests/client{port}.state"
open(st, "w").write("\n".join(L) + "\n")
t = T(port, st, cls, opts=["-DmaxTurns=6"])
ok = []


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-1500:], flush=True)


def shell(cmd, *a):
    """Sends a command the way one shell that stays open does: always under the same name."""
    q = urllib.request.Request(
        f"http://127.0.0.1:{port}/a0/{cmd}", "\n".join(a).encode(), {"X-Shell": "open"}
    )
    return urllib.request.urlopen(q, timeout=120).read().decode()


def seat(i):
    r = t.wait(i)
    while r and "GAME OVER" not in r:
        if "say nothing" in r.split("--- DECISION")[-1]:
            r = t.call(i, "say", "nothing")
        elif "--- DECISION" in r:
            r = t.act(i, *passive(r))
        else:
            r = t.wait(i)


for i in (1, 2, 3):
    threading.Thread(target=seat, args=(i,), daemon=True).start()
r = t.wait(0)
while "You have priority" not in r:
    r = t.act(0, *passive(r))

r2 = t.call(0, "say", "shall", "we", "draw")
check("a sentence without quotes proposes nothing", "one pair of double quotes" in r2, r2)
t.call(0, "say", "@P2 please counter that")
t.call(0, "note", "@P1 is bluffing")
log = open(t.out + "/transcript.log").read()
check("text that starts with @ arrives", "@P2 please" in log and "@P1 is bluffing" in log, log)

shell("say", "hello")
r = shell("act", "pass")
check("an act chained to a say is refused", "came from the same command" in r, r)
time.sleep(1.3)
r = shell("act", re.search(r"(#\d+\.\d+)  Cast Sol Ring", t.call(0, "table") + r)[1])
check("an open shell can act after a say", "came from the same command" not in r, r)
if "Pay Mana" in r:
    r = shell("act", "ok")
r = shell("act", "resolve") if "| resolve" in r else r
r = shell("act", "pass")
check("a pass chained to a spell is refused", "Not passed" in r, r)
time.sleep(1.3)
r = shell("act", "pass")
check("an open shell can pass later", "Not passed" not in r, r)
t.close()

# The position is set up on the game thread, so a position that cannot be read stops the engine.
open(st, "w").write("turn=5\nactiveplayer=p0\nactivephase=NOSUCHPHASE\n")
t = T(port, st, cls)
r = ""
for i in range(4):
    threading.Thread(target=seat, args=(i,), daemon=True).start()
for _ in range(40):
    time.sleep(0.5)
    if os.path.exists(t.out + "/result.txt"):
        r = open(t.out + "/result.txt").read()
        break
check("an engine crash ends the game without a result", r.startswith("Aborted"), r)
check("nobody is given a draw for it", r and "OUTCOME" not in r, r)
log = open(t.out + "/transcript.log").read()
check("the crash counts as a fault", "HARNESS ERROR" in log, log)
t.close()
print("PASS" if all(ok) else "FAIL", flush=True)
os._exit(0 if all(ok) else 1)
