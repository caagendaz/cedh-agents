"""A conversation with a model, in one form for every provider."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: (
        dict | str
    )  # the text itself if it was not JSON, which SeatTools refuses with a reason


@dataclass
class UserMessage:
    content: str


@dataclass
class AssistantMessage:
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    # What the provider sent, which goes back to it as it came. It holds signatures of the model's thinking, and
    # without them some models refuse the conversation or forget why they did something.
    raw: Any = field(default=None, repr=False)


@dataclass
class ToolResult:
    tool_call_id: str
    name: str
    content: str
    is_error: bool = False


Message = UserMessage | AssistantMessage | ToolResult


@dataclass
class ModelReply:
    """What a model answered to one request."""

    text: str
    tool_calls: list[ToolCall]
    input_tokens: int  # with those read from a cache
    output_tokens: int
    cached_tokens: int
    stop_reason: str
    raw: Any = field(default=None, repr=False)
    cost_usd: float | None = None

    @property
    def cut_off(self) -> bool:
        """Whether the reply hit the output limit, so that its last tool call may be incomplete."""
        return self.stop_reason.lower() in ("max_tokens", "length")

    def message(self) -> AssistantMessage:
        return AssistantMessage(self.text, self.tool_calls, self.raw)
