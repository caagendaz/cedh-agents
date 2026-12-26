#!/usr/bin/env python3
"""new_deck.py NAME --source TEXT [--title TITLE] [--commander CARD]... < EXPORT : adds a deck to the league.
new_deck.py NAME --cards-only : only writes the text of every card of a deck that is already there.

EXPORT is a decklist as text, as Moxfield, Archidekt and Arena export it. Give --commander if it does not mark the
commanders. Writes the decklist, an empty guide in the standard format, an empty notebook, and the text of every card."""

import argparse
import os
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEAGUE = ROOT / "league"
CARDS = Path(os.environ.get("FORGE_DIR", ROOT / "forge")) / "forge-gui/res/cardsfolder"
SECTIONS = {"commander": "commander", "commanders": "commander"}
SECTIONS |= dict.fromkeys(["sideboard", "maybeboard", "considering", "tokens"], "left out")
BASICS = r"(Snow-Covered )?(Plains|Island|Swamp|Mountain|Forest|Wastes)"


def key(name):
    """Lets names match in spite of accents, capitals and curly quotes."""
    plain = unicodedata.normalize("NFKD", name.replace("’", "'"))
    return "".join(c for c in plain if not unicodedata.combining(c)).casefold()


def load_cards():
    """Every way to write a card's name, each with the name Forge uses and the card's faces."""
    full, front = {}, {}
    for path in CARDS.rglob("*.txt"):
        text = path.read_text(encoding="utf-8")
        faces = [
            dict(line.split(":", 1) for line in face.splitlines() if ":" in line)
            for face in text.split("\nALTERNATE\n")
        ]
        # a few split cards take their halves from other cards
        names = [face.get("Name") or face["CopyFaceFrom"] for face in faces]
        both = " // ".join(names[:2])
        split = faces[0].get("AlternateMode") == "Split"
        card = (both if split else names[0], faces)
        full[key(card[0])] = full[key(both)] = card
        front[key(names[0])] = card  # half of a split card can share its name with another card
    return front | full


def read_export(text):
    """The cards of each section, as {section: {name: count}}."""
    found = {"commander": {}, "main": {}, "left out": {}}
    section = "main"
    for line in text.lstrip("\ufeff").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        card = re.match(r"(\d+)x?\s+(.+)", line)
        if not card:
            header = re.sub(r"\(\d+\)|[^a-z ]", "", line.lower()).strip()
            section = SECTIONS.get(header, "main")
            continue
        # after the name: (SET) 123 *F* [Category] #tag
        name = re.split(r"\s+(?:\([A-Za-z0-9]+\)|\*[A-Z]+\*|\[|#)", card[2])[0].strip()
        where = "commander" if "*CMDR*" in line else section
        found[where][name] = found[where].get(name, 0) + int(card[1])
    return found


def card_text(name, faces):
    out = []
    for face in faces:
        if "CopyFaceFrom" in face:
            face = cards[key(face["CopyFaceFrom"])][1][0]
        cost = face.get("ManaCost", "no cost")
        size = face.get("PT") or face.get("Loyalty")
        facts = [cost, face.get("Types", ""), *([size] if size else [])]
        rules = face.get("Oracle", "").replace("\\n", "\n")
        out.append(f"**{face['Name']}** | {' | '.join(facts)}\n{rules}".strip())
    return "\n//\n".join(out)


args = argparse.ArgumentParser(
    usage=" or ".join(re.findall("^new_deck.* (?=: )", __doc__, re.MULTILINE))
)
args.add_argument("name")
what = args.add_mutually_exclusive_group(required=True)
what.add_argument("--source")
what.add_argument("--cards-only", action="store_true")
args.add_argument("--title")
args.add_argument("--commander", action="append", default=[])
args = args.parse_args()

# start.sh and finish.sh make the pilot's name from it, and cannot use digits
if not re.fullmatch(r"[a-z]+(-[a-z]+)*", args.name):
    sys.exit("NAME must be lowercase letters, with - between words, such as blue-farm")
if not CARDS.is_dir():
    sys.exit("Run this in a container. See README.md, Add a deck.")
files = [
    LEAGUE / f"decks/{args.name}.txt",
    LEAGUE / f"guides/{args.name}.md",
    LEAGUE / f"notebooks/{args.name}.md",
]
if args.cards_only:
    if not files[0].exists():
        sys.exit(f"{files[0]} does not exist")
    export = files[0].read_text(encoding="utf-8")
else:
    for path in files:
        if path.exists():
            sys.exit(f"{path} already exists")
    export = sys.stdin.buffer.read().decode("utf-8")

found = read_export(export)
cards = load_cards()
commanders = {key(name) for name in args.commander}
deck, unknown = {"commander": {}, "main": {}}, {}
for section, names in found.items():
    for name, count in names.items():
        card = cards.get(key(name)) or cards.get(key(name.split("/")[0].strip()))
        if card and commanders & {key(name), key(card[0])}:
            where = "commander"
        elif section == "left out":
            continue
        else:
            where = "main" if commanders else section
        if card:
            deck[where][card[0]] = deck[where].get(card[0], 0) + count
        else:
            unknown[name] = count

problems = []
if unknown:
    problems.append(
        "Forge does not know these cards. If a name is an alternate one, use the original: "
        + "; ".join(unknown)
    )
if not 1 <= len(deck["commander"]) <= 2 or len(deck["commander"]) < len(commanders):
    seen = ", ".join(deck["commander"]) or "none"
    problems.append(f"Name the commanders with --commander. Found: {seen}")
total = sum(sum(names.values()) for names in [*deck.values(), unknown])
if total != 100:
    problems.append(f"The deck has {total} cards, not 100.")
every = deck["commander"].items() | deck["main"].items()
copies = [name for name, count in every if count > 1 and not re.fullmatch(BASICS, name)]
copies += deck["commander"].keys() & deck["main"].keys()
if copies:
    problems.append("More than one copy of: " + ", ".join(sorted(copies)))
if problems:
    sys.exit("\n".join(problems) + "\nNothing was written.")

title = args.title or args.name.replace("-", " ").title()
names = {section: sorted(deck[section], key=key) for section in deck}
decklist = [f"# Source: {args.source}"]
for section in ("commander", "main"):
    decklist.append(f"[{section.title()}]")
    decklist += [f"{deck[section][name]} {name}" for name in names[section]]
short = " / ".join(re.split(r",| the ", name)[0] for name in names["commander"])
guide = (LEAGUE / "guides/_template.md").read_text(encoding="utf-8")
guide = guide.replace("DECK (COMMANDERS)", f"{title} ({short})", 1)
notebook = (
    f"# {title} notebook\n\n## Lessons I play by\n\n## Reading the other decks\n\n## Game log\n"
)
sheet = LEAGUE / f"briefs/{args.name}-cards.md"
sheet.parent.mkdir(exist_ok=True)
texts = [card_text(*cards[key(name)]) for section in names for name in names[section]]
written = {sheet: "\n\n".join(texts) + "\n"}
if not args.cards_only:
    written |= zip(files, ["\n".join(decklist) + "\n", guide, notebook])
for path, text in written.items():
    path.write_text(text, encoding="utf-8", newline="\n")
    print("wrote", path.relative_to(ROOT).as_posix())
if not args.cards_only:
    print("Next: write the guide, then run scripts/check_decks.py. See README.md, Add a deck.")
