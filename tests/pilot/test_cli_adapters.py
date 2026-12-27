"""What each coding agent is started with, what it is denied, and what its answers say."""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pilot_helpers import (
    OUT,
    PILOTS,
    ROOT,
    TOKENS,
    World,
    check,
    clean_environment,
    finish,
    has,
    refusal,
)

from pilots.adapters import CLI_ADAPTERS, get_adapter
from pilots.sandbox import cleanup, start_notebook
from pilots.types import PilotSpec
from table.pilot_tools import MORE_SPEC, TOOL_SPECS

clean_environment()
world = World()
refused = refusal(ValueError)
TOKEN = TOKENS[1]
SECRET = {"MTG_TOKEN": TOKEN}

# --- each pilot's folder, notebook and MCP server
claude = PilotSpec("claude", "opus", wait_ms=50000)
usual = (world.league / f"notebooks/pilots/{PILOTS[1]}.md").read_bytes()
ctx = world.context(claude)
compose = ["docker", "compose", "-f", str(ROOT / "compose.yaml"), "--project-directory", str(ROOT)]
serve_seat = ["exec", "-T", "-e", "MTG_TOKEN", "table", "python3", "table/mcp_server.py"]
want = [*compose, *serve_seat, "--pilot", "pilot-02/rog-si", "--wait-ms", "50000", "--port", "8099"]
check("the server in the container", ctx.mcp_command == want, ctx.mcp_command)
check("its token is in the environment", ctx.mcp_env == SECRET, ctx.mcp_env)
check("and not in its command line", TOKEN not in " ".join(ctx.mcp_command), ctx.mcp_command)
check("the folder is new and empty", ctx.workdir.is_dir() and not list(ctx.workdir.iterdir()))
check("shared: the pilot's lasting notebook", ctx.notebook_rel_path is None)
ctx = world.context(claude, notebook_mode="by-pilot")
own = "notebooks/by-pilot/claude-opus/pilot-02/rog-si.md"
check("by-pilot: a copy for this model", ctx.notebook_rel_path == own, ctx.notebook_rel_path)
want += ["--notebook-path", f"/repo/league/{own}"]
check("the container's path of it", ctx.mcp_command == want, ctx.mcp_command)
check("nothing is written yet", not (world.league / "notebooks/by-pilot").exists())
start_notebook(ctx)
check("it starts as a copy", (world.league / own).read_bytes() == usual)
cleanup(ctx)
check("it stays after the game", (world.league / own).is_file() and not ctx.workdir.exists())
ctx = world.context(claude, mcp_mode="local", notebook_mode="ephemeral")
once = world.league / "notebooks/ephemeral/r1/p1-rog-si.md"
want = [sys.executable, str(ROOT / "table/mcp_server.py"), "--pilot", "pilot-02/rog-si"]
want += ["--wait-ms", "50000", "--port", "8099", "--league-dir", str(world.league)]
want += ["--host", "127.0.0.1", "--notebook-path", str(once)]
check("the server on this machine", ctx.mcp_command == want, ctx.mcp_command)
check("with its token in the environment", ctx.mcp_env == SECRET, ctx.mcp_env)
start_notebook(ctx)
check("ephemeral: a copy for one game", once.read_bytes() == usual)
cleanup(ctx)
gone = not once.parent.parent.exists() and not ctx.workdir.exists()
check("it is gone after the game", gone, list(world.league.rglob("*")))

# --- the prompts
check("the system prompt survives cmd.exe", not set(ctx.system_prompt) & set('"%\r\n'))
for x in TOOL_SPECS:
    check(f"the system prompt names {x['name']}", x["name"] in ctx.system_prompt)
for part in (
    "(file name: rog-si)",
    "game 7",
    "seat P1",
    "P2 Kinnan (kinnan, pilot-03)",
    "BRIEF.md",
):
    check(f"the first message has {part}", part in ctx.user_prompt, ctx.user_prompt)
own = f"Your notebook is notebooks/pilots/{PILOTS[1]}.md."
check("and the notebook", own in ctx.user_prompt, ctx.user_prompt)
check("and the primer", "primers/rog-si-author.txt" in ctx.user_prompt, ctx.user_prompt)


