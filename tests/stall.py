"""stall.py PORT [CLASSES] : on a slow machine, Forge opens a prompt some time before it shows it. No agents are used."""

import re
import sys
import threading

from drv import *

port = int(sys.argv[1])
cls = sys.argv[2] if len(sys.argv) > 2 else CP
t = T(port, "win.state", cls, opts=["-DdevStallMs=30", "-DmaxTurns=2"])
ok = []
end = {}  # what each player was told last


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-2500:], flush=True)


def seat(i):
    r = t.wait(i)
    while r and "GAME OVER" not in r:
        m = i == 0 and re.search(r"^  (#\d+\.0)  Cast Thassa's Oracle", r, re.MULTILINE)
        r = t.act(i, *([m[1], "ok"] if m else passive(r)))
    end[i] = r


threads = [threading.Thread(target=seat, args=(i,), daemon=True) for i in range(4)]
for x in threads:
    x.start()
for x in threads:
    x.join(60)
log = open(t.out + "/transcript.log").read()

check("the ok after a spell pays for it", "is not available now" not in log, log)
check("the spell wins the game", "Winner: P0 RogThras" in end.get(0, ""), end)
check("no faults", not re.search("HARNESS|TIMED|ngine error|CHECK FAILED", log), log)
print("PASS" if all(ok) else "FAIL", flush=True)
t.close()
os._exit(0 if all(ok) else 1)
