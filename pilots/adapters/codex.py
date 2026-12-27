"""OpenAI's Codex: codex exec without its shell, so that the table's tools are all it has."""

import json
import math

from ..types import SeatContext, UsageStats
from .base import CLI_OPTIONS, CliAdapter, Launch, Reply, json_lines, tool_timeout_ms


class CodexAdapter(CliAdapter):
    kind = "codex"
    program = "codex"
    supported_options = CLI_OPTIONS | {"effort"}

    def launch(self, ctx: SeatContext) -> Launch:
        spec, (program, *args) = ctx.spec, ctx.mcp_command
        settings = {
            "approval_policy": "never",
            "web_search": "disabled",
            # The read-only sandbox lets a shell read every file, such as other pilots' notebooks.
            "features.shell_tool": False,
            # Codex cuts the middle out of longer replies. Its default, about 10,000 tokens, is too short for a long prompt.
            "tool_output_token_limit": 125_000,
            "mcp_servers.table.command": program,
            "mcp_servers.table.args": args,
            # By name, so that Codex takes the value from its environment and not from its command line.
            "mcp_servers.table.env_vars": list(ctx.mcp_env),
            "mcp_servers.table.tool_timeout_sec": math.ceil(tool_timeout_ms(ctx) / 1000),
            "mcp_servers.table.startup_timeout_sec": 60,
            "mcp_servers.table.required": True,  # stop at once if the table's tools are missing
            # Otherwise approval_policy "never" refuses the tools instead of asking.
            "mcp_servers.table.default_tools_approval_mode": "approve",
        }
        if spec.effort:
            settings["model_reasoning_effort"] = spec.effort
        command = [
            *self.executable(spec),
            "exec",
            "--skip-git-repo-check",
            "--sandbox",
            "read-only",
        ]
        # The user's own settings could add other MCP servers.
        command += ["-C", str(ctx.workdir), "--json", "--ephemeral", "--ignore-user-config"]
        for key, value in settings.items():
            command += ["-c", f"{key}={json.dumps(value)}"]  # this JSON is also valid TOML
        if spec.model:
            command += ["-m", spec.model]
        return Launch([*command, *spec.extra_args, "-"], dict(ctx.mcp_env), ctx.combined_prompt)

    def parse(self, stdout: str) -> Reply:
        text, error, usage = "", None, UsageStats()
        for event in json_lines(stdout):
            kind, item = event.get("type"), event.get("item") or {}
            if kind == "item.completed" and item.get("type") == "agent_message":
                text = item.get("text") or text
            elif kind == "item.completed" and item.get("type") == "mcp_tool_call":
                usage.tool_calls += 1
            elif kind == "turn.completed":
                used = event.get("usage") or {}
                usage.input_tokens = used.get("input_tokens") or 0
                usage.cached_tokens = used.get("cached_input_tokens") or 0
                usage.output_tokens = used.get("output_tokens") or 0
                error = None  # an error before this was one that Codex got over
            elif kind == "turn.failed":
                error = str((event.get("error") or {}).get("message") or "the run failed")
            elif kind == "error":
                error = str(event.get("message") or "unknown error")
        return Reply(text or ("" if error else stdout.strip()), usage, error)
