"""Claude Code: claude -p with no tools but the table's."""

import json

from ..types import SeatContext, UsageStats
from .base import (
    CLI_OPTIONS,
    CliAdapter,
    Launch,
    Reply,
    json_object,
    tool_timeout_ms,
    write_mcp_json,
)


class ClaudeAdapter(CliAdapter):
    kind = "claude"
    program = "claude"
    supported_options = CLI_OPTIONS | {"effort", "max_budget_usd"}

    def launch(self, ctx: SeatContext) -> Launch:
        spec = ctx.spec
        config = write_mcp_json(ctx, ctx.workdir / "mcp.json", type="stdio")
        command = [*self.executable(spec), "-p", "--tools", "", "--strict-mcp-config"]
        command += ["--mcp-config", str(config), "--allowedTools", "mcp__table__*"]
        command += ["--permission-mode", "dontAsk", "--disable-slash-commands"]
        command += ["--no-session-persistence", "--output-format", "json"]
        command += ["--system-prompt", ctx.system_prompt]
        if spec.model:
            command += ["--model", spec.model]
        if spec.effort:
            command += ["--effort", spec.effort]
        if spec.max_budget_usd is not None:
            command += ["--max-budget-usd", str(spec.max_budget_usd)]
        env = {
            "CLAUDE_CODE_DISABLE_ADVISOR_TOOL": "1",  # a stronger model must not play for this one
            "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",  # the user's own instructions are not for pilots
            "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",  # the notebook is all that a pilot remembers
            "MCP_TOOL_TIMEOUT": str(tool_timeout_ms(ctx)),
        }
        return Launch(command + spec.extra_args, env, ctx.user_prompt)

    def parse(self, stdout: str) -> Reply:
        data = json_object(stdout)
        if "result" not in data and "usage" not in data:
            return Reply(stdout.strip())
        used = data.get("usage") or {}
        cached = used.get("cache_read_input_tokens") or 0
        fresh = (used.get("input_tokens") or 0) + (used.get("cache_creation_input_tokens") or 0)
        usage = UsageStats(
            input_tokens=fresh + cached,
            output_tokens=used.get("output_tokens") or 0,
            cached_tokens=cached,
            api_calls=data.get("num_turns") or 0,
            cost_usd=data.get("total_cost_usd"),
        )
        text = data.get("result") or ""
        failed = data.get("is_error")
        why = text or json.dumps(data.get("errors") or data.get("subtype") or "unknown error")
        return Reply(text, usage, why if failed else None)
