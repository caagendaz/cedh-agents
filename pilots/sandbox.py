"""Each pilot's own folder, notebook and MCP server."""

import shutil
import sys
import tempfile
import time
from contextlib import suppress
from pathlib import Path

from table.pilot_tools import SeatTools, primer_files

from .prompt import build_prompts
from .types import MCP_MODES, NOTEBOOK_MODES, PilotSpec, SeatAssignment, SeatContext


def compose_exec(repo_root: Path, *options: str) -> list[str]:
    """Runs a command in the container of the table, from any folder."""
    compose = ["docker", "compose", "-f", str(repo_root / "compose.yaml")]
    return [*compose, "--project-directory", str(repo_root), "exec", "-T", *options, "table"]


def notebook_rel_path(mode: str, spec: PilotSpec, seat: SeatAssignment, run_id: str) -> str | None:
    """Where the notebook is, under league/. None is the lasting notebook of the pilot, ID/DECK.

    The copies are not in notebooks/pilots/, which holds the lasting ones, and brief.py takes all in it for pilots."""
    if mode == "shared":
        return None
    if mode == "by-pilot":
        return f"notebooks/by-pilot/{spec.notebook_slug}/{seat.pilot}.md"
    if mode == "ephemeral":
        return f"notebooks/ephemeral/{run_id}/{seat.seat.lower()}-{seat.deck}.md"
    raise ValueError(f"notebooks must be one of {', '.join(NOTEBOOK_MODES)}, not {mode!r}.")


def build_mcp_command(
    mode: str,
    seat: SeatAssignment,
    wait_ms: int,
    repo_root: Path,
    league_dir: Path,
    notebook: str | None,
    reads: str = "guides",
) -> tuple[list[str], dict[str, str]]:
    """Starts table/mcp_server.py for one seat, in the table's container or with this Python.

    Returns the command and what to add to its environment. The token is only in the latter, because a command line
    can be read by every program on the machine."""
    env = {"MTG_TOKEN": seat.token}
    mine = ["--pilot", seat.pilot, "--wait-ms", str(wait_ms), "--port", str(seat.port)]
    if reads != "guides":
        mine += ["--reads", reads]
    if mode == "docker":
        # -e with a name alone: compose takes the value from its own environment
        command = [*compose_exec(repo_root, "-e", "MTG_TOKEN"), "python3", "table/mcp_server.py"]
        command += mine
        if notebook:
            command += ["--notebook-path", f"/repo/league/{notebook}"]
        return command, env
    if mode == "local":
        command = [sys.executable, str(repo_root / "table" / "mcp_server.py"), *mine]
        command += ["--root", str(league_dir.parent), "--host", seat.host]
        if notebook:
            command += ["--notebook-path", str(league_dir / notebook)]
        return command, env
    raise ValueError(f"mcp_mode must be one of {', '.join(MCP_MODES)}, not {mode!r}.")


def create_seat_context(
    seat: SeatAssignment,
    spec: PilotSpec,
    *,
    repo_root: Path,
    league_dir: Path,
    log_dir: Path,
    mcp_mode: str = "docker",
    notebook_mode: str = "shared",
    run_id: str = "run",
    about: str = "",
    reads: str = "guides",
) -> SeatContext:
    """Makes the pilot's empty folder. It writes nothing under league/. about is for the pilot's first prompt."""
    notebook = notebook_rel_path(notebook_mode, spec, seat, run_id)
    system_prompt, user_prompt = build_prompts(
        seat, about, reads, [] if reads == "guides" else primer_files(league_dir.parent, seat.deck)
    )
    command, env = build_mcp_command(
        mcp_mode, seat, spec.table_wait_ms, repo_root, league_dir, notebook, reads
    )
    # resolved, because agents compare it with the folder that they find themselves in
    workdir = Path(tempfile.mkdtemp(prefix=f"cedh-{seat.game}-{seat.seat}-")).resolve()
    return SeatContext(
        assignment=seat,
        spec=spec,
        repo_root=repo_root,
        league_dir=league_dir,
        workdir=workdir,
        log_dir=log_dir,
        mcp_mode=mcp_mode,
        notebook_mode=notebook_mode,
        notebook_rel_path=notebook,
        reads=reads,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        mcp_command=command,
        mcp_env=env,
    )


def seat_tools(ctx: SeatContext) -> SeatTools:
    """The tools of this seat, without an MCP server."""
    seat, notebook = ctx.assignment, ctx.notebook_rel_path
    return SeatTools(
        seat.token,
        seat.pilot,
        ctx.league_dir.parent,
        host=seat.host,
        port=seat.port,
        wait_ms=ctx.spec.table_wait_ms,
        notebook_path=ctx.league_dir / notebook if notebook else None,
        reads=ctx.reads,
    )


def start_notebook(ctx: SeatContext) -> None:
    """Copies the lasting notebook to where this pilot keeps its own. If the container did it, root would own the copy."""
    if ctx.notebook_rel_path:
        seat_tools(ctx).ensure_notebook()


def cleanup(ctx: SeatContext) -> None:
    """Removes the pilot's folder, and its notebook if that was for one game."""
    for _ in range(20):
        shutil.rmtree(ctx.workdir, ignore_errors=True)
        if not ctx.workdir.exists():
            break
        time.sleep(0.1)  # Windows keeps the folder for a moment after its process has ended
    if ctx.notebook_mode == "ephemeral" and ctx.notebook_rel_path:
        notebook = ctx.league_dir / ctx.notebook_rel_path
        with suppress(OSError):
            notebook.unlink(missing_ok=True)
            notebook.with_name(f".{notebook.name}.lock").unlink(missing_ok=True)
        with suppress(OSError):  # not empty yet: another seat still has its notebook there
            notebook.parent.rmdir()
            notebook.parent.parent.rmdir()
