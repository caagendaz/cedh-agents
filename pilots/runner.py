"""Runs one game in four stages: plan who plays, open the table, play all seats at once, and save the result."""

import asyncio
import contextlib
import json
import re
import sys
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

from table.pilot_tools import READS, notebook_of, primer_files

from .adapters import get_adapter
from .common import FROM_ROSTER, in_thread, redact, say
from .config import (
    RUN_DEFAULTS,
    PilotChoice,
    RosterConfig,
    check_values,
    possible_specs,
    resolve_seat_specs,
)
from .sandbox import cleanup, create_seat_context, start_notebook
from .table import (
    RESTART,
    GameError,
    check_table_ready,
    draw_game,
    finish_game,
    keep_manifest,
    open_table,
    read_manifest,
    seat_assignments,
    to_the_end,
    unopened_seats,
)
from .types import (
    MCP_MODES,
    NOTEBOOK_MODES,
    Outcome,
    PilotAdapter,
    PilotResult,
    PilotSpec,
    SeatAssignment,
    SeatContext,
)

ROOT = Path(__file__).resolve().parent.parent
# What pilots.json says about a pilot, if its kind honors it. Not env, extra_args, command or base_url: they can
# hold keys.
PUBLIC = ("effort", "wait_ms", "timeout_s", "max_context_tokens", "compact_threshold")
PUBLIC += ("compactor_model", "max_output_tokens", "max_replies", "max_budget_usd", "temperature")

SEATS_READ = ("p0", "p1", "p2", "p3")

Adapters = Callable[[str], PilotAdapter]


@dataclass
class RunSettings:
    """How a game is run. What the caller leaves out comes from [defaults] of the roster."""

    notebooks: str = "shared"
    mcp_mode: str = "docker"
    host: str = "127.0.0.1"
    wait_ms: int | None = None  # for every seat, before what the roster says
    log_dir: Path | None = None
    finish: bool = True
    dry_run: bool = False
    keep_workdirs: bool = False
    repo_root: Path = ROOT
    league_dir: Path | None = None  # league/ under repo_root. rules/ and decks/ are next to it

    def __post_init__(self):
        if self.notebooks not in NOTEBOOK_MODES or self.mcp_mode not in MCP_MODES:
            raise ValueError(f"Unknown notebooks or mcp_mode: {self.notebooks}, {self.mcp_mode}.")
        if self.wait_ms is not None:
            check_values("The run", {"wait_ms": self.wait_ms})
        self.repo_root = Path(self.repo_root).resolve()
        self.league_dir = Path(self.league_dir or self.repo_root / "league").resolve()

    @classmethod
    def of(cls, roster: RosterConfig, **asked: object) -> "RunSettings":
        """asked holds fields of this class. None means that the caller did not say."""
        usual = {k: v for k, v in roster.defaults.items() if k in RUN_DEFAULTS}
        return cls(**usual | {k: v for k, v in asked.items() if v is not None})


@dataclass
class GameRequest:
    """Which game run_game was asked to play."""

    game: str | None  # None with draw is the next one
    table: int
    seed: int | None
    draw: bool
    manifest: Path | Mapping | None  # join this open table
    about: Sequence[str] = ("", "", "", "")  # for each seat's first prompt
    reads: Mapping[str, str] = field(default_factory=dict)  # by seat, p0 to p3


@dataclass
class Plan:
    """Who plays which seat of which game, settled before a table is opened."""

    game: str
    table: int
    seed: int | None
    seats: list[SeatAssignment]  # without tokens while the table is not open
    specs: list[PilotSpec]
    players: list[PilotAdapter]
    manifest: dict | None  # what start.sh --json printed. None: this run opens the table
    about: Sequence[str] = ("", "", "", "")  # what each seat is told about this game
    reads: Sequence[str] = ("guides",) * 4  # what each seat reads about its deck


@dataclass
class GameResult:
    game: str
    table: int
    results: list[PilotResult] = field(default_factory=list)
    plans: list[dict] = field(default_factory=list)  # of a dry run
    log_dir: Path | None = None
    pilots_file: Path | None = None
    saved: bool = False  # finish.sh ran: the result is in league/ and the table is closed
    finish_error: str | None = None
    left_finishing: bool = False  # a second stop did not wait for finish.sh, which may still end

    @property
    def table_state(self) -> str:
        """What to say of a table that this run did not see closed."""
        return "may still be open" if self.left_finishing else "is still open"

    @property
    def ok(self) -> bool:
        return not self.finish_error and all(x.status == "ok" for x in self.results)


