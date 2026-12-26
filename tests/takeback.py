"""takeback.py CASE PORT [CLASSES] : scripted checks of spell takebacks. Each seat follows a small rule; no agents are used."""

import os
import re
import sys
import threading
import time

from drv import *

case, port = sys.argv[1], int(sys.argv[2])
cls = sys.argv[3] if len(sys.argv) > 3 else CP
LIB = ";".join(["Island"] * 20)


def state(name, active, seats):
    L = ["turn=8", f"activeplayer=p{active}", "activephase=MAIN1", "removesummoningsickness=true"]
    for i in range(4):
        h, b, g = (seats.get(i, ("", "Island", "")) + ("",))[:3]
        L += [
            f"p{i}life=40",
            f"p{i}battlefield={b}",
            f"p{i}hand={h}",
            f"p{i}graveyard={g}",
            f"p{i}library={LIB}",
        ]
    if name == "cmdr":
        L.append("p0command=" + TH)
    p = f"/tmp/cedh-tests/{name}{port}.state"
    open(p, "w").write("\n".join(L) + "\n")
    return p


TH = "Thrasios, Triton Hero|IsCommander"
UU = "Island;Island;Island"
S = {  # hands and boards per seat
    "free": (
        1,
        {
            1: ("Rhystic Study", UU),
            0: ("Fierce Guardianship", TH),
            2: ("", "Island"),
            3: ("Snuff Out", "Swamp"),
        },
    ),
    "pitch": (1, {1: ("Rhystic Study", UU), 0: ("Force of Will;Brainstorm", "Island")}),
    "brass": (
        1,
        {
            1: ("Rhystic Study", "City of Brass;City of Brass;City of Brass;Rhystic Study"),
            0: ("Swan Song", "City of Brass;Lotus Petal"),
        },
    ),
    "cmdr": (
        0,
        {0: ("", "Island;Forest;Sol Ring"), 1: ("", "Rhystic Study;Island"), 2: ("Opt", "Island")},
    ),
    "bolt": (0, {0: ("Lightning Bolt", "Mountain"), 1: ("", "Birds of Paradise")}),
    "respond": (
        1,
        {
            1: ("Rhystic Study;Swan Song", UU + ";Island"),
            0: ("Fierce Guardianship", TH),
            2: ("Opt", "Island"),
        },
    ),
    "land": (0, {0: ("Island;Ponder", "Island"), 1: ("", "Rhystic Study"), 2: ("Opt", "Island")}),
    "stale": (0, {0: ("Rhystic Study", UU), 1: ("Opt;Sol Ring", "Island")}),
    "key": (0, {0: ("Thassa's Oracle", "Island;Island"), 1: ("Opt", "Island")}),
}
S["again"] = (1, {**S["free"][1], 1: ("Rhystic Study;Swan Song", UU + ";Island")})
S["nextturn"] = (1, {**S["free"][1], 2: ("Opt", "Island"), 3: ("Opt", "Island")})
S.update(refuse=S["free"], silent=S["free"])
t = T(
    port,
    state(case, *S[case]),
    cls,
    opts=[
        "-DcheckTakeback=true",
        "-DtalkReplyMs=4000" if case == "silent" else "-DtalkReplyMs=60000",
    ],
)
ok = []


def check(n, c, x=""):
    ok.append(bool(c))
    print(case, "ok " if c else "BAD", n, "" if c else str(x)[-1800:], flush=True)


R = {i: [] for i in range(4)}
done = threading.Event()
st = {}


def prio(r):
    return "You have priority" in r.split("--- DECISION")[-1]


def key(r, n):
    m = re.search(r"^  (#\d+\.\d+)  Cast " + n, r, re.MULTILINE)
    return m and m[1]


CAN = "can still be taken back"
OFFER = re.compile("can still be taken back|add takeback")  # at a priority, or in table talk


def base(i, r):
    if "--- TABLE TALK ---" in r:
        return ("say", "nothing")
    if "ORDER MATTERS" in r:
        return ("act", "ok")
    if "Do you want to keep" in r or "opening hand" in r:
        return ("act", "none" if "opening hand and" in r else "ok")
    return ("act", *(["pass"] if prio(r) else passive(r)))


def seat(i, f):
    r = t.wait(i)
    while r and "GAME OVER" not in r and not done.is_set():
        if "Answer code:" not in r:
            r = t.wait(i)
            continue
        R[i].append(r)
        a = (f(r) if f else None) or base(i, r)
        R[i].append(">> " + " ".join(a))
        r = t.call(i, *[a[0], *a[1:]]) if a[0] != "act" else t.call(i, "act", *a[1:])


