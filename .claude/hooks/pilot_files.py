#!/usr/bin/env python3
"""Hook of the pilot agent: a pilot reads only the files that league/LEAGUE.md lists, and edits only its own notebook.

Claude Code runs this before each Read and Edit of a pilot, with the call as JSON on stdin. Exit code 2 refuses the
call and shows the pilot the reason. pilot.md sets onFailure, so a call is also refused if this script fails."""

import json
import re
import sys
from pathlib import Path

LEAGUE = Path(__file__).resolve().parents[2] / "league"


def refuse(reason):
    print(reason, file=sys.stderr)
    sys.exit(2)


def pilot_of(call):
    """The ID and deck in the pilot's first prompt, which is the first message of its transcript. It must name one notebook."""
    transcript = Path(call["transcript_path"])
    if "agent_id" in call and transcript.stem != f"agent-{call['agent_id']}":
        # Claude Code gives the transcript of the session that started the pilot
        folder = transcript.with_suffix("") / "subagents"
        transcript = folder / f"agent-{call['agent_id']}.jsonl"
    with transcript.open(encoding="utf-8") as lines:
        first = next(entry for entry in map(json.loads, lines) if entry.get("type") == "user")
    # the wording of league/PILOT-PROMPT.txt
    prompt = json.dumps(first["message"]["content"])
    found = set(re.findall(r"league/notebooks/pilots/(pilot-[0-9]+)/([a-z-]+)\.md", prompt))
    return found.pop() if len(found) == 1 else (None, None)


def allowed(tool, path, name, deck):
    notebook = f"notebooks/pilots/{name}/{deck}.md"
    if tool != "Read":
        return path == notebook
    mine = ["BRIEF.md", "LEAGUE.md", "guides/_how-to-play-cedh.md", notebook]
    mine.append(f"briefs/{name}/{deck}.md")
    return path in mine or bool(
        re.fullmatch(rf"decks/[a-z-]+\.txt|guides/[a-z-]+\.md|primers/{deck}[^/]*\.txt", path)
    )


call = json.load(sys.stdin)
name, deck = pilot_of(call)
if not deck or not (LEAGUE / f"decks/{deck}.txt").is_file():
    refuse(
        "Your first prompt does not name one notebook, yours, as start.sh prints it. Stop and report this."
    )
file = Path(call["tool_input"]["file_path"]).resolve()
path = file.relative_to(LEAGUE).as_posix() if file.is_relative_to(LEAGUE) else None
if path is None or not allowed(call["tool_name"], path, name, deck):
    refuse(
        f"Pilots may not do this. You play {deck}: read only the files that LEAGUE.md lists for you, "
        f"and edit only your own notebook, league/notebooks/pilots/{name}/{deck}.md. "
        "Opponents' decklists and guides are open. The notebooks of other pilots are not."
    )
