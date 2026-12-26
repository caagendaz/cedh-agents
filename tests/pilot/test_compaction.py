"""Long games: what of a conversation is summarized, and what stays."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pilot_helpers import check, finish

from pilots.adapters.api import compaction, providers
from pilots.adapters.api.messages import (
    AssistantMessage,
    ModelReply,
    ToolCall,
    ToolResult,
    UserMessage,
)


def exchange(i, calls=2):
    """One reply of the model with its calls, and their results."""
    made = [ToolCall(f"{i}-{j}", "wait", {}) for j in range(calls)]
    raw = [{"type": "thinking", "signature": "abc"}, {"type": "text", "text": f"reply {i}"}]
    results = [ToolResult(x.id, "wait", f"prompt {i} " * 50) for x in made]
    return [AssistantMessage(f"reply {i}", made, raw), *results]


game = [UserMessage("Go.")]
for i in range(20):
    game += exchange(i, calls=1 + i % 3)


def unpaired(messages):
    """Calls without results and results without calls."""
    asked, answered = set(), set()
    for x in messages:
        if isinstance(x, AssistantMessage):
            asked |= {c.id for c in x.tool_calls}
        elif isinstance(x, ToolResult):
            answered.add(x.tool_call_id)
    return asked ^ answered


for keep in range(1, len(game) + 5):
    place = compaction.find_compact_slice(game, keep)
    if place is None:
        continue
    start, end = place
    rest = game[:start] + game[end:]
    good = start == 1 and isinstance(game[end], AssistantMessage) and len(game) - end >= keep
    if not good or unpaired(rest):
        check(f"cuts between replies, keeping {keep}", False, place)
        break
else:
    check("cuts only between replies", True)
check("a short game stays whole", compaction.find_compact_slice(game[:6]) is None)
check(
    "so does one long reply", compaction.find_compact_slice([game[0], *exchange(0, 30)], 5) is None
)


class Writer(providers.AnthropicProvider):
    """Writes summaries, or fails."""

    def __init__(self, text):
        self.text, self.asked = text, []

    def complete(self, system_prompt, messages, tools):
        self.asked.append((messages, tools))
        if self.text is None:
            raise providers.ApiError("no quota")
        return ModelReply(self.text, [], 1000, 10, 0, "end_turn")


writer, counted = Writer("I hold Force of Will."), []
short = compaction.compact_messages(writer, "Play.", game, on_response=counted.append)
check("the start stays", short[0] == game[0])
check("the summary takes the place", "I hold Force of Will." in short[1].content, short[1])
check("the end stays", [x.content for x in short[2:]] == [x.content for x in game[-12:]])
check(
    "and is still in pairs", not unpaired(short) and isinstance(short[2], AssistantMessage), short
)
kinds = {x["type"] for m in short[2:] if isinstance(m, AssistantMessage) for x in m.raw}
check("old thinking is left out, since its signature no longer fits", kinds == {"text"}, kinds)
check("the conversation before stays as it was", len(game[1].raw) == 2, game[1])
check("the summary is counted", len(counted) == 1)
request, tools = writer.asked[0]
good = "prompt 3" in request[0].content and "prompt 19" not in request[0].content
check("only the middle is summarized", good and len(request) == 1 and tools == [])
for bad in (Writer(None), Writer(" ")):
    short = compaction.compact_messages(writer, "Play.", game, compactor_provider=bad)
    good = "no summary could be made" in short[1].content and len(short) == 14
    check("without a summary the game goes on", good and not unpaired(short), short[1])
meter = compaction.TokenMeter()
guess = meter.estimate(game, "Play.")
meter.observe(guess * 2, game, "Play.")
check("the guess learns from the API", abs(meter.estimate(game, "Play.") - guess * 2) < 3)

finish()