# --- every coding agent keeps the token out of every command line
def launched(spec, **k):
    ctx = world.context(spec, **k)
    launch = get_adapter(spec.kind).launch(ctx)
    argv = " ".join([*launch.command, *ctx.mcp_command])
    check(f"{spec.kind}: no command line has the token", TOKEN not in argv, argv)
    texts = (ctx.system_prompt, ctx.user_prompt, launch.stdin)
    clean = not any(t in x for t in (*TOKENS, OUT) for x in texts)
    check(f"{spec.kind}: no prompt has a token or the folder with the logs", clean, texts)
    if spec.extra_args:
        check(f"{spec.kind}: extra_args are passed on", has(launch.command, "--more"), launch)
    return ctx, launch, launch.command


def read(ctx, name):
    return json.loads((ctx.workdir / name).read_text("utf-8"))


# --- a program that cuts long replies gets them in parts
for kind, limit in (("agy", "10000"), ("cmd", "10000"), ("gemini", "38000"), ("claude", None)):
    for mode in ("docker", "local"):
        ctx = world.context(PilotSpec(kind), mcp_mode=mode)
        argv = ctx.mcp_command
        got = argv[argv.index("--max-reply-bytes") + 1] if "--max-reply-bytes" in argv else None
        check(f"{kind}: how long a reply may be, {mode}", got == limit, argv)
    told = "one more tool, more:" in ctx.system_prompt
    check(f"{kind}: its prompt names more if it has it", told == bool(limit), ctx.system_prompt)
    check(f"{kind}: and survives cmd.exe", not set(ctx.system_prompt) & set('"%\r\n'))

more = {"extra_args": ["--more"]}
specs = [PilotSpec(x.kind, command=["a"] if x.kind == "cmd" else None) for x in CLI_ADAPTERS]
for spec in specs:
    for mode in ("docker", "local"):
        launched(spec, mcp_mode=mode)

# --- claude
ctx, launch, command = launched(
    PilotSpec("claude", "opus", effort="high", max_budget_usd=5, command=["my-claude"], **more)
)
server = read(ctx, "mcp.json")["mcpServers"]["table"]
good = [server["command"], *server["args"]] == ctx.mcp_command and server["env"] == SECRET
check("claude: the server", good and server["type"] == "stdio", server)
for part in (
    ("my-claude", "-p"),
    ("--tools", ""),
    ("--strict-mcp-config",),
    ("--mcp-config", str(ctx.workdir / "mcp.json")),
    ("--allowedTools", "mcp__table__*"),
    ("--permission-mode", "dontAsk"),
    ("--disable-slash-commands",),
    ("--no-session-persistence",),
    ("--output-format", "json"),
    ("--system-prompt", ctx.system_prompt),
    ("--model", "opus"),
    ("--effort", "high"),
    ("--max-budget-usd", "5"),
):
    check(f"claude: {part[0]}", has(command, *part), command)
want = {"CLAUDE_CODE_DISABLE_ADVISOR_TOOL": "1", "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1"}
want |= {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "MCP_TOOL_TIMEOUT": "600000"}
want |= {"FORCE_PROMPT_CACHING_5M": "1"}
check("claude: no advisor, no other instructions, and patience", launch.env == want, launch.env)
check("claude: the prompt is on stdin", launch.stdin == ctx.user_prompt)
minutes = ctx.mcp_command[ctx.mcp_command.index("--wait-ms") + 1]
check("claude: asks again before its cache forgets the game", int(minutes) < 300_000, minutes)
check("claude: --settings", has(command, "--settings", str(ctx.workdir / "settings.json")), command)


def hook(event, stdin=b""):
    """Runs what Claude Code would run at this event."""
    ran = read(ctx, "settings.json")["hooks"][event][0]["hooks"][0]
    argv = [ran["command"], *ran["args"]]
    return subprocess.run(argv, input=stdin, capture_output=True, check=True).stdout.decode()


said = hook("PreCompact")
check("claude: a summary keeps the deals and the first message", "deals" in said, said)
real = "asks for a summary" in ctx.system_prompt and "program that runs you" in said
check("claude: the pilot knows that the request for a summary is real", real, ctx.system_prompt)
check("claude: hook output is not cut", "Magic" in said and len(said) < 10_000, len(said))
ctx.log_dir.mkdir(parents=True, exist_ok=True)
for x in (b'{"compact_summary": "one", "cwd": "/home/me"}', b'{"compact_summary": "two"}\n'):
    hook("PostCompact", x)
