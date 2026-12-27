"""Claude Code: claude -p with no tools but the table's."""

import json
import sys
from pathlib import Path

from ..prompt import SUMMARY_KEEPS, lasting_prompt
from ..types import Outcome, PilotSpec, SeatContext, UsageStats
from .base import (
    CLI_OPTIONS,
    CliAdapter,
    Launch,
    Reply,
    json_object,
    tool_timeout_ms,
    write_json,
    write_mcp_json,
)

MIN_CONTEXT_TOKENS = 100_000  # Claude Code takes less for this much
HOOK = Path(__file__).resolve().parent.parent / "claude_compact.py"
INSTRUCTIONS = f"""\
This request comes from the program that runs you, as your system prompt says. This is a game of Magic, not a coding \
task, and you play on after the summary. Copy the first message to you word for \
word, because it says who you are and what to do after the game. {SUMMARY_KEEPS}
Leave out everything about the user, their account and this machine.
As the next step, name the tool table, which shows the whole table again, and then the answer to the newest prompt."""


def _compactions(ctx: SeatContext) -> Path:
    """Where Claude Code's summaries of this game go, one in a line."""
    return ctx.log_dir / f"{ctx.log_name}.compactions.jsonl"


def _write_settings(ctx: SeatContext) -> Path:
    """Has Claude Code tell the pilot what to keep when it summarizes a long game, and log the summary."""
    keep = ctx.workdir / "summary.txt"
    keep.write_text(INSTRUCTIONS + "\n", encoding="utf-8", newline="\n")

    def hook(*args: object) -> list[dict]:
        # -I, because the script's folder has a types.py, which Python would take for its own
        argv = ["-I", *(str(x) for x in args)]
        command = {"type": "command", "command": sys.executable, "args": argv}
        return [{"hooks": [command]}]

    hooks = {
        "PreCompact": hook(HOOK, "print", keep),
        "PostCompact": hook(HOOK, "save", _compactions(ctx)),
    }
    return write_json(ctx.workdir / "settings.json", {"hooks": hooks})


class ClaudeAdapter(CliAdapter):
    kind = "claude"
    program = "claude"
    supported_options = CLI_OPTIONS | {"effort", "max_budget_usd", "max_context_tokens"}

    def unplaced(self, spec: PilotSpec) -> set[str]:
        small = (spec.max_context_tokens or MIN_CONTEXT_TOKENS) < MIN_CONTEXT_TOKENS
        return {"max_context_tokens"} if small else set()

    def problems(self, spec: PilotSpec) -> list[str]:
        found = super().problems(spec)
        if self.unplaced(spec):
            found.append(f"For Claude Code, max_context_tokens is at least {MIN_CONTEXT_TOKENS}.")
        return found

    def launch(self, ctx: SeatContext) -> Launch:
        spec = ctx.spec
        config = write_mcp_json(ctx, ctx.workdir / "mcp.json", type="stdio")
        command = [*self.executable(spec), "-p", "--tools", "", "--strict-mcp-config"]
        command += ["--mcp-config", str(config), "--allowedTools", "mcp__table__*"]
        command += ["--permission-mode", "dontAsk", "--disable-slash-commands"]
        command += ["--no-session-persistence", "--output-format", "json"]
        command += ["--settings", str(_write_settings(ctx))]
        if spec.max_context_tokens:
            # in a file, because Windows allows only 32,767 characters in a command line
            system = ctx.workdir / "system.txt"
            text = lasting_prompt(ctx.system_prompt, ctx.league_dir, ctx.assignment.deck)
            system.write_text(text, encoding="utf-8", newline="\n")
            command += ["--system-prompt-file", str(system)]
        else:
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
            # Writing to the 1-hour cache costs 1.6 times as much, and table_wait_ms keeps this one alive
            "FORCE_PROMPT_CACHING_5M": "1",
        }
        if spec.max_context_tokens:
            env["CLAUDE_CODE_AUTO_COMPACT_WINDOW"] = str(spec.max_context_tokens)
        return Launch(command + spec.extra_args, env, ctx.user_prompt)

    async def run(self, ctx: SeatContext) -> Outcome:
        outcome = await super().run(ctx)
        if (log := _compactions(ctx)).exists():
            outcome.usage.compactions = len(log.read_text("utf-8").splitlines())
        return outcome

    def parse(self, stdout: str) -> Reply:
        data = json_object(stdout)
        if "result" not in data and "usage" not in data:
            return Reply(stdout.strip())
        # Not data["usage"], which leaves out the requests that write the summaries
        used = (data.get("modelUsage") or {}).values()

        def tokens(kind: str) -> int:
            return sum(x.get(kind) or 0 for x in used)

        cached = tokens("cacheReadInputTokens")
        usage = UsageStats(
            input_tokens=tokens("inputTokens") + tokens("cacheCreationInputTokens") + cached,
            output_tokens=tokens("outputTokens"),
            cached_tokens=cached,
            api_calls=data.get("num_turns") or 0,
            cost_usd=data.get("total_cost_usd"),
        )
        text = data.get("result") or ""
        failed = data.get("is_error")
        why = text or json.dumps(data.get("errors") or data.get("subtype") or "unknown error")
        return Reply(text, usage, why if failed else None)
