"""blocked.py PORT [CLASSES] : checks prompts for forbidden spells and abilities, a free mulligan, and commands that are incomplete or late. No agents are used."""

import re
import sys
import threading
import urllib.request

from drv import *

port = int(sys.argv[1])
cls = sys.argv[2] if len(sys.argv) > 2 else CP
LIB = ";".join(["Island"] * 20)
seats = {
    0: (
        "Angel's Grace;Blaze",
        "Plains;Plains;Mountain;Mountain;Mountain;Birds of Paradise;Thrasios, Triton Hero",
    ),
    1: ("Sanctum Prelate", "Plains;Plains;Plains;Cursed Totem"),
    2: ("", "Island"),
    3: ("", "Island"),
}
L = ["turn=5", "activeplayer=p1", "activephase=MAIN1", "removesummoningsickness=true"]
for i, (h, b) in seats.items():
    L += [f"p{i}life=40", f"p{i}battlefield={b}", f"p{i}hand={h}", f"p{i}library={LIB}"]
st = f"/tmp/cedh-tests/blocked{port}.state"
open(st, "w").write("\n".join(L) + "\n")
t = T(port, st, cls, opts=["-DmaxTurns=8"])
ok = []
seen = {i: [] for i in range(4)}
tried = set()


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-1500:], flush=True)


def last(r):
    return r.split("--- DECISION")[-1]


def once(k):
    return k not in tried and not tried.add(k)


def key(r, n):
    m = re.search(r"(#\d+\.\d+) (?: Cast )?" + re.escape(n), last(r))
    return m and m[1]


def answer(i, r):
    d = last(r)
    if "opening hand and" in d:
        return ["none"]
    if "Do you want to keep" in d or "opening hand" in d:
        return ["cancel"] if i == 2 and once("mulligan") else ["ok"]
    if "hoose a number" in d and i == 1:
        return ["1"]
    if i == 1 and "You have priority" in d and key(r, "Sanctum Prelate") and once("prelate"):
        return [key(r, "Sanctum Prelate"), "ok"]
    if (
        i == 0
        and "You have priority" in d
        and "TURN 5" not in d
        and "Blaze" in d
        and "(moves to the next step)" in d
    ):
        if once("grace"):
            return [key(r, "Angel's Grace")]
        if once("x0"):
            return [key(r, "Blaze"), "0", "p1", "ok"]
        if once("x1"):
            return [key(r, "Blaze"), "1", "p1", "ok"]
    return ["pass"] if "You have priority" in d else passive(r)


def seat(i):
    r = t.wait(i)
    while r and "GAME OVER" not in r:
        a = answer(i, r)
        seen[i].append((r, a))
        r = t.act(i, *a)


raw = lambda path: (
    urllib.request.urlopen(
        urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=b""), timeout=20
    )
    .read()
    .decode()
)
r = t.wait(0)
check(
    "missing command is explained",
    "Unknown command" in raw("/a0/") and "Unknown command" in raw("/a0"),
    raw("/a0/"),
)
check("empty path has no server error", "Unknown token" in raw("/"), raw("/"))
th = [threading.Thread(target=seat, args=(i,), daemon=True) for i in range(4)]
[x.start() for x in th]
[x.join(240) for x in th]
P0 = [r for r, _ in seen[0]]
mains = [r for r in P0 if "Blaze" in last(r) and "(moves to the next step)" in last(r)]
m = mains[0] if mains else ""
ban = next((l for l in m.split("\n") if "You cannot cast or activate" in l), "")
check("forbidden spell is named", "Angel's Grace (Sanctum Prelate)" in ban, m)
check("forbidden ability is named", "Thrasios, Triton Hero (Cursed Totem)" in ban, m)
check(
    "forbidden mana ability is named",
    "Birds of Paradise (Cursed Totem)" in ban
    and "Birds" not in "".join(l for l in m.split("\n") if "Mana abilities" in l),
    m,
)
check("X spell stays castable", re.search(r"#\d+\.\d+  Cast Blaze", m), m)
check(
    "failed cast says which card forbids it",
    any("NOTE: Angel's Grace was not cast" in r and "Sanctum Prelate forbids it" in r for r in P0),
    P0[-1:],
)
check(
    "failed X cast is explained",
    any("NOTE: Blaze was not cast" in r and "forbids it with this X" in r for r in P0),
    P0[-2:],
)
check(
    "X that avoids the ban works",
    any(re.search(r"Life: .*BlueFarm.* 40 > 39|40 > 39", r) for v in seen.values() for r, _ in v),
    P0[-2:],
)
check("a finished cast gives no such note", sum("was not cast" in r for r in P0) == 2, P0)
check(
    "nobody asked when all is forbidden",
    not any(
        "TURN 5" in r
        and "You have priority" in last(r)
        and "Sanctum Prelate" in r
        and "(moves to the next step)" in last(r)
        for r in P0[1:]
    ),
    P0,
)
check("mulligan was taken", "mulligan" in tried)
check(
    "no question about returning 0 cards",
    not any("Return 0" in r for v in seen.values() for r, _ in v),
)
o = t.call(0, "table")
check("table after the end shows the result", "GAME OVER" in o, o)
print("PASS" if all(ok) else "FAIL")
t.close()
sys.exit(not all(ok))
