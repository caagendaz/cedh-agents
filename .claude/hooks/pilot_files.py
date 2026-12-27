#!/usr/bin/env python3
"""Hook of the pilot agent: a pilot reads only the files that rules/LEAGUE.md lists, and edits only its own notebook.

Claude Code runs this before each Read and Edit of a pilot, with the call as JSON on stdin. Exit code 2 refuses the
call and shows the pilot the reason. pilot.md sets onFailure, so a call is also refused if this script fails."""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "table"))
from pilot_prompt import first_prompt
from pilot_tools import is_allowed_read, notebook_of

NO_GUIDES = "You play without guides"  # the wording of start.sh
# a brief has the guides in it
GUIDES = r"rules/how-to-play-cedh\.md|decks/.*/guide\.md|league/briefs/.*"


def refuse(reason):
    print(reason, file=sys.stderr)
    sys.exit(2)


def pilot_of(prompt):
    """The ID and deck in the pilot's first prompt. It must name one notebook, and no files of another pilot."""
    # the wording of rules/PILOT-PROMPT.txt
    folder = r"league/notebooks/pilots/(pilot-[0-9]+)/"
    found = set(re.findall(rf"Your notebook is {folder}([a-z-]+)\.md", prompt))
    pilots = set(re.findall(folder, prompt))
    return found.pop() if len(found) == len(pilots) == 1 else (None, None)


def allowed(tool, path, name, deck):
    pilot = f"{name}/{deck}"
    return is_allowed_read(path, pilot) if tool == "Read" else path == notebook_of(pilot)


call = json.load(sys.stdin)
prompt = first_prompt(call)
name, deck = pilot_of(prompt)
if not deck or not (ROOT / f"decks/{deck}/main.txt").is_file():
    refuse(
        "Your first prompt does not name one notebook, yours, as start.sh prints it. Stop and report this."
    )
file = Path(call["tool_input"]["file_path"]).resolve()
path = file.relative_to(ROOT).as_posix() if file.is_relative_to(ROOT) else None
if NO_GUIDES in prompt and path and re.fullmatch(GUIDES, path):
    refuse("You play this game without guides. Skip them, and go on with the other files.")
if path is None or not allowed(call["tool_name"], path, name, deck):
    refuse(
        f"Pilots may not do this. You play {deck}: read only the files that LEAGUE.md lists for you, "
        f"and edit only your own notebook, {notebook_of(f'{name}/{deck}')}. "
        "Opponents' decklists and guides are open. The notebooks of other pilots are not."
    )
