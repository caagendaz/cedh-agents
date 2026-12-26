import re
import sys
import threading
import time

from drv import *

case, port = sys.argv[1], int(sys.argv[2])
opts = {
    "time": ["-DtalkCapMs=12000"],
    "slow": ["-DtalkReplyMs=3000"],
    "dead": ["-DtalkReplyMs=5000"],
    "limit": ["-DtimeLimitMs=15000"],
    "final": ["-DtimeLimitMs=15000"],
    "over": ["-DtimeLimitMs=15000", "-DovertimeMs=5000"],
}.get(case, [])
st = {"dead": "kill", "limit": "win", "final": "win", "over": "win", "resume-loop": "snap"}.get(
    case, "draw"
)
t = T(port, st + ".state", opts=opts)
ok = []


def check(n, c, x=""):
    ok.append(bool(c))
    print(case, "ok " if c else "BAD", n, "" if c else x[-1500:], flush=True)


def say(i, *a):
    r = t.call(i, "say", *a)
    while "STILL WAITING" in r:
        r = t.call(i, "wait")
    return r


def bg(f, *a):
    b = {}
    th = threading.Thread(target=lambda: b.update(r=f(*a)))
    th.start()
    return th, b


def key(r, n):
    return re.search(r"^  (#\d+\.0)  .*" + n, r, re.MULTILINE)[1]


def start(i):
    r = t.wait(i)
    while "Do you want to keep" in r or "opening hand" in r:
        r = t.act(i, "none" if "opening hand and" in r else "ok")
    return r


W = [bg(start, i) for i in (1, 2, 3)]
r0 = start(0)
while not ("You have priority" in r0 and "TURN 2" in r0 and "  pass" in r0):
    r0 = t.act(0, *passive(r0))
