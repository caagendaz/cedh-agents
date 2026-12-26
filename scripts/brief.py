#!/usr/bin/env python3
"""brief.py ID/DECK : one file with everything a pilot needs, for handing its place to another model mid-league.

A note from the old pilot in league/handover/ID/DECK.md is included."""

import sys
from pathlib import Path

LEAGUE = Path(__file__).resolve().parent.parent / "league"
DECKS = sorted(p.stem for p in (LEAGUE / "decks").glob("*.txt"))
NOTEBOOKS = LEAGUE / "notebooks/pilots"
PILOTS = sorted(
    p.relative_to(NOTEBOOKS).with_suffix("").as_posix() for p in NOTEBOOKS.glob("*/*.md")
)
if len(sys.argv) != 2 or sys.argv[1] not in PILOTS:
    sys.exit("usage: brief.py ID/DECK, one of: " + (", ".join(PILOTS) or "nobody has played yet"))
pilot = sys.argv[1]
deck = pilot.split("/")[1]
handover = LEAGUE / f"handover/{pilot}.md"

parts = [
    ("YOUR DECKLIST", f"decks/{deck}.txt"),
    ("YOUR GUIDE: how to win, mulligans, archetypes", f"guides/{deck}.md"),
    ("YOUR NOTEBOOK: lessons from the league so far", f"notebooks/pilots/{pilot}.md"),
]
if handover.exists():
    parts.append(("HANDOVER NOTE from the pilot you replace", handover))
parts.append(("GENERAL cEDH GUIDE", "guides/_how-to-play-cedh.md"))
for other in DECKS:
    if other != deck:
        parts.append((f"OPPONENT {other}: decklist", f"decks/{other}.txt"))
        title = f"OPPONENT {other}: how that deck plays and wins, as its own pilot is told"
        parts.append((title, f"guides/{other}.md"))
for primer in (LEAGUE / "primers").glob(deck + "-*"):
    parts.append(("YOUR DECK'S FULL PRIMER", primer))

text = f"""# Full brief for the new {deck} pilot
You are taking over this deck from another pilot in the middle of a league. Its notebook, below, is now yours: weigh its lessons, keep what is right and fix what is not.
"""
for title, path in parts:
    text += f"\n\n=== {title} ===\n\n{(LEAGUE / path).read_text().strip()}\n"
out = LEAGUE / f"briefs/{pilot}.md"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(text)
print(out, out.stat().st_size)