def check_pilots(pilots: Iterable[tuple[str, PilotSpec]], adapters: Adapters) -> None:
    """Raises GameError that says why, if any of these cannot start. Each comes with where it was asked for."""
    problems = [
        f"{where} ({spec.label}): {why}"
        for where, spec in pilots
        for why in adapters(spec.kind).problems(spec)
    ]
    if problems:
        raise GameError("These pilots cannot start:\n" + "\n".join(problems))


def _reads(asked: Mapping[str, str], seats: list[SeatAssignment], league_dir: Path) -> list[str]:
    """What each seat reads about its deck. Refuses a primer that is not there, before a table is opened."""
    wrong = [f"{k}={v}" for k, v in asked.items() if k not in SEATS_READ or v not in READS]
    if wrong:
        raise GameError(f"Not a seat, p0 to p3, with {', '.join(READS)}: {', '.join(wrong)}.")
    reads = [asked.get(x, "guides") for x in SEATS_READ]
    for seat, what in zip(seats, reads, strict=True):
        if what != "guides" and not primer_files(league_dir.parent, seat.deck):
            raise GameError(
                f"{seat.seat} is to read a primer, but there is no league/primers/{seat.deck}/1.txt."
            )
    return reads


async def _plan(
    asked: GameRequest, choice: PilotChoice, settings: RunSettings, adapters: Adapters
) -> Plan:
    """Settles who plays, and draws the game if asked to. Checks every pilot before anything is changed."""
    game, manifest = asked.game, asked.manifest
    if manifest is not None:
        manifest = read_manifest(manifest)
        game = str(manifest.get("game"))
    elif game is None and not asked.draw:
        raise GameError(
            "Name a game, draw the next one, or give the manifest of one that start.sh opened."
        )
    if game is not None and not re.fullmatch(r"0|[1-9][0-9]*", game):
        raise GameError(f"{game!r} is not the number of a game, such as 0 or 12.")
    if asked.draw and manifest is None:
        if settings.dry_run:
            raise GameError("--draw changes league/seating.csv, so a dry run cannot do it.")
        # Before the draw, which stays in league/seating.csv
        check_pilots(possible_specs(choice), adapters)
        drawn = await draw_game(settings.repo_root, game, asked.seed)
        say(f"Drawn: {drawn.strip()}")
        game = drawn.split()[0]
    if manifest is None:
        seats = unopened_seats(settings.league_dir, game, asked.table, settings.host)
    else:
        seats = seat_assignments(manifest, settings.host)
    specs = resolve_seat_specs([x.deck for x in seats], choice)
    for spec in specs:
        spec.wait_ms = settings.wait_ms or spec.wait_ms
    players = [adapters(x.kind) for x in specs]
    if not settings.dry_run:
        # Now, because a table that is open cannot be used for another try.
        check_pilots(((x.seat, spec) for x, spec in zip(seats, specs, strict=True)), adapters)
    if len(asked.about) != 4:
        raise GameError(
            "What the pilots are told about the game is one text for each of the four seats."
        )
    reads = _reads(asked.reads, seats, settings.league_dir)
    return Plan(
        game, seats[0].table, asked.seed, seats, specs, players, manifest, asked.about, reads
    )


def _join(plan: Plan, printed: str, settings: RunSettings) -> None:
    """Takes the seats and their tokens from what start.sh --json printed."""
    try:
        plan.manifest = json.loads(printed)
    except ValueError as e:
        raise GameError(f"start.sh --json did not print JSON: {e}") from e
    plan.seats = seat_assignments(plan.manifest, settings.host)


@contextlib.contextmanager
def _seat_folders(
    plan: Plan, settings: RunSettings, run_id: str, log_dir: Path
) -> Iterator[list[SeatContext]]:
    """Each pilot's own folder, removed afterwards."""
    contexts: list[SeatContext] = []
    try:
        for seat, spec, about, reads in zip(
            plan.seats, plan.specs, plan.about, plan.reads, strict=True
        ):
            contexts.append(
                create_seat_context(
                    seat,
                    spec,
                    repo_root=settings.repo_root,
                    league_dir=settings.league_dir,
                    log_dir=log_dir,
                    mcp_mode=settings.mcp_mode,
                    notebook_mode=settings.notebooks,
                    run_id=run_id,
                    about=about,
                    reads=reads,
                )
            )
        yield contexts
    finally:
        if not settings.keep_workdirs:
            for ctx in contexts:
                cleanup(ctx)
        elif contexts:
            say("Kept: " + ", ".join(str(x.workdir) for x in contexts))


