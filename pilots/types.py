"""What the parts of the runner hand to each other."""

import re
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Protocol

from table.pilot_tools import MAX_WAIT_MS

DEFAULT_CONTEXT_TOKENS = 128_000
# Claude forgets a cached prompt after 5 minutes without a request, and then the whole game is paid for again. So these
# kinds ask the table again before that, with a minute to spare for the model's own reply.
CACHE_WAIT_MS = 240_000
CACHED_KINDS = ("claude", "anthropic")
# Programs that cut a tool's reply, with the longest that gets through whole. agy cuts over 10,240 bytes and has no
# setting for that. Gemini CLI cuts over 40,000 characters, and always over 64 KiB. What the program of a cmd pilot does
# is unknown. The adapters of codex, opencode and claude raise the limit instead.
MAX_REPLY_BYTES = {"agy": 10_000, "cmd": 10_000, "gemini": 38_000}
MCP_MODES = ("docker", "local")
NOTEBOOK_MODES = ("shared", "by-pilot", "ephemeral")


@dataclass
class PilotSpec:
    """Who plays a seat: a coding agent's CLI, or a model behind an API.

    The annotations are what a roster file is checked against. pilots/adapters says which options each kind honors."""

    kind: str
    model: str | None = None
    name: str | None = None  # in the logs and in league/pilot_results.csv
    effort: str | None = None
    wait_ms: int | None = None  # how long one table call may block
    timeout_s: int = 7200  # 80 minutes, 20 more after time is called, and the notebook
    command: list[str] | None = None  # another executable, or the template of a cmd pilot
    base_url: str | None = None
    api_key_env: str | None = None  # the name of the variable, never the key
    max_context_tokens: int | None = None
    compact_threshold: float = 0.72
    compactor_model: str | None = None
    max_output_tokens: int | None = None
    max_replies: int = 800
    max_budget_usd: float | None = None
    temperature: float | None = None
    extra_args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    notebook_profile: str | None = None  # which notebooks this pilot shares with others
    # The options set for this pilot itself, not by [defaults] of a roster. None for a pilot made in code.
    stated: frozenset[str] | None = field(default=None, repr=False, compare=False)

    def own_options(self) -> set[str]:
        """What was asked of this pilot in particular. Its kind must support all of it."""
        if self.stated is not None:
            return set(self.stated)
        usual = PilotSpec(self.kind)
        return {x for x in OPTIONS if getattr(self, x) != getattr(usual, x)}

    @property
    def label(self) -> str:
        """A name that finish.sh --pilots takes: no commas, quotes or control characters."""
        text = self.name or (f"{self.kind}:{self.model}" if self.model else self.kind)
        text = re.sub(r"[\x00-\x1f\x7f-\x9f]+", " ", text).replace('"', "").replace(",", ";")
        return text.strip() or self.kind

    @property
    def notebook_slug(self) -> str:
        """The folder of this pilot's own notebooks, safe on every file system."""
        text = (self.notebook_profile or self.label).lower()
        return re.sub(r"[^a-z0-9._-]+", "-", text).strip("._-") or self.kind

    @property
    def table_wait_ms(self) -> int:
        return self.wait_ms or (CACHE_WAIT_MS if self.kind in CACHED_KINDS else MAX_WAIT_MS)

    @property
    def max_reply_bytes(self) -> int | None:
        """Longer replies of the tools come in parts. None is no limit."""
        return MAX_REPLY_BYTES.get(self.kind)


OPTIONS = tuple(x.name for x in fields(PilotSpec) if x.name not in ("kind", "stated"))


@dataclass
class SeatAssignment:
    """One seat of a game, as start.sh --json prints it."""

    seat: str  # P0 to P3
    index: int
    pilot: str  # who sits there all league, such as pilot-05/kinnan, whatever model plays for it
    deck: str
    deck_name: str
    token: str = field(repr=False)  # empty while the table is not open, as in a dry run
    primers: list[str]
    seats_summary: str
    game: str
    table: int
    port: int
    host: str = "127.0.0.1"


@dataclass
class SeatContext:
    """Everything an adapter needs to play one seat."""

    assignment: SeatAssignment
    spec: PilotSpec
    repo_root: Path
    league_dir: Path
    workdir: Path
    log_dir: Path
    mcp_mode: str  # docker or local
    notebook_mode: str  # shared, by-pilot or ephemeral
    notebook_rel_path: str | None  # under league/. None is the pilot's lasting notebook
    system_prompt: str
    user_prompt: str
    mcp_command: list[str]  # without the token, because every program on the machine may read it
    mcp_env: dict[str, str] = field(repr=False)  # the token, for the server's environment

    @property
    def combined_prompt(self) -> str:
        return f"{self.system_prompt}\n\n{self.user_prompt}"

    @property
    def log_name(self) -> str:
        return f"{self.assignment.seat}-{self.assignment.deck}"


@dataclass
class UsageStats:
    input_tokens: int = 0  # with those read from a cache
    output_tokens: int = 0
    cached_tokens: int = 0
    api_calls: int = 0
    tool_calls: int = 0
    compactions: int = 0
    cost_usd: float | None = None  # None if nobody said


@dataclass
class Outcome:
    """How one pilot's run ended, as its adapter saw it. The runner adds who it was and how long it took."""

    status: str  # ok, error, timeout or cancelled
    reply: str = ""
    error: str | None = None
    usage: UsageStats = field(default_factory=UsageStats)
    exit_code: int | None = None
    log_file: str | None = None


@dataclass
class PilotResult:
    seat: str
    deck: str
    pilot_label: str
    kind: str
    model: str | None
    status: str
    exit_code: int | None = None
    duration_s: float = 0.0
    final_reply: str = ""
    error: str | None = None
    usage: UsageStats = field(default_factory=UsageStats)
    log_file: str | None = None


class PilotAdapter(Protocol):
    """Plays a seat with one kind of pilot."""

    kind: str
    supported_options: frozenset[str]  # names of PilotSpec fields

    def problems(self, spec: PilotSpec) -> list[str]:
        """Why this pilot cannot start on this machine, found out before a table opens."""

    def describe(self, ctx: SeatContext) -> dict:
        """What a dry run shows of how this seat would be played, without any secret."""

    async def run(self, ctx: SeatContext) -> Outcome: ...
