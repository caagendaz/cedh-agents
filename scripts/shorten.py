#!/usr/bin/env python3
"""shorten.py SOURCE TARGET : makes the logs of a finished game small. Reads them in the folder SOURCE and writes to the folder TARGET.

transcript-full.log.xz  the whole transcript, packed
transcript.log          the short one: the hands, the answers with their meaning, the players' notes and talk, and all faults
game.log                without the phases in which nothing happened, and without the talk, which is in the transcript

share.py uses this. It knows the table's words from BoardView, Decision and Seat in table/."""

from __future__ import annotations  # for the Python 3.9 of macOS

import lzma
import re
import sys
from dataclasses import dataclass, field
from itertools import dropwhile, takewhile
from pathlib import Path

LONGEST_QUESTION, LONGEST_LABEL = 160, 80


@dataclass
class Entry:
    """What the table wrote at one moment. The first line has the time, the seat and the kind."""

    time: str
    seat: str | None
    kind: str
    lines: list[str]


@dataclass
class Prompt:
    """What a player was shown."""

    errors: list[str]  # why an answer was refused or dropped
    hand: list[str] | None  # None if it was not shown, because it had not changed
    names: dict[str, str]  # by code: cards and items on the stack
    question: str | None = None  # None if the table only asked for talk
    options: dict[str, str] = field(default_factory=dict)  # by the answer that picks them


def entries(text):
    found = [Entry("", None, "", [])]
    for line in text.removesuffix("\n").split("\n"):
        if m := re.match(r"(\[ *[\d.,]+\]) (?:(P\d) )?(\w*)", line):
            found.append(Entry(*m.groups(), []))
        found[-1].lines.append(line)
    return found


CARDS = re.compile(r"(?:   )?(YOUR HAND|board|lands|graveyard|exile|hand cards you can see): (.*)")
CARD = re.compile(
    r"(?:^|, )(?:\(hidden\), )*"  # names have commas too, so a card ends only at its number
    r"([^#]+)(#\d+)"
    r"(?: [^,\[]*)?(?:\[.*?\])?(?=, |$)"  # cost or size, and marks such as [T,chosen [white]]
)
COMMANDER = re.compile(r" \| command zone: ([^#|]+)(#\d+)")
STACK = re.compile(r" +(s\d+) (.+)")
OPTIONS = (
    re.compile(r"  (#\d+\.\d+)  (.+?)(?: \{cost: .*)?"),
    re.compile(r"  (\d+): (.+)"),
    re.compile(r"  (ok|cancel) = (.+?)(?: \(.*)?"),
)


def read_prompt(entry):
    body = [line[4:] for line in entry.lines[1:]]  # the table indents it
    news = list(takewhile(lambda line: not line.startswith("--- DECISION "), body))
    decision = body[len(news) + 1 :]
    errors = list(dropwhile(lambda line: not line.startswith("!!"), news))
    shown = Prompt(errors=errors, hand=None, names={})
    for line in news:
        found = COMMANDER.findall(line)
        if m := CARDS.fullmatch(line):
            found = [(name, code) for name, code in CARD.findall(m[2]) if name != "(hidden)"]
            if m[1] == "YOUR HAND":
                shown.hand = [name for name, _ in found]
        shown.names.update((code, name) for name, code in found)
    for line in body:
        if m := STACK.fullmatch(line):
            shown.names[m[1]] = m[2]
    if decision:
        shown.question = decision[0]
    for line in decision[1:]:
        for option in OPTIONS:
            if m := option.fullmatch(line):
                shown.options[m[1]] = m[2]
        if line.startswith("  0 "):  # a long list, on one line
            listed = re.findall(r"(\d+) (.+?)(?:; (?=\d+ )|$)", line)
            if [int(n) for n, _ in listed] == list(range(len(listed))):
                shown.options.update(listed)
    return shown


def cut(text, longest):
    return text if len(text) <= longest else text[:longest] + "…"


def explain(tokens, options, names):
    """Puts its meaning after each answer that has a certain one.

    Only the first answer is sure to be for the prompt the player was shown. The others are for
    prompts that came later, so there only the name of a card, player or item on the stack is safe.
    """
    said = []
    for i, token in enumerate(tokens):
        if token.startswith("="):  # the player's own words, which may have spaces
            return said + tokens[i:]
        meaning = []
        if i == 0:
            meaning = [options.get(n) for n in token.split(",")]
        if not meaning or None in meaning:
            m = re.fullmatch(r"(#\d+)(?:\.m?\d+)?|p\d|s\d+", token)
            meaning = [m and names.get(m[1] or token)]
        if None in meaning or meaning[0].lower() == token:
            said.append(token)
        else:
            said.append(f"{token} [{'; '.join(cut(x, LONGEST_LABEL) for x in meaning)}]")
    return said


def short_transcript(text):
    out = []
    names = {}  # the newest one for each code, because copies and cards with two faces change it
    hands = {}  # by seat
    prompts = {}  # by seat: the open one
    answers = questions = 0
    for entry in entries(text):
        who = f"{entry.time} {entry.seat}"
        if entry.kind == "ASKED":
            shown = read_prompt(entry)
            names.update(shown.names)
            names["p" + entry.seat[1]] = re.search(r"\((.*)\)", entry.lines[0])[1]
            if shown.question is not None:  # a prompt stays open while the table talks
                prompts[entry.seat] = shown
                questions += 1
            if shown.errors:
                out += [f"{who} {shown.errors[0]}", *shown.errors[1:]]
            if shown.hand not in (None, hands.get(entry.seat)):
                hands[entry.seat] = shown.hand
                out.append(f"{who} HAND: {'; '.join(shown.hand) or 'empty'}")
        elif entry.kind == "ANSWERED":
            answers += 1
            prompt = prompts.pop(entry.seat, Prompt([], None, {}))
            tokens = entry.lines[0].split(" ANSWERED ", 1)[1].split(" ")
            plain = prompt.question in (None, "", "You have priority.")
            question = "" if plain else f": {cut(prompt.question, LONGEST_QUESTION)}"
            out.append(f"{who}{question} -> {' '.join(explain(tokens, prompt.options, names))}")
            out += entry.lines[1:]
        elif entry.kind != "PACE":  # how long each prompt was open, which the full log keeps
            out += entry.lines
    if answers and not (hands and questions):  # every player sees both before their first answer
        sys.exit(
            f"This transcript has {answers} answers, but no {'question' if hands else 'hand'}. The table may word them "
            "in a new way. Then change scripts/shorten.py too, or the short transcript leaves them out."
        )
    return "\n".join(out) + "\n"


def short_game(text):
    lines = [line for line in text.split("\n") if not line.startswith("INFORMATION: TALK ")]
    return "\n".join(
        line
        for line, after in zip(lines, [*lines[1:], ""])
        if not (line.startswith("PHASE: ") and after.startswith(("PHASE: ", "TURN: ")))
    )


def shorten(source: Path, target: Path) -> None:
    transcript = short_transcript((source / "transcript.log").read_text(encoding="utf-8"))
    game = short_game((source / "game.log").read_text(encoding="utf-8"))
    whole = (source / "transcript.log").read_bytes()
    (target / "transcript-full.log.xz").write_bytes(lzma.compress(whole))
    # Not write_text, which would write \r\n on Windows.
    (target / "transcript.log").write_bytes(transcript.encode())
    (target / "game.log").write_bytes(game.encode())


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    folders = [Path(folder) for folder in sys.argv[1:]]
    if folders[0].samefile(folders[1]):
        sys.exit("SOURCE and TARGET are the same folder, so the full transcript would be lost.")
    shorten(*folders)
