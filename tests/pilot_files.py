#!/usr/bin/env python3
"""pilot_files.py : checks which files the pilot agent's hook lets a pilot read and edit. Needs no container."""

import ast
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / ".claude/hooks/pilot_files.py"
PROMPT = (ROOT / "rules/PILOT-PROMPT.txt").read_text(encoding="utf-8")
ROG_SI = PROMPT.replace("{FILE}", "rog-si").replace("{PILOT}", "pilot-02/rog-si")
failed = 0


def check(want, tool, file, prompt=ROG_SI, agent="a1"):
    """Checks the exit code of the hook: 0 lets the call through, 2 refuses it."""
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


def check_old_python():
    """The hook runs with the system's python3, which is 3.9 on macOS, and imports table/pilot_tools.py. There a
    union such as Path | None fails, unless it is in an annotation that is never evaluated."""
    global failed
    source = (ROOT / "table/pilot_tools.py").read_text(encoding="utf-8")
    tree = ast.parse(source, feature_version=(3, 9))
    later = any(
        isinstance(x, ast.ImportFrom)
        and x.module == "__future__"
        and any(name.name == "annotations" for name in x.names)
        for x in tree.body
    )
    for node in list(ast.walk(tree)):
        for part in ("annotation", "returns"):
            if getattr(node, part, None):
                setattr(node, part, None)

    def is_type(x):
        if isinstance(x, ast.Constant):
            return x.value is None
        builtin = ("bool", "bytes", "dict", "float", "int", "list", "object", "set", "str", "tuple")
        return isinstance(x, ast.Name) and (
            x.id in builtin or x.id[:1].isupper() and not x.id.isupper()
        )

    unions = [
        x.lineno
        for x in ast.walk(tree)
        if isinstance(x, ast.BinOp)
        and isinstance(x.op, ast.BitOr)
        and (is_type(x.left) or is_type(x.right))
    ]
    if not later or unions:
        failed += 1
        print(
            f"FAIL  table/pilot_tools.py on Python 3.9: annotations from __future__ {later}, unions {unions}"
        )


check_old_python()
RULES = ("rules/BRIEF.md", "rules/LEAGUE.md", "rules/how-to-play-cedh.md")
DECKS = ("decks/rog-si/main.txt", "decks/rog-si/guide.md")
DECKS += ("decks/kinnan/main.txt", "decks/kinnan/guide.md")  # an opponent's
for name in (*RULES, *DECKS, "league/briefs/pilot-02/rog-si.md"):
    check(0, "Read", name)
    check(2, "Edit", name)
for tool in ("Read", "Edit"):
    check(0, tool, "league/notebooks/pilots/pilot-02/rog-si.md")
    check(2, tool, "league/notebooks/pilots/pilot-09/rog-si.md")  # another pilot of the same deck
    check(2, tool, "league/notebooks/pilots/pilot-01/kinnan.md")
    check(2, tool, "rules/notebook-template.md")  # what new pilots start from
    check(2, tool, "rules/PILOT-PROMPT.txt")
    check(2, tool, "league/briefs/pilot-09/rog-si.md")
    check(2, tool, "decks/kinnan/../../league/notebooks/pilots/pilot-01/kinnan.md")
    for name in ("cards.md", "lines.txt", "practice.md", "primer.txt"):
        check(2, tool, f"decks/rog-si/{name}")
    check(2, tool, "decks/_template/guide.md")
    check(2, tool, "examples/setup.toml")
    check(2, tool, "scripts/start.sh")
    check(2, tool, "league/games/game-1/transcript.log")
    check(2, tool, "league/20261225-2238-3f9a/game-0/transcript.log")
    check(2, tool, "league/pilot-logs/0-20261225-223800/P0-kinnan.jsonl")
    check(2, tool, "gamelogs/leagues/20261225-2238-3f9a/game-0/transcript.log")
    check(2, tool, "gamelogs/leagues/20261225-2238-3f9a/notebooks/pilots/pilot-01/kinnan.md")
    check(2, tool, "records/league/guides/kinnan.md")
    check(2, tool, "../elsewhere.txt")
MORE = ROG_SI + " More of what you have learned is in league/notebooks/pilots/pilot-02/matchups.md."
check(0, "Read", "league/notebooks/pilots/pilot-02/matchups.md", prompt=MORE)
check(2, "Edit", "league/notebooks/pilots/pilot-02/matchups.md", prompt=MORE)
check(0, "Edit", "league/notebooks/pilots/pilot-02/rog-si.md", prompt=MORE)
check(2, "Read", "league/notebooks/pilots/pilot-09/matchups.md", prompt=MORE)
start = (ROOT / "scripts/start.sh").read_text(encoding="utf-8")
BARE = ROG_SI + re.search(r' You play without guides[^"]*', start)[0]
for name in ("decks/rog-si/guide.md", "decks/kinnan/guide.md", "rules/how-to-play-cedh.md"):
    check(2, "Read", name, prompt=BARE)
check(2, "Read", "league/briefs/pilot-02/rog-si.md", prompt=BARE)
for name in (
    *("rules/BRIEF.md", "rules/LEAGUE.md", "decks/rog-si/main.txt", "decks/kinnan/main.txt"),
    "league/notebooks/pilots/pilot-02/rog-si.md",
):
    check(0, "Read", name, prompt=BARE)
check(2, "Read", "league/setups/12.toml")  # it has the seed, which gives away every hand
check(2, "Read", "rules/LEAGUE.md", prompt="Play a game.")
check(2, "Read", "rules/LEAGUE.md", prompt=PROMPT.replace("{PILOT}", "pilot-02/no-such-deck"))
TWO = ROG_SI + " Compare league/notebooks/pilots/pilot-01/kinnan.md."
for name in ("pilot-01/kinnan", "pilot-02/rog-si"):
    check(2, "Read", f"league/notebooks/pilots/{name}.md", prompt=TWO)
check(1, "Read", "rules/LEAGUE.md", agent="unknown")  # a crash. onFailure refuses the call

print("FAIL" if failed else "PASS")
sys.exit(failed > 0)