log = ctx.log_dir / f"{ctx.log_name}.compactions.jsonl"
said = [json.loads(x)["summary"] for x in log.read_text("utf-8").splitlines()]
check("claude: the summaries are logged", said == ["one", "two"], said)
ctx, launch, command = launched(PilotSpec("claude", "haiku", max_context_tokens=130_000))
lasting = has(command, "--system-prompt-file", str(ctx.workdir / "system.txt"))
check("claude: a system prompt that outlasts summaries", lasting, command)
check("claude: and no other", "--system-prompt" not in command, command)
said = (ctx.workdir / "system.txt").read_text("utf-8")
check("claude: it begins as for every pilot", said.startswith(ctx.system_prompt), said[:300])
kept = (
    "BRIEF.md",
    "LEAGUE.md",
    "guides/_how-to-play-cedh.md",
    "guides/rog-si.md",
    "decks/rog-si.txt",
)
for name in kept:
    text = (world.league / name).read_text("utf-8").strip()
    check(f"claude: it has {name}", f"===== {name} =====\n{text}\n" in said, said[-300:])
check("claude: and no other file", said.count("\n===== ") == len(kept), said)
check("claude: no token or folder with the logs", not any(x in said for x in (*TOKENS, OUT)))
window = launch.env.get("CLAUDE_CODE_AUTO_COMPACT_WINDOW")
check("claude: each pilot has its own limit", window == "130000", launch.env)
said = " ".join(get_adapter("claude").problems(PilotSpec("claude", max_context_tokens=90_000)))
check("claude: a limit that Claude Code would raise is refused", "at least 100000" in said, said)

# --- codex
ctx, launch, command = launched(PilotSpec("codex", "gpt-x", effort="high", **more))
for part in (
    ("exec", "--skip-git-repo-check"),
    ("--sandbox", "read-only"),
    ("-C", str(ctx.workdir)),
    ("--json",),
    ("--ignore-user-config",),
    ("-c", 'approval_policy="never"'),
    ("-c", 'web_search="disabled"'),
    ("-c", "features.shell_tool=false"),
    ("-c", "tool_output_token_limit=125000"),
    ("-c", 'mcp_servers.table.command="docker"'),
    ("-c", "mcp_servers.table.args=" + json.dumps(ctx.mcp_command[1:])),
    ("-c", 'mcp_servers.table.env_vars=["MTG_TOKEN"]'),
    ("-c", "mcp_servers.table.tool_timeout_sec=600"),
    ("-c", 'mcp_servers.table.default_tools_approval_mode="approve"'),
    ("-c", 'model_reasoning_effort="high"'),
    ("-m", "gpt-x"),
):
    check(f"codex: {' '.join(part)[:60]}", has(command, *part), command)
check("codex: its environment has the token", launch.env == SECRET, launch.env)
check("codex: the prompt is on stdin", command[-1] == "-" and ctx.system_prompt in launch.stdin)

# --- gemini
ctx, launch, command = launched(PilotSpec("gemini", "gemini-x", **more))
settings = read(ctx, ".gemini/settings.json")
allowed = settings["tools"]
# Only MCP tools of the table: a list of its own, so that no built-in tool is on it, and nothing else in tools.
check("gemini: an allowlist of the table's tools", allowed == {"core": ["mcp_table_*"]}, settings)
check("gemini: no list of denied tools to fall behind", "excludeTools" not in settings, settings)
check("gemini: waiting is not a loop", settings["model"]["disableLoopDetection"], settings)
server = settings["mcpServers"]["table"]
good = [server["command"], *server["args"]] == ctx.mcp_command and server["env"] == SECRET
check("gemini: the server", good and server["trust"] and server["timeout"] == 600_000, server)
for part in (("-p", ""), ("--allowed-mcp-server-names", "table"), ("-m", "gemini-x")):
    check(f"gemini: {part[0]}", has(command, *part), command)
check("gemini: trusts its folder", launch.env == {"GEMINI_CLI_TRUST_WORKSPACE": "true"}, launch)

