#!/usr/bin/env python3
"""Hook of the pilot agent: a pilot reads only the files that league/LEAGUE.md lists, and edits only its own notebook.

Claude Code runs this before each Read and Edit of a pilot, with the call as JSON on stdin. Exit code 2 refuses the
call and shows the pilot the reason. pilot.md sets onFailure, so a call is also refused if this script fails."""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "table"))
from pilot_tools import is_allowed_read

LEAGUE = ROOT / "league"


def refuse(reason):
    print(reason, file=sys.stderr)
    sys.exit(2)


def deck_of(call):
    """The deck in the pilot's first prompt, which is the first message of its transcript."""
    transcript = Path(call["transcript_path"])
    if "agent_id" in call and transcript.stem != f"agent-{call['agent_id']}":
        # Claude Code gives the transcript of the session that started the pilot
        folder = transcript.with_suffix("") / "subagents"
        transcript = folder / f"agent-{call['agent_id']}.jsonl"
    with transcript.open(encoding="utf-8") as lines:
        first = next(entry for entry in map(json.loads, lines) if entry.get("type") == "user")
    # the wording of league/PILOT-PROMPT.txt
    found = re.search(r"\(file name: ([a-z-]+)\)", json.dumps(first["message"]["content"]))
    return found and found[1]


def allowed(tool, path, deck):
    return is_allowed_read(path, deck) if tool == "Read" else path == f"notebooks/{deck}.md"


call = json.load(sys.stdin)
deck = deck_of(call)
if not deck or not (LEAGUE / f"decks/{deck}.txt").is_file():
    refuse("Your first prompt does not name your deck as start.sh prints it. Stop and report this.")
file = Path(call["tool_input"]["file_path"]).resolve()
path = file.relative_to(LEAGUE).as_posix() if file.is_relative_to(LEAGUE) else None
if path is None or not allowed(call["tool_name"], path, deck):
    refuse(
        f"Pilots may not do this. You play {deck}: read only the files that LEAGUE.md lists for you, "
        f"and edit only league/notebooks/{deck}.md. Opponents' decklists are open, their guides are not."
    )
