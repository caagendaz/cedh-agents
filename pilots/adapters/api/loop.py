"""Plays one seat with a model's API: the model calls the seat's nine tools until the game is over."""

import asyncio
import json
import re
import time
from collections.abc import Callable
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from table.pilot_tools import TOOL_SPECS, SeatToolError, SeatTools

from ...common import in_thread, redact
from ...sandbox import seat_tools
from ...types import DEFAULT_CONTEXT_TOKENS, Outcome, PilotSpec, SeatContext, UsageStats
from ..base import COMMON_OPTIONS, Adapter
from .compaction import KEEP_RECENT, TokenMeter, compact_messages
from .messages import Message, ModelReply, ToolCall, ToolResult, UserMessage
from .providers import PROVIDERS, ApiError, ApiProvider, make_provider

GAME_OVER = re.compile(r"^GAME OVER$", re.MULTILINE)
MAX_NUDGES = 5  # replies in a row without a tool call
REPLIES_AFTER_GAME = 30  # to update the notebook and say goodbye
NUDGE = "The game is not over, and your reply called no tool. Call wait to get your next decision."
CUT_OFF = "Not run: your reply hit the output limit, so this call may be incomplete. Send it again."
TOO_LONG = re.compile(
    r"context|too (long|large|many)|maximum.*token|token.*(limit|exceed)", re.IGNORECASE
)
# What every API honors. A provider that says what an answer cost also honors max_budget_usd.
API_OPTIONS = COMMON_OPTIONS | {
    "effort",
    "temperature",
    "base_url",
    "api_key_env",
    "max_output_tokens",
    "max_context_tokens",
    "compact_threshold",
    "compactor_model",
    "max_replies",
}


class PilotStopped(Exception):
    """The pilot ended before the game did."""


class Trace:
    """Everything the pilot saw and did, one JSON object a line, without the token."""

    def __init__(self, file: Path, token: str):
        file.parent.mkdir(parents=True, exist_ok=True)
        self.file = file.open("w", encoding="utf-8", newline="\n")
        self.token = token
        self.started = time.monotonic()

    def write(self, event: str, **data: Any) -> None:
        line = {"t": round(time.monotonic() - self.started, 1), "event": event, **data}
        self.file.write(redact(json.dumps(line, ensure_ascii=False), self.token) + "\n")
        self.file.flush()