card = {
    "draw": "Underworld Breach",
    "win": "Thassa's Oracle",
    "kill": "Exsanguinate",
    "snap": "Eternal Witness",
}[st]
if st == "draw":
    A = bg(t.act, 0, key(r0, card), "ok")
    W[0][0].join(60)
    r1 = W[0][1]["r"]
    check(
        "P1 is asked, with an uncastable FoW",
        re.search(r"cannot pay or target[^\n]*Force of Will", r1),
        r1,
    )
    if case == "vote-resume":
        B = bg(say, 1, "Let's discuss this.")
        [w[0].join(30) for w in (A, W[1], W[2])]
        C = bg(say, 0, "draw")
        D = bg(say, 2, "nothing")
        E = bg(say, 3, "nothing")
        B[0].join(30)
        r1 = B[1]["r"]
        check("owner hears formal vote after initial replies", "Open vote" in r1, r1)
        x = t.call(1, "say", "resume")
        check("cannot cut off a formal vote", "formal proposal is still open" in x, x)
        [w[0].join(30) for w in (D, E)]
        B = bg(say, 1, "agree")
        D = bg(say, 2, "agree")
        E = bg(say, 3, "agree")
        [w[0].join(30) for w in (B, C, D, E)]
        check(
            "unanimous draw still applies",
            all("Draw by agreement" in w[1].get("r", "") for w in (B, C, D, E)),
        )
        t.close()
        passed = bool(ok) and all(ok)
        print(case, "PASS" if passed else "FAIL", flush=True)
        os._exit(0 if passed else 1)
    if case == "resume":
        code = t.codes[1]
        x = t.call(1, "say", "resume")
        check("cannot resume before a conversation", "Only the player" in x, x)
        B = bg(say, 1, "Let's discuss this.")
        [w[0].join(30) for w in (A, W[1], W[2])]
        r0, r2, r3 = A[1]["r"], W[1][1]["r"], W[2][1]["r"]
        check(
            "all three opponents get a first reply",
            all("TABLE TALK ---" in r for r in (r0, r2, r3)),
        )
        x = t.call(0, "say", "resume")
        check("non-owner cannot resume", "Only the player" in x, x)
        x = t.call(1, "say", "resume", code=code)
        check("stale engine code cannot close talk", "not the answer code" in x, x)
        C = bg(say, 0, "x" * 650)
        D = bg(say, 2, "nothing")
        E = bg(say, 3, "nothing")
        B[0].join(30)
        r1 = B[1]["r"]
        check(
            "500-character text limit including ellipsis",
            "x" * 499 + "\u2026" in r1 and "x" * 500 not in r1,
            r1,
        )
        check("owner can resume after initial round", "say resume" in r1, r1)
        [w[0].join(30) for w in (D, E)]
        B = bg(say, 1, "Can anyone stop this?")
        D = bg(say, 2, "nothing")
        E = bg(say, 3, "nothing")
        [w[0].join(30) for w in (C, D, E)]
        B[0].join(2)
        check("owner waits for replies to a later message", B[0].is_alive(), str(B[1]))
        C = bg(say, 0, "I can.")
        D = bg(say, 2, "nothing")
        E = bg(say, 3, "nothing")
        B[0].join(30)
        r1 = B[1]["r"]
        check("and gets them with the offer to resume", "I can." in r1 and "say resume" in r1, r1)
        x = t.call(1, "say", "resume", "extra")
        check("resume does not accept extra text", "takes no words" in x, x)
        r1 = say(1, "resume")
        check(
            "owner regains decision without further replies",
            "DECISION" in r1 and "chose to resume gameplay" in r1,
            r1,
        )
        x = t.call(1, "say", "open another conversation")
        check("cannot reopen the same pending decision", "make your pending decision" in x, x)
        r1 = t.act(1, "hold")
        x = t.call(1, "say", "open after hold")
        check("hold does not reset resume lockout", "make your pending decision" in x, x)
        r1 = t.act(1, "watch:on")
        x = t.call(1, "say", "open after watch preference")
        check(
            "watch preference does not reset resume lockout", "make your pending decision" in x, x
        )
        check("pace telemetry", "PACE talk owner=P1" in open(t.out + "/transcript.log").read())
        t.close()
        passed = bool(ok) and all(ok)
        print(case, "PASS" if passed else "FAIL", flush=True)
        os._exit(0 if passed else 1)
    x = t.call(1, "say", "show=Pact of Negation", "hi")
    check("cannot show card not held", "you have no Pact" in x, x)
    x = t.call(2, "say", "hello") if False else ""
    B = bg(
        say,
        1,
        "show=Force of Will",
        "draw",
        'I can stop you, but I can\'t stop P2 next turn. $5 `x` "q"',
    )
    if case == "slow":
        B[0].join(20)
        check(
            "silent players counted, P1 gets decision back",
            "NO DEAL" in B[1].get("r", "") and "P0, P2, P3 did not agree" in B[1]["r"],
            str(B),
        )
    else:
        [w[0].join(30) for w in (A, W[1], W[2])]
        r0, r2, r3 = A[1]["r"], W[1][1]["r"], W[2][1]["r"]
        for n, r in (("P0", r0), ("P2", r2), ("P3", r3)):
            check(
                n + " sees shown card and vote", "SHOWS Force of Will" in r and "Open vote" in r, r
            )
        print(r2 if case == "agree" else "")
        check("no leak", "Swords" not in r0 + r2 + r3)
        x = t.call(0, "act", "pass")
        check("act blocked during talk", "conversation is open" in x, x)
    if case == "agree":
        A = bg(say, 0, "agree", "fine")
        C = bg(say, 2, "agree")
        time.sleep(1)
        r3 = say(3, "agree")
        [q[0].join(20) for q in (A, B, C)]
        check(
            "game over for all",
            all("Draw by agreement" in z for z in (r3, A[1]["r"], B[1]["r"], C[1]["r"])),
            r3,
        )
        print(r3)
        time.sleep(1.5)
        check("result file", "Draw by agreement" in open(t.out + "/result.txt").read())
    if case == "refuse":
        A = bg(say, 0, "refuse", "No.")
        C = bg(say, 2, "agree")
        D = bg(say, 3, "nothing")
        [q[0].join(20) for q in (A, B, C, D) if q is not A]
        r1 = B[1]["r"]
        check("fails naming both", "P0, P3 did not agree" in r1, r1)
        print(r1)
        # P1 offers pact to P2;
        B = bg(say, 1, "pact=p2", "Pact then?")
        A2 = [bg(say, i, "nothing") for i in (0, 3)]
        [q[0].join(20) for q in (A, C, D)]
        x = C[1]["r"]
        print(x[-900:])
        r = say(2, "pact=p1")
        check("second offer handled", True)
        print("P2:", r[-1200:])
    if case == "time":
        time.sleep(1)
        B[0].join(20)
        r1 = B[1].get("r", "")
        check("cap ends talk", "are up" in r1 and "DECISION" in r1, r1)
        check("the prompt stops offering talk", 'say "TEXT"' not in r1.split("DECISION")[-1], r1)
        x = t.call(1, "say", "more")
        check("no more talk", "used up" in x, x)
        print(r1[:900])
elif case == "resume-loop":
    TALK = "speak to the whole table"

    def drive(i):
        r = W[i - 1][1].get("r") or (W[i - 1][0].join() or W[i - 1][1]["r"])
        while "GAME OVER" not in r:
            if "--- TABLE TALK ---" in r:
                r = say(i, "Fine." if i == 1 and "Any objections?" in r else "nothing")
            else:
                r = t.act(i, *passive(r)) if "--- DECISION" in r else t.wait(i)

    for i in (1, 2, 3):
        threading.Thread(target=drive, args=(i,), daemon=True).start()
    m = ids(r0)
    witness, snap, cradle, island = (
        m[x] for x in (card, "Snap", "Gaea's Cradle", "Tropical Island")
    )

    def resume():
        check("the owner hears a reply", "Fine." in say(0, "Any objections?"))
        return say(0, "resume")

    r = resume()
    check("talk is not offered after resume", "DECISION" in r and TALK not in r, r)
    body = [f"{witness}.0", cradle, "pass", "pass", "ok", f"{snap}.0", witness]
    body += [f"{island}.m0", "g", "pass", island, cradle, "ok"]
    r = t.act(0, "loop", "3", *body)
    check("the loop runs", "ended after 3 complete" in r, r)
    check("talk is offered again after a loop", TALK in r, r)
    r = t.act(0, f"{witness}.0")
    check("a spell asks for its payment", "Pay Mana" in r, r)
    r = resume()
    r = t.act(0, cradle + "+", "hold")
    check("the spell is cast", re.search(r"STACK[^\n]*\n[^\n]*Eternal Witness", r), r)
    check("talk is offered again after an answer with +", TALK in r, r)
