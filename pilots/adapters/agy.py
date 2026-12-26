"""Google's Antigravity CLI, agy, with every action denied but the table's tools."""

import json
import math

from table.pilot_tools import TOOL_SPECS

from ..types import SeatContext, UsageStats
from .base import (
    CLI_OPTIONS,
    CliAdapter,
    Launch,
    Reply,
    json_lines,
    tool_timeout_ms,
    write_json,
    write_mcp_json,
)

DENIED = ("command", "read_file", "write_file", "read_url", "execute_url", "download_url")
# agy has no permission for its web search or its subagents, so its deny rules cannot refuse them. An agent of the
# workspace has only the built-in tools that it lists, and the MCP servers of the workspace. update_steps is a plan
# that the model keeps for itself: an empty list would give it every tool.
AGENT = """---
name: pilot
description: Plays one seat of a card game with the tools of the table.
tools:
  - update_steps
mainAgent: true
subagent: false
---
You play one seat of a card game. Your tools are those of the table.
"""


class AgyAdapter(CliAdapter):
    """The prompt goes to stdin as one event of --input-format stream-json.

    Not --print: it takes the prompt as its value, on the command line, and agy 1.6.4 refuses it without one."""

    kind = "agy"
    program = "agy"
    supported_options = CLI_OPTIONS | {"effort"}

    def launch(self, ctx: SeatContext) -> Launch:
        spec = ctx.spec
        write_mcp_json(
            ctx,
            ctx.workdir / ".agents" / "mcp_config.json",
            timeoutSeconds=math.ceil(tool_timeout_ms(ctx) / 1000),
            # Otherwise agy reads the schema of a tool from a file first, which it may not do here.
            tools={x["name"]: {"eager": True} for x in TOOL_SPECS},
        )
        settings = {
            "disableSlashCommands": True,
            "agentMode": "",
            "trustedWorkspaces": [str(ctx.workdir)],
            "permissions": {"allow": ["mcp(table/*)"], "deny": [f"{x}(*)" for x in DENIED]},
        }
        config = write_json(ctx.workdir / "agy-settings.json", settings)
        agent = ctx.workdir / ".agents" / "agents" / "pilot.md"
        agent.parent.mkdir(parents=True, exist_ok=True)
        agent.write_text(AGENT, encoding="utf-8", newline="\n")
        command = [*self.executable(spec), "--agent", "pilot", "--input-format", "stream-json"]
        command += ["--output-format", "stream-json", "--disable-slash-commands", "--no-server"]
        command += ["--print-timeout", f"{spec.timeout_s}s", "--settings", str(config)]
        if spec.model:
            command += ["--model", spec.model]
        if spec.effort:
            command += ["--effort", spec.effort]
        prompt = {"event": "user", "message": {"content": ctx.combined_prompt}}
        return Launch(command + spec.extra_args, {}, json.dumps(prompt) + "\n")

    def parse(self, stdout: str) -> Reply:
        data = {}
        for event in json_lines(stdout):
            if event.get("event") == "result":
                data = event.get("result") or {}
            elif "status" in event:  # one envelope alone, as for an error before the first prompt
                data = event
        if not data:
            return Reply(stdout.strip())
        used = data.get("usage") or {}
        cached = used.get("cache_read_tokens") or 0
        usage = UsageStats(
            input_tokens=(used.get("input_tokens") or 0) + cached,  # agy counts these apart
            output_tokens=used.get("output_tokens") or 0,
            cached_tokens=cached,
        )
        error = data.get("error")
        status = data.get("status")
        if not error and status != "SUCCESS":
            error = f"agy ended with status {status}."
        return Reply((data.get("response") or "").strip(), usage, str(error) if error else None)