# --- agy
spec = PilotSpec("agy", "gemini-y", effort="high", wait_ms=539_500, timeout_s=90, **more)
ctx, launch, command = launched(spec)
server = read(ctx, ".agents/mcp_config.json")["mcpServers"]["table"]
good = [server["command"], *server["args"]] == ctx.mcp_command and server["env"] == SECRET
check("agy: the server", good, server)
check("agy: its patience, in seconds", server["timeoutSeconds"] == 600, server)
names = [x["name"] for x in (*TOOL_SPECS, MORE_SPEC)]
check(
    "agy: all the tools are loaded at once",
    server["tools"] == {x: {"eager": True} for x in names},
    server["tools"],
)
settings = read(ctx, "agy-settings.json")
denied = ["command(*)", "read_file(*)", "write_file(*)", "read_url(*)", "execute_url(*)"]
want = {
    "disableSlashCommands": True,
    "agentMode": "",
    "trustedWorkspaces": [str(ctx.workdir)],
    "permissions": {"allow": ["mcp(table/*)"], "deny": [*denied, "download_url(*)"]},
}
check("agy: every action is denied but the table's", settings == want, settings)
agent = (ctx.workdir / ".agents/agents/pilot.md").read_text("utf-8")
listed = agent.split("tools:\n")[1].split("mainAgent")[0].split()
check("agy: its agent lists no tool but the plan it keeps", listed == ["-", "update_steps"], agent)
check("agy: and is no subagent", "\nsubagent: false\n" in agent, agent)
for part in (
    ("--agent", "pilot"),
    ("--input-format", "stream-json"),
    ("--output-format", "stream-json"),
    ("--disable-slash-commands",),
    ("--no-server",),
    ("--print-timeout", "90s"),
    ("--settings", str(ctx.workdir / "agy-settings.json")),
    ("--model", "gemini-y"),
    ("--effort", "high"),
):
    check(f"agy: {part[0]}", has(command, *part), command)
check("agy: nothing skips its permissions", "--dangerously-skip-permissions" not in command)
check("agy: no --print, which takes the prompt as its value", "--print" not in command, command)
event = json.loads(launch.stdin)
want = {"event": "user", "message": {"content": ctx.combined_prompt}}
check("agy: the prompt is one event on stdin", event == want and launch.stdin.endswith("\n"), event)
check("agy: no limit unless its profile has one", launch.env == {}, launch.env)
ctx, launch, command = launched(PilotSpec("agy", "gemini-y", max_context_tokens=100_000))
limit = {"AGY_CLI_AUTO_COMPACT_OVERRIDE": "100000"}
check("agy: each pilot has its own limit", launch.env == limit, launch.env)
said = (ctx.workdir / ".agents/agents/pilot.md").read_text("utf-8")
same = said.startswith(agent.split("---\n")[1].join(["---\n"] * 2) + ctx.system_prompt)
check("agy: its agent is the same, and has the system prompt", same, said[:600])
for name in kept:
    text = (world.league / name).read_text("utf-8").strip()
    check(
        f"agy: a summary cannot drop {name}", f"===== {name} =====\n{text}\n" in said, said[-300:]
    )
check("agy: a summary keeps the deals", "deals and promises" in said, said[-900:])
check("agy: no token or folder with the logs", not any(x in said for x in (*TOKENS, OUT)))
event = json.loads(launch.stdin)["message"]["content"]
check("agy: the first message is the rest of the prompt", event == ctx.user_prompt, event)
said = " ".join(get_adapter("agy").problems(PilotSpec("agy", max_context_tokens=30_000)))
check("agy: a limit that its files nearly fill is refused", "at least 50000" in said, said)

# --- opencode
spec = PilotSpec("opencode", "a/b", effort="max", wait_ms=540_000, **more)
ctx, launch, command = launched(spec)
config = read(ctx, "opencode.json")
want = {"type": "local", "command": ctx.mcp_command, "environment": SECRET, "timeout": 600_000}
check("opencode: the server", config["mcp"]["table"] == want, config)
want = [("*", "deny"), ("table_*", "allow")]
limits = config["tool_output"]
check(
    "opencode: long replies are not cut",
    limits["max_bytes"] >= 200_000 and limits["max_lines"] >= 10_000,
)
check("opencode: only the table's tools", list(config["permission"].items()) == want, config)
for part in (("run", "--dir", str(ctx.workdir), "--pure", "--auto"), ("--format", "json")):
    check(f"opencode: {part[0]}", has(command, *part), command)
check("opencode: model and effort", has(command, "-m", "a/b", "--variant", "max"), command)
check("opencode: the prompt is on stdin", launch.stdin == ctx.combined_prompt)

