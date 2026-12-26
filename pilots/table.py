"""The table of one game: its scripts, its seats, its manifest, and what a user needs if it is left open."""

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from collections.abc import Callable, Mapping
from pathlib import Path

from .common import in_thread, say
from .config import SEATS
from .sandbox import compose_exec
from .types import SeatAssignment

RESTART = "To close the table without a result, run: docker compose restart table"


class GameError(Exception):
    """The game could not be started or finished. The text says what to do."""


def check_table_ready(host: str, port: int) -> bool:
    """Whether a table answers there: the curl check from the README. A proxy must not answer in its place."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://{host}:{port}/bad/wait", b"x", timeout=10) as r:
            return r.read().decode("utf-8", "replace").strip() == "Unknown token."
    except (OSError, ValueError):
        return False


def _here(repo_root: Path) -> bool:
    """Whether the table was built on this machine, as env.sh checks it, and not only in the container."""
    return (repo_root / "build/classes/MtgTable.class").is_file()


def table_script(repo_root: Path, script: str, *args: str) -> str:
    """Runs a script from scripts/ where the table is, and returns what it prints."""
    if _here(repo_root):
        command = [str(repo_root / "scripts" / script), *args]
    else:
        command = [*compose_exec(repo_root), f"scripts/{script}", *args]
    # In a group of its own, so that Ctrl-C does not stop a script halfway through opening or saving a game.
    if os.name == "nt":
        own_group = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    else:
        own_group = {"start_new_session": True}
    try:
        done = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            check=False,
            **own_group,
        )
    except OSError as e:
        raise GameError(f"Cannot run {command[0]}: {e}") from e
    if done.returncode:
        why = "\n".join(x.strip() for x in (done.stdout, done.stderr) if x.strip())
        raise GameError(f"{script} failed with exit code {done.returncode}:\n{why}")
    return done.stdout


async def to_the_end(
    waiting: str, call: Callable[..., str], *args: object
) -> tuple[asyncio.Future[str], bool]:
    """Runs a script to its end, also if the run is stopped meanwhile: a script that is cut off leaves a table or a
    file behind, and nobody knows what it did. A second Ctrl-C does not wait.

    Returns the finished job, whose result() is what the script printed or raises its error, and whether the run was
    stopped. The caller then has to raise CancelledError, once it has noted what the script did."""
    job = asyncio.ensure_future(in_thread(call, *args))
    stopped = False
    while not job.done():
        try:
            await asyncio.wait([job])  # which, unlike await job, does not cancel it
        except asyncio.CancelledError:
            if not stopped:  # asyncio.run cancels once more for a second Ctrl-C, and the job too
                say(f"{waiting} (Ctrl-C again to stop waiting).")
            stopped = True
    return job, stopped


async def draw_game(repo_root: Path, game: str | None, seed: int | None) -> str:
    """Draws the pilots and seats of a game into league/seating.csv, and returns what draw.py prints.

    That starts with the number of the game. Without a game, draw.py takes the next number."""
    seeded = [] if seed is None else ["--seed", str(seed)]
    named = [] if game is None else [game]
    return await in_thread(table_script, repo_root, "draw.py", *seeded, *named)


def _out_folder(printed: str) -> str:
    """The output folder that start.sh --json printed."""
    try:
        about = json.loads(printed)
    except ValueError:  # cut off, so there is only the text to search
        found = re.search(r'"out"\s*:\s*"([^"]+)"', printed)
        return found[1] if found else "OUT"
    return str(about.get("out") or "OUT") if isinstance(about, dict) else "OUT"


def keep_manifest(printed: str, repo_root: Path, table: int, game: str, state: str) -> None:
    """Leaves what a user needs to go on with a table that this run opened and did not see closed.

    state is what to say of the table."""
    handle, file = tempfile.mkstemp(prefix=f"cedh-manifest-{game}-", suffix=".json")  # 0600
    with os.fdopen(handle, "w", encoding="utf-8") as out:
        out.write(printed)
    out_dir = _out_folder(printed)
    finish = "scripts/finish.sh"
    if not _here(repo_root):
        finish = f"docker compose exec table {finish}"
    print(
        f"\nThe table of game {game} {state}.\n"
        f"  Manifest: {file}\n"
        f"  OUT: {out_dir}\n"
        f"  To play on: python3 scripts/play.py --manifest {file}, and name the pilots again\n"
        f"  To save the game after GAME OVER: {finish} {table} {game} {out_dir}\n"
        f"  {RESTART}\n"
        "The manifest holds the seats' secret tokens, so delete it afterwards.",
        file=sys.stderr,
        flush=True,
    )


async def open_table(repo_root: Path, table: int, game: str, seed: int | None) -> str:
    """Runs start.sh and returns what it prints. A stop waits for it, so that its table is not lost."""
    say(f"Opening table {table} for game {game}")
    seeded = [] if seed is None else [str(seed)]
    args = (repo_root, "start.sh", "--json", str(table), game, *seeded)
    waiting = "Waiting for start.sh, so that its table is not lost"
    job, stopped = await to_the_end(waiting, table_script, *args)
    if not stopped:
        return job.result()
    try:
        keep_manifest(job.result(), repo_root, table, game, "is still open")
    except (GameError, asyncio.CancelledError) as e:  # the latter after a second stop
        print(f"{e}\nThe table may be open all the same. {RESTART}", file=sys.stderr)
    raise asyncio.CancelledError


def read_manifest(source: Path | Mapping) -> dict:
    """The JSON of start.sh --json. PowerShell saves it as UTF-16, which json.loads finds out from the bytes."""
    if isinstance(source, Mapping):
        return dict(source)
    try:
        return json.loads(Path(source).read_bytes())
    except (OSError, ValueError) as e:
        raise GameError(f"Cannot read the manifest {source}: {e}") from e


def _assignments(manifest: Mapping, host: str) -> list[SeatAssignment]:
    try:
        seats = sorted(manifest["seats"], key=lambda x: x["index"])
        summary = ", ".join(
            f"{x['seat']} {x['name']} ({x['deck']}, {x['pilot'].split('/')[0]})" for x in seats
        )
        return [
            SeatAssignment(
                seat=x["seat"],
                index=x["index"],
                pilot=x["pilot"],
                deck=x["deck"],
                deck_name=x["name"],
                token=x.get("token", ""),
                primers=list(x.get("primers", [])),
                seats_summary=summary,
                game=str(manifest["game"]),
                table=int(manifest["table"]),
                port=int(manifest["port"]),
                host=host,
            )
            for x in seats
        ]
    except (AttributeError, KeyError, TypeError, ValueError) as e:
        raise GameError(f"The manifest is not what start.sh --json prints: {e!r}") from e


def seat_assignments(manifest: Mapping, host: str = "127.0.0.1") -> list[SeatAssignment]:
    """The four seats of an open table."""
    seats = _assignments(manifest, host)
    if tuple(x.seat for x in seats) != SEATS or not all(x.token for x in seats):
        raise GameError("The manifest needs the seats P0 to P3, each with a token.")
    return seats


def unopened_seats(league_dir: Path, game: str, table: int, host: str) -> list[SeatAssignment]:
    """The seats of a drawn game before its table is open, as start.sh will name them. They have no tokens."""
    seating = league_dir / "seating.csv"
    rows = seating.read_text("utf-8").splitlines() if seating.is_file() else []
    pilots = next((x.split(",")[1:5] for x in rows if x.split(",")[0] == game), [])
    if len(pilots) != 4:
        raise GameError(f"Game {game} is not drawn. Use --draw, or run scripts/draw.py {game}.")
    seats = []
    for i, pilot in enumerate(pilots):
        if not re.fullmatch(r"pilot-[0-9]+/[a-z-]+", pilot):
            raise GameError(
                f"Game {game}: {pilot!r} in league/seating.csv is not a pilot, pilot-NUMBER/DECK."
            )
        deck = pilot.split("/")[1]
        name = "".join(x[:1].upper() + x[1:] for x in deck.split("-"))
        primers = sorted((league_dir / "primers").glob(f"{deck}*.txt"))
        seat = {"seat": f"P{i}", "index": i, "pilot": pilot, "deck": deck, "name": name}
        seats.append({**seat, "primers": [f"league/primers/{x.name}" for x in primers]})
    return _assignments({"table": table, "game": game, "port": 8098 + table, "seats": seats}, host)


def finish_game(
    repo_root: Path, league_dir: Path, manifest: Mapping, labels: list[str], pilots_file: Path
) -> str:
    """Runs finish.sh. The container sees league/, so pilots.json goes there for the moment."""
    staged = league_dir / "pilot-logs" / f".pilots-{manifest['game']}.json"
    staged.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(pilots_file, staged)
    seen = str(staged) if _here(repo_root) else f"/repo/league/pilot-logs/{staged.name}"
    where = (str(manifest["table"]), str(manifest["game"]), str(manifest.get("out", "")))
    args = ("--pilots", ",".join(labels), "--pilots-file", seen, *where)
    try:
        return table_script(repo_root, "finish.sh", *args)
    finally:
        staged.unlink(missing_ok=True)