def _hidden(value: object, seats: list[SeatAssignment]) -> object:
    """The same JSON without any seat's token."""
    text = json.dumps(value, ensure_ascii=False)
    return json.loads(redact(text, *(x.token for x in seats)))


def _describe(ctx: SeatContext, adapter: PilotAdapter) -> dict:
    """What a dry run shows of one seat."""
    spec = ctx.spec
    about = {"seat": ctx.assignment.seat, "id": ctx.assignment.pilot.split("/")[0]}
    about |= {"deck": ctx.assignment.deck, "pilot": spec.label}
    about |= {
        "kind": spec.kind,
        "notebook": ctx.notebook_rel_path or notebook_of(ctx.assignment.pilot),
        "reads": ctx.reads,
    }
    program = (spec.command or [""])[0]  # a problem may name it
    problems = [redact(x, program, mark=FROM_ROSTER) for x in adapter.problems(spec)]
    about |= {"wait_ms": spec.table_wait_ms, "problems": problems}
    return {**about, **adapter.describe(ctx)}


async def _run_seat(ctx: SeatContext, adapter: PilotAdapter, results: dict) -> None:
    """Plays one seat and always leaves a result, because the other three play on."""
    seat, spec, started = ctx.assignment, ctx.spec, time.monotonic()
    who = f"{seat.seat} {seat.deck} ({spec.label})"

    def ended(outcome: Outcome) -> PilotResult:
        return PilotResult(
            seat=seat.seat,
            deck=seat.deck,
            pilot_label=spec.label,
            kind=spec.kind,
            model=spec.model,
            status=outcome.status,
            exit_code=outcome.exit_code,
            duration_s=round(time.monotonic() - started, 1),
            final_reply=outcome.reply,
            error=outcome.error and redact(outcome.error, seat.token),
            usage=outcome.usage,
            log_file=outcome.log_file,
        )

    say(f"{who} starts")
    try:
        start_notebook(ctx)
        outcome = await adapter.run(ctx)
    except asyncio.CancelledError:
        results[seat.seat] = ended(Outcome("cancelled", error="The run was stopped."))
        raise
    except Exception as e:  # noqa: BLE001 one broken pilot must not stop the others
        outcome = Outcome("error", error=f"{type(e).__name__}: {e}")
    result = results[seat.seat] = ended(outcome)
    why = f": {result.error}" if result.error else ""
    say(f"{who} ends after {result.duration_s:.0f} s, {result.status}{why}")


def _save_pilots(
    file: Path,
    contexts: list[SeatContext],
    players: list[PilotAdapter],
    results: Mapping[str, PilotResult],
    started: str,
) -> None:
    """pilots.json: who played, how it went and what it cost. Never a token."""
    seats = []
    for ctx, player in zip(contexts, players, strict=True):
        spec = {k: getattr(ctx.spec, k) for k in PUBLIC if k in player.supported_options}
        spec = {k: v for k, v in spec.items() if v is not None}
        result = asdict(results[ctx.assignment.seat])
        log = result.pop("log_file")
        result["log"] = Path(log).name if log else None
        seat, notebook = ctx.assignment, ctx.notebook_rel_path or notebook_of(ctx.assignment.pilot)
        about = {"id": seat.pilot.split("/")[0], "settings": spec, "notebook": notebook}
        about["reads"] = ctx.reads
        seats.append({**result, **about})
    first = contexts[0]
    about = {"game": first.assignment.game, "table": first.assignment.table, "started": started}
    about |= {"mcp_mode": first.mcp_mode, "notebooks": first.notebook_mode, "seats": seats}
    about = _hidden(about, [x.assignment for x in contexts])
    text = json.dumps(about, indent=2, ensure_ascii=False)
    file.write_text(text + "\n", encoding="utf-8", newline="\n")