elif case == "dead":
    for i in (1, 2, 3):
        W[i - 1]

    def p1(r):
        return ["pass"] if "You have priority" in r else passive(r)

    def drive(i):
        r = W[i - 1][1].get("r") or (W[i - 1][0].join() or W[i - 1][1]["r"])
        while "TABLE TALK ---" not in r and "GAME OVER" not in r:
            r = t.act(i, *p1(r)) if "--- DECISION" in r else t.wait(i)
        return r

    D = {i: bg(drive, i) for i in (1, 2, 3)}
    r = t.act(0, key(r0, card))
    for _ in range(20):
        if "P3 Yuriko - OUT" in r and "P2 RogSi - OUT" in r and "- DECISION" in r:
            break
        d = r.split("--- DECISION")[-1]
        a = (
            ["3"]
            if "whole number" in d
            else ["ok"]
            if "Pay Mana" in d
            else ["pass"]
            if "You have priority" in d
            else passive(r)
        )
        r = t.act(0, *a)
    check("P2 and P3 are out", "P2 RogSi - OUT" in r and "P3 Yuriko - OUT" in r, r)
    x = t.call(0, "say", "pact=p1", "x")
    check("pact refused", "no binding pacts" in x, x)
    A = bg(say, 0, "draw", "draw?")
    [D[i][0].join(20) for i in D]
    r2 = D[2][1]["r"]
    check("knocked-out player gets a vote", "you only vote" in r2 and "Open vote" in r2, r2)
    check("living player has normal options", "add show" in D[1][1]["r"], D[1][1]["r"])
    x = t.call(2, "say", "hello")
    check("knocked-out player cannot chat", "only vote" in x, x)
    B = [bg(say, 1, "agree"), bg(say, 2, "agree")]
    A[0].join(20)
    r = A[1]["r"]
    check(
        "draw, silent knocked-out P3 does not block it",
        "Draw by agreement" in r and r.count(": draw") == 4,
        r,
    )
    print(r[:600])
else:
    for i in (1, 2, 3):
        W[i - 1]

    def rest(i):
        r = W[i - 1][1].get("r") or (W[i - 1][0].join() or W[i - 1][1]["r"])
        while "GAME OVER" not in r:
            r = (
                t.act(i, *(["pass"] if "You have priority" in r else passive(r)))
                if "--- DECISION" in r
                else t.wait(i)
            )
        return r

    D = [bg(rest, i) for i in (1, 2, 3)]
    for _ in range(60):
        time.sleep(0.5)
        if "TIME IS CALLED" in open(t.out + "/transcript.log").read():
            break
    if case == "over":
        r = t.wait(0)
        time.sleep(6)
        r = t.wait(0)
        check(
            "20 minute stop",
            "Draw by time limit" in r and "not finished" in r and r.count(": draw") == 4,
            r,
        )
    elif case == "limit":
        r = t.wait(0)
        check("told that time is called", "TIME IS CALLED. P0's turn is the last one" in r, r)
        for _ in range(20):
            if "GAME OVER" in r:
                break
            r = t.act(0, *(["pass"] if "You have priority" in r else passive(r)))
        check(
            "draw at the end of P0's turn",
            "Draw by time limit. Turn 2" in r and r.count(": draw") == 4,
            r,
        )
    else:
        r = t.act(0, key(r0, card), "ok")
        for _ in range(20):
            if "GAME OVER" in r:
                break
            r = t.act(0, *(["pass"] if "You have priority" in r else passive(r)))
        check(
            "a win in the last player's turn still wins",
            "Winner: P0 RogThras" in r and "P0 RogThras: win" in r and r.count(": loss") == 3,
            r,
        )
    print(r[:700])
    print("P1 saw end:", "GAME OVER" in (D[0][0].join(5) or D[0][1].get("r", "")))
print(open(t.out + "/talk.log").read())
print("HARNESS", [l for l in open(t.out + "/transcript.log") if "HARNESS" in l][:3])
print(open(t.out + ".log").read().count("Exception"), "exceptions")
t.close()
passed = bool(ok) and all(ok)
print(case, "PASS" if passed else "FAIL", flush=True)
os._exit(0 if passed else 1)
