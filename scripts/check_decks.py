#!/usr/bin/env python3
"""check_decks.py : checks that every deck has a list, a notebook and a guide in the format of guides/_template.md."""

import re
import sys
from pathlib import Path

LEAGUE = Path(__file__).resolve().parent.parent / "league"
WORDS = range(1000, 1501)  # long enough to be useful, short enough to read before every game
problems = []


def problem(path, text):
    problems.append(f"{path.relative_to(LEAGUE.parent).as_posix()}: {text}")


def shape(guide):
    """What must be the same in every guide: the sections, and the bold starts of the last one."""
    last = guide.split("\n## ")[-1]
    return re.findall(r"^## .+", guide, re.MULTILINE), re.findall(
        r"^(?:- )?\*\*.+?\*\*", last, re.MULTILINE
    )


def check_deck(path):
    counts, section = {"[Commander]": 0, "[Main]": 0}, "[Main]"
    for line in path.read_text(encoding="utf-8").splitlines():
        if line in counts:
            section = line
        elif line and not line.startswith("#"):
            card = re.match(r"(\d+) \S", line)
            if not card:
                return problem(path, f"cannot read this line: {line}")
            counts[section] += int(card[1])
    if sum(counts.values()) != 100 or counts["[Commander]"] not in (1, 2):
        problem(path, f"needs 100 cards with 1 or 2 commanders, has {counts}")


def check_guide(path):
    guide = path.read_text(encoding="utf-8")
    lines = guide.splitlines()
    if not re.match(r"# .+: .+", lines[0]) or not lines[1:2] or not lines[1].strip():
        problem(path, "needs a title `# Deck: plan` and a line below it that names the source")
    for want, have in zip(TEMPLATE, shape(guide)):
        if want != have:
            problem(path, f"must have, in this order: {', '.join(want)}. It has: {', '.join(have)}")
    if "TODO" in guide:
        problem(path, f"{guide.count('TODO')} parts are not written yet (TODO)")
    elif len(guide.split()) not in WORDS:
        problem(path, f"has {len(guide.split())} words, not {WORDS[0]} to {WORDS[-1]}")


TEMPLATE = shape((LEAGUE / "guides/_template.md").read_text(encoding="utf-8"))
decks = {path.stem for path in (LEAGUE / "decks").glob("*.txt")}
for folder, check in (("guides", check_guide), ("notebooks", None), ("decks", check_deck)):
    ending = ".txt" if folder == "decks" else ".md"
    files = {p.stem: p for p in (LEAGUE / folder).glob("*" + ending) if p.stem[0] != "_"}
    for name in sorted(decks ^ files.keys()):
        path = LEAGUE / folder / (name + ending)
        problem(path, "is missing" if name in decks else "has no decklist in league/decks")
    for path in files.values():
        if check:
            check(path)

print("\n".join(problems) or f"{len(decks)} decks are complete")
sys.exit(bool(problems))