# --- any other agent
places = ["{seat}", "{deck}", "{model}", "{effort}", "{workdir}", "{mcp_config}", "{seat_json}"]
places += ["{prompt_file}", "{system_prompt_file}", "--x={combined_prompt_file}", "{other}"]
ctx, launch, command = launched(PilotSpec("cmd", "m", command=["my-agent", *places], **more))
files = [ctx.workdir / x for x in ("mcp.json", "seat.json", "prompt.txt", "system_prompt.txt")]
want = ["my-agent", "P1", "rog-si", "m", "", str(ctx.workdir), *map(str, files)]
want += [f"--x={ctx.workdir / 'combined_prompt.txt'}", "{other}", "--more"]
check("cmd: the places are filled", command == want, command)
check("cmd: the files are there", all(x.is_file() for x in files))
server = read(ctx, "mcp.json")["mcpServers"]["table"]
check("cmd: the server has the token", server["env"] == SECRET, server)
seat_json = files[1].read_text("utf-8")
check("cmd: seat.json has the seat", json.loads(seat_json)["deck"] == "rog-si", seat_json)
check("cmd: but not the token", not any(x in seat_json for x in (*TOKENS, OUT)), seat_json)
check("cmd: the prompt is only in the files", launch.stdin == "")
ctx, launch, command = launched(PilotSpec("cmd", command=["my-agent"], **more))
check("cmd: or on stdin", launch.stdin == ctx.combined_prompt)
why = refused(get_adapter("cmd").launch, world.context(PilotSpec("cmd")))
check("cmd: needs a command", "needs a command" in why, why)
got = get_adapter("cmd").problems(PilotSpec("cmd"))
check("cmd: found before the table opens", "a cmd pilot needs a command" in got, got)
for option in ("model", "effort"):
    spec = PilotSpec("cmd", command=[sys.executable], **{option: "x"})
    got = get_adapter("cmd").problems(spec)
    good = len(got) == 1 and f"no {{{option}}}" in got[0]
    check(f"cmd: a {option} that the command does not take is refused", good, got)
    for where in ("command", "extra_args"):
        spec = PilotSpec("cmd", command=[sys.executable], **{option: "x"})
        getattr(spec, where).append(f"--{option}={{{option}}}")
        got = get_adapter("cmd").problems(spec)
        check(f"cmd: a {option} with a place in {where}", not got, got)
missing = PilotSpec("codex", command=["no-such-program"])
got = get_adapter("codex").problems(missing)
check("a missing program is found early", got and "not installed" in got[0], got)

# --- a dry run shows no secret
hidden = {"command": ["no-such-program", "--api-key=in-command"], "extra_args": ["in-extra-args"]}
for kind in [x.kind for x in CLI_ADAPTERS]:
    ctx = world.context(PilotSpec(kind, env={"A": "in-env"}, **hidden))
    shown = json.dumps(get_adapter(kind).describe(ctx))
    leaked = [x for x in ("in-command", "in-extra-args", "in-env", TOKEN) if x in shown]
    check(f"{kind}: hides command, extra_args, env and token", not leaked, shown)
    check(f"{kind}: and says so", "(from the roster)" in shown, shown)

# --- what the agents answer
said = {"type": "result", "result": "I won.", "total_cost_usd": 1.5, "num_turns": 9}
said["usage"] = {"input_tokens": 1, "output_tokens": 2, "cache_read_input_tokens": 3}
said[
    "modelUsage"
] = {  # also the summaries, which usage leaves out, and the requests to other models
    "opus": {
        "inputTokens": 5,
        "cacheCreationInputTokens": 4,
        "cacheReadInputTokens": 300,
        "outputTokens": 20,
    },
    "haiku": {"inputTokens": 1},
}
reply = get_adapter("claude").parse("a warning\n" + json.dumps(said))
used = reply.usage
got = (reply.text, reply.error, used.input_tokens, used.cached_tokens, used.output_tokens)
check("claude: reads the answer", got == ("I won.", None, 310, 300, 20), reply)
check("claude: and what it cost", used.cost_usd == 1.5, reply)
reply = get_adapter("claude").parse(json.dumps({**said, "is_error": True, "result": "No login"}))
check("claude: reads an error", reply.error == "No login", reply)
check("claude: takes plain text", get_adapter("claude").parse("Hi {\n").text == "Hi {")

