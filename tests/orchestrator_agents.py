"""orchestrator_agents.py : checks that the game-orchestrator agent can start pilots and no other agent. Needs no container."""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / ".claude/hooks/orchestrator_agents.py"
failed = 0


def check(name, ok, why=""):
    global failed
    failed += not ok
    if not ok:
        print(f"FAIL  {name}: {why}")


def run(stdin):
    return subprocess.run([sys.executable, HOOK], input=stdin, capture_output=True, text=True)


def call(**tool_input):
    return run(json.dumps({"tool_name": "Agent", "tool_input": {"prompt": "Play.", **tool_input}}))


done = call(subagent_type="pilot")
check("a pilot may be started", done.returncode == 0, done.stderr)
for kind in ("general-purpose", "game-orchestrator", "fork", "Pilot", ""):
    done = call(subagent_type=kind)
    check(f"{kind!r} is refused", done.returncode == 2 and "pilot" in done.stderr, done.stderr)
done = call()
check("a call that names no type is refused", done.returncode == 2, done.stderr)
check("a call that cannot be read fails", run("").returncode != 0)

front = (ROOT / ".claude/agents/game-orchestrator.md").read_text(encoding="utf-8").split("---")[1]
for line in ("PreToolUse:", "- matcher: Agent", HOOK.name, "onFailure: block"):
    check(f"the agent runs the hook: {line}", line in front, front)

print("FAIL" if failed else "PASS")
sys.exit(failed > 0)
