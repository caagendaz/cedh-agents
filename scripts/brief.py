#!/usr/bin/env python3
"""brief.py DECK: one readable file with everything a new pilot of DECK is briefed on, for handing a deck to another model mid-league."""

import sys, pathlib

L = pathlib.Path(__file__).resolve().parent.parent / "league"
d = sys.argv[1]
D = ["blue-farm", "kinnan", "rog-si", "rog-thras", "winota", "yuriko"]
rd = lambda p: (L / p).read_text().strip()
o = [
    f"# Full brief for the new {d} pilot",
    "You are taking over this deck from another pilot in the middle of a league. Its notebook, below, is now yours: weigh its lessons, keep what is right and fix what is not.",
]


def add(t, b):
    o.extend([f"\n\n=== {t} ===\n", b])


add("YOUR DECKLIST", rd(f"decks/{d}.txt"))
add("YOUR GUIDE: how to win, mulligans, matchups", rd(f"guides/{d}.md"))
add("YOUR NOTEBOOK: lessons from the league so far", rd(f"notebooks/{d}.md"))
H = L / f"handover/{d}.md"
if H.exists():
    add("HANDOVER NOTE from the pilot you replace", H.read_text().strip())
add("GENERAL cEDH GUIDE", rd("guides/_how-to-play-cedh.md"))
for x in D:
    if x != d:
        add(f"OPPONENT {x}: decklist", rd(f"decks/{x}.txt"))
        add(
            f"OPPONENT {x}: how that deck plays and wins, as its own pilot is told",
            rd(f"guides/{x}.md"),
        )
for p in (L / "primers").glob(d + "-*"):
    add("YOUR DECK'S FULL PRIMER", rd(p.relative_to(L)))
(L / "briefs").mkdir(exist_ok=True)
f = L / "briefs" / f"{d}-full-brief.md"
f.write_text("\n".join(o) + "\n")
print(f, f.stat().st_size)