def once(k):
    if k in st:
        return False
    st[k] = 1
    return True


def mine(r, n="0", turn="TURN 2"):
    return prio(r) and (turn in r or st.get("started"))


def play(name, r, *rest):
    k = key(r, name)
    if prio(r) and k and once("cast " + name):
        return ("act", k, *rest)


F = {}


def counterer(name, rest):  # P0 casts NAME on Rhystic, once; then talks per case
    def f(r):
        if "--- TABLE TALK ---" in r and "say agree" in r:
            st["asked"] = r
            return {
                "refuse": ("say", "refuse", "No, that draws you ten cards."),
                "silent": ("say", "nothing") if False else None,
            }.get(case) or (
                time.sleep(8) or ("say", "nothing")
                if case == "silent"
                else ("say", "agree", "Fine.")
            )
        if "TAKEN BACK" in r and prio(r) and once("back"):
            st["after"] = r
            if case == "again":
                st.pop("cast " + name)
            else:
                return ("act", "pass")
        if (
            name == "Swan Song"
            and prio(r)
            and "cast " + name not in st
            and "Rhystic Study" in r.split("STACK")[-1]
            and "STACK" in r
            and once("petal")
        ):
            return ("act", re.search(r"(#\d+\.m\d+) Lotus Petal", r)[1], "u")
        if "STACK" in r or "[P1] Rhystic" in r or "Rhystic Study" in r:
            return play(name, r, *rest)

    return f


def asker(r):
    talks = "--- TABLE TALK ---" in r
    if (prio(r) or talks) and OFFER.search(r) and once("ask"):
        st["prompt"] = r
        return ("say", "takeback", "Guys, we need this to draw something to stop RogSi.")
    if talks and "ask" in st and case == "refuse" and once("ask2"):
        st["stale"] = OFFER.search(r)
        st["ask2r"] = t.call(1, "say", "takeback", "please")
        return None
    if (
        case == "again"
        and (prio(r) or talks)
        and "Fierce Guardianship" in r.split("STACK")[-1]
        and "after" in st
        and once("ask3")
    ):
        st["r3"] = r
        st["ask3r"] = t.call(1, "say", "takeback", "once more")
        return None
    return play("Rhystic Study", r, "ok")


if case in ("free", "refuse", "silent", "again", "respond", "nextturn"):
    F = {0: counterer("Fierce Guardianship", ["s0"]), 1: asker}
if case == "pitch":
    F = {0: counterer("Force of Will", []), 1: asker}
if case == "brass":
    F = {0: counterer("Swan Song", []), 1: asker}
if case in ("cmdr", "bolt", "land", "key"):
    nm = {"cmdr": "Thrasios", "bolt": "Lightning Bolt", "land": "Ponder", "key": "Thassa's Oracle"}[
        case
    ]

    def p0(r):
        if "say agree" in r:
            st["asked"] = r
            return ("say", "agree", "ok")
        if "TAKEN BACK" in r and prio(r) and once("back"):
            st["after"] = r
            return ("act", "pass")
        if case == "land" and prio(r) and "cast " + nm not in st and once("land"):
            return ("act", re.search(r"(#\d+\.0)  Play land Island", r)[1])
        if case == "bolt" and "cast " + nm in st and re.search(r"^  #\d+ Birds", r, re.MULTILINE):
            return ("act", re.search(r"^  (#\d+) Birds", r, re.MULTILINE)[1])
        return play(nm, r, *({"cmdr": ["ok"]}.get(case, ["ok"] if case != "bolt" else [])))

    F = {0: p0, (2 if case in ("cmdr", "land") else 1): asker}
if case == "stale":
    F = {0: lambda r: play("Rhystic Study", r, "ok")}
_c = F.get(0)


def targeting(r):  # choose the Rhystic spell as target when the engine asks
    d = r.split("--- DECISION")[-1]
    m = re.search(r"^  (s\d+) .*Rhystic", d, re.MULTILINE)
    if m:
        return ("act", m[1])
    if "Choose an ability" in d or "alternative" in d.lower():
        st["alt"] = d
    return _c(r)


