#!/usr/bin/env python3
"""pilot_files.py : checks which files the pilot agent's hook lets a pilot read and edit. Needs no container."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / ".claude/hooks/pilot_files.py"
PROMPT = (ROOT / "league/PILOT-PROMPT.txt").read_text(encoding="utf-8")
ROG_SI = PROMPT.replace("{FILE}", "rog-si").replace("{PILOT}", "pilot-02/rog-si")
failed = 0


def check(want, tool, file, prompt=ROG_SI, agent="a1"):
    """The exit code of the hook: 0 lets the call through, 2 refuses it."""
    global failed
    with tempfile.TemporaryDirectory() as folder:
        # as Claude Code lays them out: the session, and a folder with its subagents
        session = Path(folder, "session.jsonl")
        mine = Path(folder, "session/subagents/agent-a1.jsonl")
        mine.parent.mkdir(parents=True)
        for path, text in (
            (session, "Your notebook is league/notebooks/pilots/pilot-01/kinnan.md."),
            (mine, prompt),
        ):
            entry = {"type": "user", "message": {"role": "user", "content": text}}
            path.write_text(json.dumps(entry) + "\n", encoding="utf-8")
        call = {"transcript_path": str(session), "agent_id": agent, "tool_name": tool}
        call["tool_input"] = {"file_path": str(ROOT / file)}
        done = subprocess.run(
            [sys.executable, HOOK], input=json.dumps(call), capture_output=True, text=True
        )
    ok = done.returncode == want
    failed += not ok
    if not ok:
        print(f"FAIL  {tool} {file}: exit code {done.returncode}, not {want}\n{done.stderr}")


for name in (
    "BRIEF.md",
    "LEAGUE.md",
    "guides/_how-to-play-cedh.md",
    "guides/rog-si.md",
    "guides/kinnan.md",
):
    check(0, "Read", "league/" + name)
for name in (
    "briefs/pilot-02/rog-si.md",
    "decks/rog-si.txt",
    "decks/kinnan.txt",
    "primers/rog-si-author.txt",
):
    check(0, "Read", "league/" + name)
for tool in ("Read", "Edit"):
    check(0, tool, "league/notebooks/pilots/pilot-02/rog-si.md")
    check(2, tool, "league/notebooks/pilots/pilot-09/rog-si.md")  # another pilot of the same deck
    check(2, tool, "league/notebooks/pilots/pilot-01/kinnan.md")
    check(2, tool, "league/notebooks/rog-si.md")  # what new pilots start from
    check(2, tool, "league/briefs/pilot-09/rog-si.md")
    check(2, tool, "league/decks/../notebooks/pilots/pilot-01/kinnan.md")
    check(2, tool, "league/primers/kinnan-author.txt")
    check(2, tool, "league/games/game-1/transcript.log")
    check(2, tool, "records/league/guides/kinnan.md")
    check(2, tool, "../elsewhere.txt")
for name in ("guides/rog-si.md", "guides/kinnan.md", "decks/rog-si.txt", "LEAGUE.md"):
    check(2, "Edit", "league/" + name)
check(2, "Read", "league/LEAGUE.md", prompt="Play a game.")
check(2, "Read", "league/LEAGUE.md", prompt=PROMPT.replace("{PILOT}", "pilot-02/no-such-deck"))
TWO = ROG_SI + " Compare league/notebooks/pilots/pilot-01/kinnan.md."
for name in ("pilot-01/kinnan", "pilot-02/rog-si"):
    check(2, "Read", f"league/notebooks/pilots/{name}.md", prompt=TWO)
check(1, "Read", "league/LEAGUE.md", agent="unknown")  # a crash. onFailure refuses the call

print("FAIL" if failed else "PASS")
sys.exit(failed > 0)