class Player:
    """One conversation with a model, from the first message to the final reply."""

    def __init__(
        self,
        ctx: SeatContext,
        provider: ApiProvider,
        compactor: ApiProvider | None,
        tools: SeatTools,
        trace: Trace,
    ):
        self.ctx, self.provider, self.compactor = ctx, provider, compactor
        self.tools, self.trace = tools, trace
        self.usage = UsageStats()
        self.meter = TokenMeter()
        self.messages: list[Message] = [UserMessage(ctx.user_prompt)]
        self.over = False
        self.last_text = ""

    def count(self, response: ModelReply) -> None:
        usage = self.usage
        usage.api_calls += 1
        usage.input_tokens += response.input_tokens
        usage.output_tokens += response.output_tokens
        usage.cached_tokens += response.cached_tokens
        if response.cost_usd is not None:
            usage.cost_usd = (usage.cost_usd or 0) + response.cost_usd

    async def compact(self, keep_recent: int) -> bool:
        """Whether the conversation got shorter."""
        before = self.messages
        self.messages = await in_thread(
            lambda: compact_messages(
                self.provider,
                self.ctx.system_prompt,
                before,
                keep_recent=keep_recent,
                compactor_provider=self.compactor,
                on_response=self.count,
            )
        )
        if self.messages is before:
            return False
        self.usage.compactions += 1
        summary = self.messages[1].content
        self.trace.write("compaction", was=len(before), now=len(self.messages), summary=summary)
        return True

    async def make_room(self) -> None:
        spec = self.ctx.spec
        limit = (spec.max_context_tokens or DEFAULT_CONTEXT_TOKENS) * spec.compact_threshold
        keep = KEEP_RECENT
        while self.meter.estimate(self.messages, self.ctx.system_prompt) > limit and keep:
            await self.compact(keep)
            keep //= 2  # the newest messages alone may be too long

    async def ask(self) -> ModelReply:
        await self.make_room()
        for last_try in (False, True):
            request = list(self.messages)
            try:
                response = await in_thread(
                    self.provider.complete, self.ctx.system_prompt, request, TOOL_SPECS
                )
            except ApiError as e:
                too_long = e.status in (400, 413, 422) and TOO_LONG.search(str(e))
                if last_try or not too_long or not await self.compact(KEEP_RECENT // 2):
                    raise
            else:
                self.meter.observe(response.input_tokens, request, self.ctx.system_prompt)
                self.count(response)
                return response
        raise AssertionError  # the second try returns or raises

    async def run_tool(self, call: ToolCall, cut_off: bool) -> ToolResult:
        failed = True
        if cut_off:
            text = CUT_OFF
        else:
            self.usage.tool_calls += 1
            try:
                text = await in_thread(self.tools.dispatch_tool, call.name, call.arguments)
                failed = False
            except SeatToolError as e:
                text = str(e)
        if not failed and call.name in ("wait", "act", "say", "table") and GAME_OVER.search(text):
            self.over = True
        self.trace.write("tool", name=call.name, is_error=failed, result=text)
        return ToolResult(call.id, call.name, text, failed)

    async def play(self) -> str:
        """The pilot's final reply. Raises PilotStopped if the game was not over."""
        spec, nudges, after = self.ctx.spec, 0, 0
        for number in range(1, spec.max_replies + 1):
            response = await self.ask()
            self.last_text = response.text.strip() or self.last_text
            self.trace.write(
                "model",
                reply=number,
                text=response.text,
                tool_calls=[asdict(x) for x in response.tool_calls],
                stop_reason=response.stop_reason,
                input_tokens=response.input_tokens,
                output_tokens=response.output_tokens,
                cached_tokens=response.cached_tokens,
            )
            self.messages.append(response.message())
            for call in response.tool_calls:  # in order, because each answer changes the table
                self.messages.append(await self.run_tool(call, response.cut_off))
            after += self.over
            if self.over and (not response.tool_calls or after > REPLIES_AFTER_GAME):
                return self.last_text
            nudges = 0 if response.tool_calls else nudges + 1
            if nudges > MAX_NUDGES:
                raise PilotStopped(
                    f"The model stopped calling tools before GAME OVER ({response.stop_reason})."
                )
            if nudges:
                self.messages.append(UserMessage(NUDGE))
            if spec.max_budget_usd is not None and (self.usage.cost_usd or 0) > spec.max_budget_usd:
                raise PilotStopped(f"The budget of {spec.max_budget_usd} USD is spent.")
        if self.over:
            return self.last_text
        raise PilotStopped(f"No GAME OVER after {spec.max_replies} replies of the model.")


class ApiAdapter(Adapter):
    """Plays a seat with a model's API, in this process and without an MCP server."""

    def __init__(
        self, kind: str, provider_factory: Callable[[PilotSpec], ApiProvider] = make_provider
    ):
        self.kind = kind
        self.provider_factory = provider_factory
        budget = {"max_budget_usd"} if PROVIDERS[kind].reports_cost else set()
        self.supported_options = API_OPTIONS | budget

    def problems(self, spec: PilotSpec) -> list[str]:
        try:
            self.provider_factory(spec)
        except ValueError as e:
            return [*super().problems(spec), str(e)]
        return super().problems(spec)

    def describe(self, ctx: SeatContext) -> dict:
        spec = ctx.spec
        return {
            "model": spec.model,
            "tools": [x["name"] for x in TOOL_SPECS],
            "max_context_tokens": spec.max_context_tokens or DEFAULT_CONTEXT_TOKENS,
            "max_replies": spec.max_replies,
            "env": {},
        }

    async def run(self, ctx: SeatContext) -> Outcome:
        spec, seat = ctx.spec, ctx.assignment
        provider = self.provider_factory(spec)
        compactor = None
        if spec.compactor_model:
            compactor = self.provider_factory(replace(spec, model=spec.compactor_model))
        log = ctx.log_dir / f"{ctx.log_name}.jsonl"
        tools = seat_tools(ctx)
        trace = Trace(log, seat.token)
        player = Player(ctx, provider, compactor, tools, trace)
        reply, status, error = "", "cancelled", None
        try:
            prompts = {"system_prompt": ctx.system_prompt, "user_prompt": ctx.user_prompt}
            trace.write("start", seat=seat.seat, deck=seat.deck, pilot=spec.label, **prompts)
            async with asyncio.timeout(spec.timeout_s):
                reply = await player.play()
            status = "ok"
        except TimeoutError:
            status, error = "timeout", f"No end after {spec.timeout_s} seconds."
        except (ApiError, PilotStopped) as e:
            status, error = "error", str(e)
        finally:
            trace.write("end", status=status, error=error, usage=asdict(player.usage))
            trace.file.close()
        reply = reply or player.last_text
        return Outcome(status, reply, error, player.usage, log_file=str(log))