async def _play(
    outcome: GameResult, contexts: list[SeatContext], players: list[PilotAdapter], log_dir: Path
) -> None:
    """All four seats at once. Leaves pilots.json even if the run is stopped halfway."""
    started = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    results: dict[str, PilotResult] = {}
    log_dir.mkdir(parents=True, exist_ok=True)
    outcome.log_dir, outcome.pilots_file = log_dir, log_dir / "pilots.json"
    say(f"Logs: {log_dir}")
    try:
        seats = [_run_seat(x, player, results) for x, player in zip(contexts, players, strict=True)]
        await asyncio.gather(*seats, return_exceptions=True)
    finally:
        for ctx in contexts:  # a seat that was cancelled before its first step
            seat, spec = ctx.assignment, ctx.spec
            missing = (seat.seat, seat.deck, spec.label, spec.kind, spec.model, "cancelled")
            results.setdefault(seat.seat, PilotResult(*missing))
        outcome.results = [results[x.assignment.seat] for x in contexts]
        _save_pilots(outcome.pilots_file, contexts, players, results, started)


async def _save(outcome: GameResult, plan: Plan, settings: RunSettings) -> None:
    """Runs finish.sh. A stop waits for it, and outcome says whether the game is saved and its table closed."""
    say("Saving the game")
    labels = [x.label for x in plan.specs]
    args = (settings.repo_root, settings.league_dir, plan.manifest, labels, outcome.pilots_file)
    waiting = "Waiting for finish.sh, so that the game is saved"
    job, stopped = await to_the_end(waiting, finish_game, *args)
    outcome.left_finishing = job.cancelled()  # finish.sh runs on, in a group of its own
    try:
        print(job.result().strip(), file=sys.stderr, flush=True)
        outcome.saved = True
    except GameError as e:
        outcome.finish_error = f"{e}\n{RESTART}"
        if stopped:  # nobody gets to see the result
            print(outcome.finish_error, file=sys.stderr, flush=True)
    if stopped:
        raise asyncio.CancelledError


async def run_game(
    game: str | None = None,
    *,
    table: int = 1,
    seed: int | None = None,
    draw: bool = False,
    manifest: Path | Mapping | None = None,
    about: Sequence[str] = ("", "", "", ""),
    reads: Mapping[str, str] | None = None,
    all_spec: str | PilotSpec | None = None,
    seat_overrides: Mapping[str, str | PilotSpec] | None = None,
    roster: RosterConfig | None = None,
    by_deck: bool = False,
    adapters: Adapters = get_adapter,
    **how: object,
) -> GameResult:
    """Plays one game to its end. Opens the table with start.sh, or joins the one of a manifest.

    about is what each of the four seats is told about this game, such as what it decides in a tournament. reads says
    for a seat, such as p0, whether it reads the guides, only its primer, or both. how holds fields of RunSettings. Raises GameError or ValueError if the game cannot start. Afterwards the pilots' troubles are
    in the result."""
    roster = roster or RosterConfig()
    settings = RunSettings.of(roster, **how)
    choice = PilotChoice(roster, all_spec, seat_overrides, by_deck)
    asked = GameRequest(game, table, seed, draw, manifest, about, reads or {})
    plan = await _plan(asked, choice, settings, adapters)
    outcome = GameResult(game=plan.game, table=plan.table)
    run_id = f"{plan.game}-{time.strftime('%Y%m%d-%H%M%S')}"
    log_dir = settings.log_dir or settings.league_dir / "pilot-logs" / run_id
    log_dir = Path(log_dir).resolve()
    if settings.dry_run:
        with _seat_folders(plan, settings, run_id, log_dir) as contexts:
            plans = [_describe(x, player) for x, player in zip(contexts, plan.players, strict=True)]
        outcome.plans = _hidden(plans, plan.seats)
        return outcome

    joined = plan.manifest is not None
    printed = None  # what start.sh printed, if this run opens the table
    try:
        if not joined:
            printed = await open_table(settings.repo_root, plan.table, plan.game, plan.seed)
            _join(plan, printed, settings)
        port = plan.seats[0].port
        if not await in_thread(check_table_ready, settings.host, port):
            raise GameError(f"No table answers at {settings.host}:{port}. {RESTART}")
        with _seat_folders(plan, settings, run_id, log_dir) as contexts:
            await _play(outcome, contexts, plan.players, log_dir)
        if settings.finish:
            await _save(outcome, plan, settings)
    except (asyncio.CancelledError, KeyboardInterrupt):
        if joined and not outcome.saved:
            left = f"The table of game {plan.game}, which you joined, {outcome.table_state}."
            print(f"{left} {RESTART}", file=sys.stderr, flush=True)
        raise
    finally:
        if printed is not None and not outcome.saved:
            state = outcome.table_state
            keep_manifest(printed, settings.repo_root, plan.table, plan.game, state)
    return outcome
