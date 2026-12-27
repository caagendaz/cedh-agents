"""OpenCode, with every tool denied but the table's."""

from ..types import SeatContext, UsageStats
from .base import (
    CLI_OPTIONS,
    CliAdapter,
    Launch,
    Reply,
    json_lines,
    tool_timeout_ms,
    write_json,
)


class OpenCodeAdapter(CliAdapter):
    kind = "opencode"
    program = "opencode"
    supported_options = CLI_OPTIONS | {"effort"}

    def launch(self, ctx: SeatContext) -> Launch:
        spec = ctx.spec
        server = {"type": "local", "command": ctx.mcp_command, "environment": ctx.mcp_env}
        config = {
            "$schema": "https://opencode.ai/config.json",
            "mcp": {"table": {**server, "timeout": tool_timeout_ms(ctx)}},
            "permission": {"*": "deny", "table_*": "allow"},
            # Otherwise it cuts the middle out of replies over 50 KiB. A prompt with 400 creatures had 103,000 bytes.
            "tool_output": {"max_lines": 20_000, "max_bytes": 500_000},
        }
        write_json(ctx.workdir / "opencode.json", config)
        command = [*self.executable(spec), "run", "--dir", str(ctx.workdir), "--pure", "--auto"]
        command += ["--format", "json"]
        if spec.model:
            command += ["-m", spec.model]
        if spec.effort:
            command += ["--variant", spec.effort]
        # The prompt goes to stdin: on Windows opencode is a .cmd file, which cuts an argument at its first line break.
        env = {"OPENCODE_DISABLE_CLAUDE_CODE": "1"}  # the user's CLAUDE.md is not for pilots
        return Launch(command + spec.extra_args, env, ctx.combined_prompt)

    def parse(self, stdout: str) -> Reply:
        texts, last, error, usage = [], None, None, UsageStats()
        for event in json_lines(stdout):
            kind, part = event.get("type"), event.get("part") or {}
            if kind == "text":
                if part.get("messageID") != last:  # keep only the last message
                    texts, last = [], part.get("messageID")
                texts.append(part.get("text") or "")
            elif kind == "tool_use":
                usage.tool_calls += 1
            elif kind == "step_finish":
                tokens = part.get("tokens") or {}
                cache = tokens.get("cache") or {}
                cached = cache.get("read") or 0
                error = None  # an error before this was one that OpenCode got over
                usage.api_calls += 1
                usage.cached_tokens += cached
                usage.input_tokens += (
                    (tokens.get("input") or 0) + cached + (cache.get("write") or 0)
                )
                usage.output_tokens += (tokens.get("output") or 0) + (tokens.get("reasoning") or 0)
                if part.get("cost") is not None:
                    usage.cost_usd = (usage.cost_usd or 0) + part["cost"]
            elif kind == "error":
                why = event.get("error") or {}
                data = why.get("data") or {} if isinstance(why, dict) else {}
                error = str(data.get("message") or why or "unknown error")
        text = "".join(texts).strip()
        return Reply(text or ("" if error or usage.api_calls else stdout.strip()), usage, error)
