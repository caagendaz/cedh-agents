"""Google's Gemini CLI, with none of its own tools."""

from ..types import SeatContext, UsageStats
from .base import (
    CliAdapter,
    Launch,
    Reply,
    json_object,
    tool_timeout_ms,
    write_mcp_json,
)

# An allowlist, so that a tool that a later version adds stays off. No built-in tool matches this pattern. It is not
# empty, because any list also makes Gemini CLI deny every other tool, above the permission of a trusted server.
ALLOWED_TOOLS = ["mcp_table_*"]


class GeminiAdapter(CliAdapter):
    kind = "gemini"
    program = "gemini"

    def launch(self, ctx: SeatContext) -> Launch:
        spec = ctx.spec
        settings = {
            "tools": {"core": ALLOWED_TOOLS},
            # Several calls of wait in a row are normal here, and not a loop.
            "model": {"disableLoopDetection": True},
        }
        path = ctx.workdir / ".gemini" / "settings.json"
        write_mcp_json(ctx, path, settings, timeout=tool_timeout_ms(ctx), trust=True)
        command = [*self.executable(spec), "-p", "", "--allowed-mcp-server-names", "table"]
        command += ["--output-format", "json"]
        if spec.model:
            command += ["-m", spec.model]
        # Gemini CLI ignores the settings and the MCP servers of a folder it does not trust.
        env = {"GEMINI_CLI_TRUST_WORKSPACE": "true"}
        return Launch(command + spec.extra_args, env, ctx.combined_prompt)

    def parse(self, stdout: str) -> Reply:
        data = json_object(stdout)
        if not data.keys() & {"response", "stats", "error"}:
            return Reply(stdout.strip())
        stats, usage = data.get("stats") or {}, UsageStats()
        for model in (stats.get("models") or {}).values():
            tokens = model.get("tokens") or {}
            usage.input_tokens += tokens.get("prompt") or 0
            usage.cached_tokens += tokens.get("cached") or 0
            usage.output_tokens += (tokens.get("candidates") or 0) + (tokens.get("thoughts") or 0)
            usage.api_calls += (model.get("api") or {}).get("totalRequests") or 0
        usage.tool_calls = (stats.get("tools") or {}).get("totalCalls") or 0
        error = data.get("error")
        why = error.get("message") if isinstance(error, dict) else error
        return Reply(
            data.get("response") or "", usage, str(why or "unknown error") if error else None
        )
