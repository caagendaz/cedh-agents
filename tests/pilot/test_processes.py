"""Running an agent's program: its log, its environment, its end, and what Windows does to its arguments."""

import asyncio
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pilot_helpers import TOKENS, World, check, clean_environment, finish, refusal

from pilots.adapters import get_adapter
from pilots.adapters.base import check_batch_arguments, resolve_executable
from pilots.types import PilotSpec

clean_environment()
world = World()
refused = refusal(ValueError)

AGENT = world.top / "agent.py"
AGENT.write_text(
    """
import json, subprocess, sys, time
sys.stdout.reconfigure(encoding="utf-8")
what, config, *more = sys.argv[1:]
prompt = sys.stdin.buffer.read().decode()
token = json.load(open(config, encoding="utf-8"))["mcpServers"]["table"]["env"]["MTG_TOKEN"]
if what == "hang":
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    print("child", child.pid, flush=True)
    time.sleep(60)
print("my token is", token, "é", "GAME OVER" in prompt, *more)
print("x" * 200_000)
print("trouble with", token, file=sys.stderr)
sys.exit(3 if what == "fail" else 0)
""",
    "utf-8",
)


def play_with(what, **k):
    agent = [sys.executable, str(AGENT), what, "{mcp_config}", "{seat}"]
    ctx = world.context(PilotSpec("cmd", command=agent, **k), log_dir=world.top / f"logs-{what}")
    started = time.monotonic()
    outcome = asyncio.run(get_adapter("cmd").run(ctx))
    return outcome, time.monotonic() - started


outcome, _ = play_with("play")
check("a program plays", (outcome.status, outcome.exit_code) == ("ok", 0), outcome)
check("its reply", outcome.reply.startswith("my token is [token] é True P1"), outcome)
log = Path(outcome.log_file).read_text("utf-8")
check("its whole output is in the log", len(log) > 200_000 and TOKENS[1] not in log, log)
outcome, _ = play_with("fail")
got = (outcome.status, outcome.exit_code, outcome.error)
check("a program fails", got == ("error", 3, "Exit code 3: trouble with [token]"), got)
outcome, seconds = play_with("hang", timeout_s=3)
good = outcome.status == "timeout" and seconds < 25
check("a program that hangs is ended", good, (outcome, seconds))
child = int(re.search(r"child (\d+)", outcome.reply)[1])


def alive(pid):
    if os.name == "nt":
        ask = ["tasklist", "/FI", f"PID eq {pid}", "/NH"]
        return str(pid) in subprocess.run(ask, capture_output=True, text=True).stdout
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    state = Path(f"/proc/{pid}/stat")  # a dead child may wait for its parent
    return not state.exists() or state.read_text().rsplit(")", 1)[1].split()[0] != "Z"


for _ in range(50):
    if not alive(child):
        break
    time.sleep(0.1)
check("also what it started", not alive(child), child)

if os.name == "nt":
    shims = world.top / "shims"
    shims.mkdir()
    (shims / "my-npm-agent").write_text("#!/bin/sh\n")
    (shims / "my-npm-agent.ps1").write_text("exit 1\n")
    # as npm writes them
    (shims / "my-npm-agent.cmd").write_text(f'@ECHO off\n"{sys.executable}" "{AGENT}" %*\n')
    os.environ["PATH"] = f"{shims}{os.pathsep}{os.environ['PATH']}"
    for name in ("my-npm-agent", "my-npm-agent.ps1"):
        got = resolve_executable(name)
        check(f"{name} is the .cmd file", got.lower().endswith("my-npm-agent.cmd"), got)
    spec = PilotSpec("cmd", command=["my-npm-agent", "play", "{mcp_config}"])
    spec.extra_args = ["", "a b", 'args=["compose", "-f", "C:\\\\x y"]']
    outcome = asyncio.run(get_adapter("cmd").run(world.context(spec)))
    want = 'True  a b args=["compose", "-f", "C:\\\\x y"]'
    check("a .cmd file gets its arguments whole", want in outcome.reply, outcome)
    for bad in ("a\nb", "100%", '"a" & b'):
        why = refused(check_batch_arguments, ["x.cmd", "fine", bad])
        check(f"a .cmd file cannot get {bad!r}", "batch file" in why and "argument 2" in why, why)
        check("and the error does not repeat it", bad not in why, why)
        check(f"an .exe can get {bad!r}", not refused(check_batch_arguments, ["x.exe", bad]))
    for kind in ("cmd", "claude"):
        spec = PilotSpec(kind, command=["my-npm-agent"], extra_args=["fine", "--key=se%cret"])
        got = get_adapter(kind).problems(spec)
        good = len(got) == 1 and "extra_args[1]" in got[0] and "se%cret" not in got[0]
        check(f"{kind}: a bad argument is found before the table opens", good, got)
    spec = PilotSpec("cmd", command=["my-npm-agent", "--key=se%cret"])
    got = get_adapter("cmd").problems(spec)
    good = len(got) == 1 and "argument 1" in got[0] and "se%cret" not in got[0]
    check("also one in the command", good, got)
else:
    check("a program on the PATH", resolve_executable("sh").endswith("/sh"))
check(
    "an unknown program keeps its name", resolve_executable("no-such-program") == "no-such-program"
)

world.close()
finish()