F[0] = targeting
if case == "nextturn":  # P2 and P3 send nextturn before the spell, then only P2 speaks

    def passer(i):
        def f(r):
            if prio(r) and "STACK" in r and once(f"next{i}"):
                return ("act", "nextturn")
            if i == 2 and "--- TABLE TALK ---" in r and once("spoke"):
                return ("say", "Let them have it.")

        return f

    F.update({2: passer(2), 3: passer(3)})
if case == "respond":

    def f1(r):
        if (
            prio(r)
            and "Fierce Guardianship" in r.split("STACK")[-1]
            and key(r, "Swan Song")
            and once("swan")
        ):
            st["p1"] = r
            return ("act", key(r, "Swan Song"))
        d = r.split("--- DECISION")[-1]
        m = re.search(r"^  (s\d+) .*Fierce", d, re.MULTILINE)
        if m:
            return ("act", m[1])
        return play("Rhystic Study", r, "ok")

    F[1] = f1

    def f2(r):
        if (
            prio(r)
            and "swan" in st
            and "STACK" in r
            and "Swan Song" not in r.split("STACK")[-1]
            and once("late")
        ):
            st["later"] = t.call(2, "say", "takeback", "hm")
            return

    F[2] = f2
_ = [threading.Thread(target=seat, args=(i, F.get(i)), daemon=True).start() for i in range(4)]
# The reply that is judged below. It can still be on its way when the next player's turn starts.
reply = {"refuse": "ask2r", "again": "ask3r", "respond": "later"}.get(case)
end = time.time() + float(os.environ.get("SEC", "28"))
while time.time() < end:
    time.sleep(0.5)
    L = open(t.out + "/transcript.log").read() if os.path.exists(t.out + "/transcript.log") else ""
    if ("TURN 3 - active: P2" if case == "stale" else "TURN 3") in L and (not reply or reply in st):
        break
done.set()
print(open(t.out + "/talk.log").read() if os.path.exists(t.out + "/talk.log") else "no talk")
chk = re.findall(r"TAKEBACK.*", L)
if case in ("free", "pitch", "brass", "cmdr", "bolt", "again", "key", "land", "nextturn"):
    a = st.get("after", "")
    check("caster has priority again", a, (R[0][-3:], R[1][-3:]))
    check(
        "clean restore",
        chk
        and all("TAKEBACK CHECK [] []" in x for x in chk if "CHECK" in x)
        and "HARNESS" not in L,
        chk,
    )
    print(a[-2600:] if os.environ.get("SHOW") else "")
    print(st.get("prompt", "")[-900:] if case == "free" else "")
if case in ("free", "pitch", "brass"):
    check(
        "Rhystic resolved",
        re.search(r"board: [^\n]*Rhystic", L[L.rfind("TAKEN BACK") :]),
        L[-3000:],
    )
if case == "refuse":
    check("countered", re.search(r"graveyard: [^\n]*Rhystic", L), L[-1500:])
    check(
        "second ask refused",
        "already asked" in st.get("ask2r", "") or "no spell can" in st.get("ask2r", ""),
        st.get("ask2r"),
    )
if case == "refuse":
    check("stale hint removed", not st.get("stale", True))
if case == "silent":
    check("no answer = no", "keeps" in L or "NO DEAL" in L)
if case == "again":
    check(
        "second takeback refused", "already taken back once" in st.get("ask3r", ""), st.get("ask3r")
    )
    check("no offer shown", not OFFER.search(st.get("r3", CAN)))
if case == "stale":
    check("P1 was asked about the spell", any("STACK" in x and prio(x) for x in R[1]), R[1])
    check(
        "P1 gets to play their turn",
        any("TURN 3" in x and "Cast Sol Ring" in x and "You have priority" in x for x in R[1]),
        R[1][-3:],
    )
if case == "nextturn":

    def asked(i):  # after the takeback, in P1's turn
        n = next((k for k, x in enumerate(R[i]) if x == ">> act nextturn"), len(R[i]))
        return [x for x in R[i][n + 1 :] if prio(x) and "TURN 2" in x]

    check("P2 spoke, so their nextturn stays ended after the takeback", asked(2), R[2])
    check("P3 kept quiet, so theirs goes on", "next3" in st and not asked(3), R[3])
if case == "respond":
    check("late ask refused", "Nothing was said" in st.get("later", ""), st)
print(
    "exceptions",
    open(t.out + ".log").read().count("Exception"),
    "faults",
    len(re.findall("HARNESS|TIMED|ngine error", L)),
)
t.close()
passed = bool(ok) and all(ok)
print(case, "PASS" if passed else "FAIL", flush=True)
os._exit(0 if passed else 1)
