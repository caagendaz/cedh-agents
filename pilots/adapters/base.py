"""What the adapters share: which options they honor, and for coding agents, running the program and reading it."""

import asyncio
import json
import math
import os
import shutil
import signal
import subprocess
from collections.abc import Iterator, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field, replace
from pathlib import Path

from ..common import FROM_ROSTER, HIDDEN
from ..types import Outcome, PilotSpec, SeatContext, UsageStats

KILL_SECONDS = 10
# The options that every kind of pilot honors, and those of every coding agent.
COMMON_OPTIONS = frozenset({"model", "name", "wait_ms", "timeout_s", "notebook_profile"})
CLI_OPTIONS = COMMON_OPTIONS | {"command", "extra_args", "env"}


class Adapter:
    """The base of every adapter."""

    kind = ""
    supported_options = COMMON_OPTIONS

    def unplaced(self, spec: PilotSpec) -> set[str]:
        """Settings of a kind that honors them, which this pilot nevertheless has no way to pass on."""
        return set()

    def problems(self, spec: PilotSpec) -> list[str]:
        """Refuses what would otherwise be dropped without a word, above all a budget that nothing would hold."""
        asked = spec.own_options()
        if spec.max_budget_usd is not None:
            asked.add("max_budget_usd")  # also from [defaults]: nobody may get a false promise
        refused = asked - self.supported_options
        why = {"max_budget_usd": ", because they cannot hold a pilot to a budget"}
        return [
            f"{self.kind} pilots do not support {x}{why.get(x, '')}. Take it out of this pilot."
            for x in sorted(refused)
        ]


def tool_timeout_ms(ctx: SeatContext) -> int:
    """How long an agent must let one call of a table tool take: well over the time that it may block."""
    return max(600_000, ctx.spec.table_wait_ms + 60_000)


def resolve_executable(name: str) -> str:
    """The full path of a program, or the name itself if it is not installed.

    npm installs opencode, opencode.cmd and opencode.ps1 side by side. Windows cannot run the first, and may forbid
    the last."""
    if os.name == "nt" and Path(name).suffix.lower() not in (".exe", ".cmd", ".bat", ".com"):
        for suffix in (".exe", ".cmd", ".bat"):
            if found := shutil.which(name.removesuffix(".ps1") + suffix):
                return found
    return shutil.which(name) or name


def check_batch_arguments(command: Sequence[str], extra_args: Sequence[str] = ()) -> None:
    """Refuses what cmd.exe would change on the way to a program that is a .cmd file.

    The error says where the argument is and never what it is, because it may hold a key."""
    if os.name != "nt" or not command[0].lower().endswith((".cmd", ".bat")):
        return
    named = [(f"argument {i}", x) for i, x in enumerate(command[1:], 1)]
    named += [(f"extra_args[{i}]", x) for i, x in enumerate(extra_args)]
    for where, argument in named:
        # cmd.exe takes a quote inside an argument for its end, so what follows & or | would be a new command.
        broken = "\r\n%" + ("&|<>^" if '"' in argument else "")
        if any(x in argument for x in broken):
            raise ValueError(
                f"{command[0]} is a batch file, and Windows cannot pass it {where} as it is: it has a line break, "
                "a %, or a quote and one of &|<>^. Install the program's .exe, or set command to it."
            )


async def _kill(process: asyncio.subprocess.Process) -> None:
    """Ends the program and everything it started, such as the MCP server or what a .cmd file runs."""
    if process.returncode is not None:
        return
    if os.name == "nt":
        kill = ["taskkill", "/F", "/T", "/PID", str(process.pid)]
        with suppress(OSError, subprocess.TimeoutExpired):
            await asyncio.to_thread(
                subprocess.run, kill, capture_output=True, timeout=KILL_SECONDS, check=False
            )
    else:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    if process.returncode is None:
        with suppress(ProcessLookupError):
            process.kill()


async def _copy(stream: asyncio.StreamReader, log: Path, hide: Sequence[str]) -> str:
    """Writes what a program prints to its log line by line, without the seat's token."""
    whole, rest = [], b""

    def write(data: bytes) -> None:
        for secret in filter(None, hide):
            data = data.replace(secret.encode(), HIDDEN.encode())
        file.write(data)
        whole.append(data)

    with log.open("wb", buffering=0) as file:
        try:
            while chunk := await stream.read(65536):
                lines, newline, rest = (rest + chunk).rpartition(b"\n")
                write(lines + newline)
        finally:
            write(rest)
            text = b"".join(whole).decode("utf-8", "replace")
    return text


