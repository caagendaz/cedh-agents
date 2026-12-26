"""One adapter for each kind of pilot. This registry is the one list of the kinds."""

from ..types import PilotAdapter
from .agy import AgyAdapter
from .api.loop import ApiAdapter
from .api.providers import PROVIDERS
from .claude import ClaudeAdapter
from .cmd import CmdAdapter
from .codex import CodexAdapter
from .gemini import GeminiAdapter
from .opencode import OpenCodeAdapter

CLI_ADAPTERS = (
    ClaudeAdapter,
    CodexAdapter,
    GeminiAdapter,
    AgyAdapter,
    OpenCodeAdapter,
    CmdAdapter,
)
ADAPTERS: dict[str, PilotAdapter] = {x.kind: x() for x in CLI_ADAPTERS}
ADAPTERS |= {kind: ApiAdapter(kind) for kind in PROVIDERS}


def get_adapter(kind: str) -> PilotAdapter:
    if kind not in ADAPTERS:
        raise ValueError(f"There is no pilot kind {kind!r}. Kinds: {', '.join(ADAPTERS)}.")
    return ADAPTERS[kind]
