"""client.py PORT [CLASSES] : checks answer codes, text the client must not change, and a crash of the engine. No agents are used."""

import re
import sys
import threading

from drv import *

port = int(sys.argv[1])
cls = sys.argv[2] if len(sys.argv) > 2 else CP
L = ["turn=5", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]
for i in range(4):
    L += [f"p{i}life=40", f"p{i}battlefield=Island;Island;Island", f"p{i}hand="]
    L += [f"p{i}library=" + ";".join(["Island"] * 20)]
L[6] = "p0hand=Sol Ring;Opt;Ornithopter;Memnite"
st = f"/tmp/cedh-tests/client{port}.state"
open(st, "w").write("\n".join(L) + "\n")
t = T(port, st, cls, opts=["-DmaxTurns=2"])
ok = []


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-1500:], flush=True)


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

NO = "Not used: that is not the answer code"
r = t.wait(0)
code = t.codes[0]
check("wait gives the same prompt and code again", t.wait(0) == r and code in r, r)
r = t.call(0, "act", "pass", code="#12.0")
check("an act without a code is refused", NO in r, r)
r = t.call(0, "say", "hello", code="0000")
check("a say with a wrong code is refused", NO in r, r)
r = t.act(0, "loop", "2", "pass")
check("a mistake does not use up the code", "same answer code still works" in r, r)
r = t.call(0, "say", "hello")
check("say brings the prompt back with a new code", t.codes[0] != code and "DECISION" in r, r)
r = t.call(0, "act", "pass", code=code)
check("the code from before the talk is refused", NO in r, r)
ring = re.search(r"(#\d+\.\d+)  Cast Sol Ring", t.wait(0))[1]
code = t.codes[0]
out = []
both = [
    threading.Thread(target=lambda: out.append(t.call(0, "act", ring, "ok", code=code)))
    for _ in "12"
]
for x in both:
    x.start()
for x in both:
    x.join()
check("of two acts with one code only one is used", sum(NO in x for x in out) == 1, out)


# In games 7 and 11 a pilot sent one pass too many after a spell. It ended the main phase, and the win was gone.
def cast(name):
    return re.search(r"(#\d+\.\d+)  Cast " + name, t.wait(0))[1]


def in_main(r):
    return "Main phase, precombat" in r.split("TURN ")[-1] and "(moves to the next step)" in r


r = t.act(0, cast("Ornithopter"), "pass", "pass")
check("an extra pass in one answer is refused", "pass was not used" in r, r)
check("and does not end the main phase", in_main(r), r)
a = cast("Memnite")
code = t.codes[0]
r = t.act(0, a)
check("a spell leaves its caster in the main phase", in_main(r), r)
r = t.call(0, "act", "pass", code=code)
check("a pass sent before reading that is refused", NO in r, r)
r = t.wait(0)
check("and does not end the main phase either", in_main(r), r)
t.close()

t = T(port, st, cls, opts=["-DmaxTurns=2", "-DseatTimeoutMs=3000"])
for i in (1, 2, 3):
    threading.Thread(target=seat, args=(i,), daemon=True).start()
r = t.wait(0)
while "You have priority" not in r:
    r = t.act(0, *passive(r))
code = t.codes[0]
time.sleep(5)
r = t.call(0, "act", ring, code=code)
check("an answer that comes after the time-out is refused", NO in r, r)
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