async def run_cli(
    command: Sequence[str],
    *,
    cwd: Path,
    env: Mapping[str, str],
    stdin_text: str,
    timeout_s: float,
    stdout_log: Path,
    stderr_log: Path,
    hide: Sequence[str] = (),
) -> tuple[int | None, str, str, bool]:
    """Runs a program to its end: exit code, stdout, stderr, and whether it ran out of time. Kills it if cancelled.

    env is added to this program's own environment. hide lists texts that must not reach the logs."""
    check_batch_arguments(command)
    pipe = asyncio.subprocess.PIPE
    process = await asyncio.create_subprocess_exec(
        *command,
        cwd=cwd,
        env={**os.environ, **env},
        stdin=pipe,
        stdout=pipe,
        stderr=pipe,
        start_new_session=os.name != "nt",  # so that _kill reaches its children
    )

    async def feed() -> None:
        with suppress(ConnectionError):  # the program may end without reading it
            process.stdin.write(stdin_text.encode())
            await process.stdin.drain()
        process.stdin.close()

    feeder = asyncio.create_task(feed())
    copies = [
        asyncio.create_task(_copy(process.stdout, stdout_log, hide)),
        asyncio.create_task(_copy(process.stderr, stderr_log, hide)),
    ]
    timed_out = False
    try:
        async with asyncio.timeout(timeout_s):
            # Not process.wait(), which also waits for children that keep the pipes open.
            while process.returncode is None:
                await asyncio.sleep(0.1)
    except TimeoutError:
        timed_out = True
    finally:
        await _kill(process)
        feeder.cancel()
        _, open_pipes = await asyncio.wait(copies, timeout=KILL_SECONDS)
        for task in open_pipes:
            task.cancel()
    output = await asyncio.gather(*copies, return_exceptions=True)
    # A cancelled copy has its text only in the log.
    logs = (stdout_log, stderr_log)
    texts = [
        x if isinstance(x, str) else log.read_text("utf-8", "replace")
        for x, log in zip(output, logs, strict=True)
    ]
    return process.returncode, *texts, timed_out


def json_lines(text: str) -> Iterator[dict]:
    """The JSON objects among the lines of a program's output."""
    for line in text.splitlines():
        if line.lstrip().startswith("{"):
            with suppress(ValueError):
                event = json.loads(line)
                if isinstance(event, dict):
                    yield event


def json_object(text: str) -> dict:
    """The JSON object that is a program's whole output, or all after a few lines of warnings."""
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if line.lstrip().startswith("{"):
            with suppress(ValueError):
                found, _ = json.JSONDecoder().raw_decode("".join(lines[i:]).lstrip())
                return found
    return {}


def write_json(file: Path, data: dict) -> Path:
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
    return file


def write_mcp_json(
    ctx: SeatContext, path: Path, settings: Mapping | None = None, **server: object
) -> Path:
    """Writes this seat's MCP server to path, in the mcpServers form that most agents read.

    server adds keys to the server's entry, and settings adds keys to the file."""
    program, *args = ctx.mcp_command
    entry = {"command": program, "args": args, "env": ctx.mcp_env, **server}
    return write_json(path, {**(settings or {}), "mcpServers": {"table": entry}})


@dataclass
class Launch:
    """How to start a coding agent for one seat."""

    command: list[str]
    env: dict[str, str]  # added to the environment of this program
    stdin: str


@dataclass
class Reply:
    """What an agent's output says about its run."""

    text: str
    usage: UsageStats = field(default_factory=UsageStats)
    error: str | None = None


class CliAdapter(Adapter):
    """Plays a seat with a coding agent that takes one prompt, plays, and ends."""

    program = ""
    supported_options = CLI_OPTIONS
    min_context_tokens = 0  # the smallest max_context_tokens that works

    def executable(self, spec: PilotSpec) -> list[str]:
        first, *more = spec.command or [self.program]
        return [resolve_executable(first), *more]

    def unplaced(self, spec: PilotSpec) -> set[str]:
        limit = spec.max_context_tokens
        return {"max_context_tokens"} if limit and limit < self.min_context_tokens else set()

    def problems(self, spec: PilotSpec) -> list[str]:
        command = self.executable(spec)
        name = command[0]
        found = [] if shutil.which(name) else [f"{name} is not installed, or not on the PATH"]
        try:
            check_batch_arguments(command, spec.extra_args)
        except ValueError as e:
            found.append(str(e))
        if (spec.max_context_tokens or math.inf) < self.min_context_tokens:
            found.append(f"max_context_tokens of {self.kind} is at least {self.min_context_tokens}")
        return super().problems(spec) + found

    def launch(self, ctx: SeatContext) -> Launch:
        """Writes the agent's settings to ctx.workdir and says how to start it."""
        raise NotImplementedError

    def describe(self, ctx: SeatContext) -> dict:
        spec = ctx.spec
        # A roster's command and extra_args may hold a key, so the dry run starts from a pilot without them.
        shown = replace(
            spec,
            command=spec.command and [FROM_ROSTER],
            extra_args=spec.extra_args and [FROM_ROSTER],
        )
        launch = self.launch(replace(ctx, spec=shown))
        env = {k: HIDDEN if k in ctx.mcp_env else v for k, v in launch.env.items()}
        env |= dict.fromkeys(spec.env, FROM_ROSTER)
        return {"mcp_command": ctx.mcp_command, "command": launch.command, "env": env}

    def parse(self, stdout: str) -> Reply:
        return Reply(stdout.strip())

    async def run(self, ctx: SeatContext) -> Outcome:
        launch = self.launch(ctx)
        ctx.log_dir.mkdir(parents=True, exist_ok=True)
        stdout_log = ctx.log_dir / f"{ctx.log_name}.stdout.log"
        code, stdout, stderr, timed_out = await run_cli(
            launch.command,
            cwd=ctx.workdir,
            env={**launch.env, **ctx.spec.env},
            stdin_text=launch.stdin,
            timeout_s=ctx.spec.timeout_s,
            stdout_log=stdout_log,
            stderr_log=ctx.log_dir / f"{ctx.log_name}.stderr.log",
            hide=[ctx.assignment.token],
        )
        reply = self.parse(stdout)
        error = reply.error
        if timed_out:
            error = f"No end after {ctx.spec.timeout_s} seconds."
        elif code and not error:
            error = f"Exit code {code}: {stderr.strip()[-500:] or stdout.strip()[-500:]}"
        status = "timeout" if timed_out else "error" if error else "ok"
        return Outcome(status, reply.text, error, reply.usage, code, str(stdout_log))