events = [
    {"type": "error", "message": "Reconnecting"},
    {"type": "item.completed", "item": {"type": "agent_message", "text": "Hello"}},
    {"type": "item.completed", "item": {"type": "mcp_tool_call", "tool": "wait"}},
    {"type": "item.completed", "item": {"type": "agent_message", "text": "I won."}},
    {"type": "turn.completed", "usage": {"input_tokens": 5, "cached_input_tokens": 4}},
]
reply = get_adapter("codex").parse("\n".join(map(json.dumps, events)))
got = (reply.text, reply.error, reply.usage.input_tokens, reply.usage.tool_calls)
check("codex: reads the events", got == ("I won.", None, 5, 1), reply)
reply = get_adapter("codex").parse('{"type":"turn.failed","error":{"message":"no quota"}}')
check("codex: reads an error", reply.error == "no quota", reply)

tokens = {"prompt": 50, "cached": 40, "candidates": 6, "thoughts": 1}
said = {"response": "I won.", "stats": {"models": {"g": {"tokens": tokens}}}}
said["stats"]["tools"] = {"totalCalls": 3}
reply = get_adapter("gemini").parse(json.dumps(said, indent=2))
got = (reply.text, reply.usage.input_tokens, reply.usage.output_tokens, reply.usage.tool_calls)
check("gemini: reads the answer", got == ("I won.", 50, 7, 3), reply)
reply = get_adapter("gemini").parse('{"error": {"message": "no quota"}}')
check("gemini: reads an error", reply.error == "no quota", reply)

usage = {"input_tokens": 278, "output_tokens": 4, "cache_read_tokens": 30214, "total_tokens": 282}
envelope = {"status": "SUCCESS", "response": "I won.\n", "usage": usage}
events = [{"event": "init", "init": {}}, {"event": "result", "result": envelope}]
for name, text in (
    ("the events", "a warning\n" + "\n".join(map(json.dumps, events))),
    ("one envelope", json.dumps(envelope)),
):
    reply = get_adapter("agy").parse(text)
    used = reply.usage
    got = (reply.text, reply.error, used.input_tokens, used.cached_tokens, used.output_tokens)
    check(f"agy: reads {name}", got == ("I won.", None, 30492, 30214, 4), reply)
kinds = ("user_input", "agent_response", "tool", "agent_response", "checkpoint", "agent_response")
steps = [{"state": "ACTIVE", "step_type": "tool"}]
steps += [{"state": "DONE", "step_type": x} for x in kinds]
steps = [{"event": "step_update", "step_update": x} for x in steps]
used = get_adapter("agy").parse("\n".join(map(json.dumps, [*steps, *events]))).usage
got = (used.api_calls, used.tool_calls, used.compactions)
check("agy: counts requests, calls and summaries", got == (4, 1, 1), used)
failed = {"status": "ERROR", "response": "", "error": "no quota"}
reply = get_adapter("agy").parse(json.dumps({"event": "result", "result": failed}))
check("agy: reads an error", reply.error == "no quota", reply)
reply = get_adapter("agy").parse('{"status": "WAITING", "response": ""}')
check("agy: another status is an error", reply.error == "agy ended with status WAITING.", reply)
check("agy: takes plain text", get_adapter("agy").parse("Sign in first").text == "Sign in first")

tokens = {"input": 5, "output": 6, "reasoning": 1, "cache": {"read": 40, "write": 2}}
events = [
    {"type": "text", "part": {"messageID": "m1", "text": "Hello"}},
    {"type": "tool_use", "part": {"messageID": "m1", "tool": "table_wait"}},
    {"type": "step_finish", "part": {"cost": 0.5, "tokens": tokens}},
    {"type": "text", "part": {"messageID": "m2", "text": "I "}},
    {"type": "text", "part": {"messageID": "m2", "text": "won."}},
    {"type": "step_finish", "part": {"cost": 0.25, "tokens": tokens}},
]
reply = get_adapter("opencode").parse("\n".join(map(json.dumps, events)))
used = reply.usage
got = (reply.text, used.input_tokens, used.output_tokens, used.tool_calls, used.cost_usd)
check("opencode: reads the events", got == ("I won.", 94, 14, 1, 0.75), reply)
reply = get_adapter("opencode").parse('{"type":"error","error":{"data":{"message":"no model"}}}')
check("opencode: reads an error", reply.error == "no model", reply)

world.close()
finish()
