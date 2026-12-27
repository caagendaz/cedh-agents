"""Before and around the table: what stops a game from starting, settings from the roster, and a table left open."""

import asyncio
import contextlib
import functools
import io
import json
import os
import re
import signal
import stat
import sys
import threading
import time
from pathlib import Path
from typing import ClassVar

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import play
from pilot_helpers import (
    DECKS,
    OUT,
    PILOTS,
    TOKENS,
    GameTable,
    World,
    check,
    clean_environment,
    finish,
    manifest,
    pilot_folders,
    refusal,
    serve,
)

from pilots import runner, table
from pilots.adapters.cmd import CmdAdapter
from pilots.config import RosterConfig
from pilots.prompt import build_prompts
from pilots.table import seat_assignments
from pilots.types import Outcome, PilotSpec

clean_environment()
runner.say = table.say = lambda text: None
world = World()
refused = refusal(ValueError, runner.GameError)
port = serve(GameTable).server_port
ran = []


def script(root, name, *args):
    """In the place of the container. draw.py writes the row, as the real one does."""
    ran.append((name, args))
    if name == "draw.py":
        named = args[2:] if args[:1] == ("--seed",) else args
        game = named[0] if named else "8"  # the next one
        row = f"game,seat1,seat2,seat3,seat4,sits_out\n{game}," + ",".join(PILOTS) + ",\n"
        world.write("league/seating.csv", row)
        return f"{game} {' '.join(PILOTS)}\nsits out: nobody\n"
    return json.dumps(manifest(port, game="8")) if name == "start.sh" else "done"


table.table_script = script
base = {"league_dir": world.league, "repo_root": world.top}


def start(**k):
    return asyncio.run(runner.run_game(**{**base, "log_dir": world.top / "log", **k}))


def why_not(**k):
    return refused(start, **k)


# --- a game that cannot start
missing = PilotSpec("codex", command=["no-such-program"])
for text, k in (
    (
        "no-such-program is not installed",
        {"seat_overrides": {"p0": missing}, "all_spec": "ollama:x"},
    ),
    ("Nobody plays P0", {}),
    ("No table answers", {"manifest": manifest(1), "all_spec": "ollama:x"}),
    ("not what start.sh --json prints", {"manifest": {"game": "7"}}),
    ("each with a token", {"manifest": {**manifest(), "seats": []}, "all_spec": "ollama:x"}),
    ("Game 8 is not drawn", {"manifest": None, "game": "8", "all_spec": "ollama:x"}),
    ("not the number of a game", {"manifest": None, "game": "../8", "all_spec": "ollama:x"}),
    ("not the number of a game", {"manifest": None, "game": "08", "all_spec": "ollama:x"}),
    ("draw the next one", {"manifest": None, "all_spec": "ollama:x"}),
    (
        "a dry run cannot",
        {"manifest": None, "game": "8", "draw": True, "dry_run": True, "all_spec": "ollama:x"},
    ),
    ("wait_ms must be more than 0", {"manifest": manifest(port), "wait_ms": 0}),
):
    k = {"manifest": manifest(port), **k}
    why = why_not(**k)
    check(f"does not start: {text}", text in why, why)

# --- nothing is drawn for pilots that cannot play
by_deck = RosterConfig.from_dict(
    {"decks": {deck: "ollama:x" for deck in DECKS} | {"sisay": "gemini-api"}}
)
for name, k in (
    ("no pilot", {}),
    ("an unknown kind", {"all_spec": "gpt"}),
    ("a missing program", {"seat_overrides": {"p3": missing}, "all_spec": "ollama:x"}),
    ("an option that is not supported", {"all_spec": PilotSpec("gemini", effort="high")}),
    ("a budget that nothing holds", {"all_spec": PilotSpec("ollama", "x", max_budget_usd=1)}),
    ("a seat of [seats] without a pilot", {"roster": RosterConfig(seats={"P0": missing})}),
    ("any pilot of [decks]", {"roster": by_deck, "by_deck": True}),
    ("a seat that does not exist", {"all_spec": "ollama:x", "seat_overrides": {"p7": "claude"}}),
):
    ran.clear()
    if name == "any pilot of [decks]":
        by_deck.decks["sisay"] = PilotSpec(
            "ollama", "x", effort="high", temperature=1, command=["x"]
        )
    why = why_not(game="8", draw=True, **k)
    check(f"no draw for {name}", why and not ran, (why, ran))
check("and no row in seating.csv", not (world.league / "seating.csv").exists())


# --- the roster's defaults count without play.py
class Quiet:
    """A pilot that ends at once. Records what it was given."""

    supported_options = frozenset({"wait_ms", "max_replies"})
    seen: ClassVar = []

    def problems(self, spec):
        return []

    async def run(self, ctx):
        self.seen.append((ctx.mcp_mode, ctx.notebook_mode, ctx.assignment.host, ctx.spec.wait_ms))
        return Outcome("ok", "done")


def quiet(kind):
    return Quiet()


defaults = {"mcp_mode": "local", "notebooks": "ephemeral", "host": "localhost", "wait_ms": 1234}
roster = RosterConfig.from_dict({"defaults": defaults})
opened = {"manifest": manifest(port), "all_spec": "claude", "adapters": quiet, "finish": False}
start(roster=roster, **opened)
want = [("local", "ephemeral", "localhost", 1234)] * 4
check("run_game takes [defaults] of its roster", Quiet.seen == want, Quiet.seen)
Quiet.seen.clear()
asked = {"mcp_mode": "docker", "notebooks": "shared", "host": "127.0.0.1", "wait_ms": 700}
start(roster=roster, **opened, **asked)
want = [("docker", "shared", "127.0.0.1", 700)] * 4
check("what the caller says comes first", Quiet.seen == want, Quiet.seen)
why = why_not(roster=RosterConfig(defaults={"notebooks": "mine"}), **opened)
check("also a roster made in code is checked", "Unknown notebooks" in why, why)


class QuietCmd(CmdAdapter):
    async def run(self, ctx):
        return Outcome("ok", "done")


roster = RosterConfig.from_dict(
    {
        "defaults": {"model": "m", "effort": "high"},
        "pilots": {"smith": {"kind": "cmd", "command": [sys.executable]}},
    }
)
smiths = {**opened, "all_spec": "smith", "adapters": lambda kind: QuietCmd()}
outcome = start(roster=roster, **smiths)
saved = json.loads(outcome.pilots_file.read_text("utf-8"))["seats"]
got = [(x["pilot_label"], x["model"], x["settings"].get("effort")) for x in saved]
check(
    "pilots.json names no default that a cmd pilot cannot take",
    got == [("cmd", None, None)] * 4,
    got,
)

# --- from a drawn game: opens the table itself
GameTable.decisions.clear()
ran.clear()
new = {"game": "8", "draw": True, "seed": 5, "all_spec": "claude", "adapters": quiet}
errors = io.StringIO()
with contextlib.redirect_stderr(errors):
    outcome = start(**new)
got = [(name, args[:4]) for name, args in ran]
want = [("draw.py", ("--seed", "5", "8")), ("start.sh", ("--json", "1", "8", "5"))]
check("draws, opens the table, plays and saves", got[:2] == want and len(got) == 3, got)
check("a saved table leaves no manifest", "Manifest:" not in errors.getvalue(), errors.getvalue())
told = build_prompts(seat_assignments(manifest(1))[0], "This game is the final.")[1]
check("a pilot is told what the game decides", "This game is the final." in told, told)
seat = seat_assignments(manifest(1))[0]
told = build_prompts(seat, "", "primer", ["league/primers/x/1.txt"])[1]
only = "league/primers/x/1.txt" in told and "guide.md" not in told and "without guides" in told
check("a pilot with only a primer is not sent to a guide", only, told)
told = build_prompts(seat, "", "both", ["league/primers/x/1.txt"])[1]
check("a pilot can have both", "league/primers/x/1.txt" in told and "guide.md" in told, told)

GameTable.decisions.clear()
ran.clear()
with contextlib.redirect_stderr(io.StringIO()):
    outcome = start(**{**new, "game": None})
got = [(name, args[:4]) for name, args in ran]
want = [("draw.py", ("--seed", "5")), ("start.sh", ("--json", "1", "8", "5"))]
check("plays the next game, whose number draw.py names", got[:2] == want, got)
check("and says which one that is", outcome.game == "8", outcome.game)


# --- a table that was opened and not closed
def left_open(what, fake=script, **k):
    """Runs a game that ends badly or early, and returns the error and what was left behind for the user."""
    table.table_script = fake
    errors, why = io.StringIO(), ""
    with contextlib.redirect_stderr(errors):
        try:
            start(**{**new, "draw": False, **k})
        except BaseException as e:  # noqa: BLE001 also a stop
            why = f"{type(e).__name__}: {e}"
    table.table_script = script
    text = errors.getvalue()
    found = re.search(r"Manifest: (.+)", text)
    saved = None
    if found:
        file = Path(found[1])
        saved = file.read_text("utf-8")
        mode = stat.S_IMODE(file.stat().st_mode)
        if (
            sys.platform != "win32"
        ):  # Windows has no such bits, and its temporary folder is the user's own
            check(f"{what}: only its user can read the manifest", mode == 0o600, oct(mode))
        file.unlink()
    check(f"{what}: says where the manifest is", saved is not None, (why, text))
    return why, text, saved


def no_answer(root, name, *args):
    return json.dumps(manifest(1, game="8")) if name == "start.sh" else script(root, name, *args)


why, text, saved = left_open("no table answers", no_answer)
check("the manifest is what start.sh printed", json.loads(saved) == manifest(1, game="8"), saved)
check("with OUT", f"OUT: {OUT}" in text and f"finish.sh 1 8 {OUT}" in text, text)
check("but no token on the screen", not any(x in text + why for x in TOKENS), text)


def not_json(root, name, *args):
    return f'{{"out": "{OUT}", "seats": [' if name == "start.sh" else script(root, name, *args)


why, text, saved = left_open("JSON cut off", not_json)
check("JSON cut off: an error with OUT", "did not print JSON" in why and OUT in text, (why, text))
got = table._out_folder(json.dumps({"out": 'C:\\a "b"'}))
check("OUT is read from the JSON", got == 'C:\\a "b"', got)


def not_saved(root, name, *args):
    if name == "finish.sh":
        raise runner.GameError("finish.sh failed with exit code 1:\nNo result yet")
    return script(root, name, *args)


_, text, _ = left_open("finish.sh fails", not_saved)
check("finish.sh fails: with OUT", OUT in text, text)
_, text, _ = left_open("--no-finish", finish=False)
check("--no-finish: with OUT", OUT in text, text)


class Stops(Quiet):
    async def run(self, ctx):
        raise KeyboardInterrupt


why, text, _ = left_open("a stop while playing", adapters=lambda kind: Stops())
check("a stop while playing: still a stop", why.startswith("KeyboardInterrupt"), why)


def slow(root, name, *args):
    time.sleep(0.5)
    return script(root, name, *args)


async def stopped_while_opening():
    run = runner.run_game(**base, **{**new, "draw": False}, log_dir=world.top / "opening")
    task = asyncio.create_task(run)
    await asyncio.sleep(0.2)
    task.cancel()
    await asyncio.wait([task])
    return task.cancelled()


table.table_script = slow
errors = io.StringIO()
with contextlib.redirect_stderr(errors):
    was_cancelled = asyncio.run(stopped_while_opening())
table.table_script = script
found = re.search(r"Manifest: (.+)", errors.getvalue())
check(
    "a stop while start.sh runs waits for its manifest", was_cancelled and found, errors.getvalue()
)
if found:
    Path(found[1]).unlink()


def busy(root, name, *args):
    if name == "start.sh":
        raise runner.GameError("start.sh failed with exit code 1:\ntable 1 is busy")
    return script(root, name, *args)


table.table_script = busy
errors = io.StringIO()
with contextlib.redirect_stderr(errors):
    why = why_not(**{**new, "draw": False})
check(
    "a table that does not open leaves no manifest",
    "busy" in why and "Manifest" not in errors.getvalue(),
    why,
)

# --- Ctrl-C, as play.py sees it
# Also where the checks run in the background, which ignores Ctrl-C
signal.signal(signal.SIGINT, signal.default_int_handler)
finished = []


def stop_during(stopped, fails=False):
    """A table whose script of that name gets a Ctrl-C, and only then does its work."""

    def fake(root, name, *args):
        if name != stopped:
            return script(root, name, *args)
        signal.raise_signal(signal.SIGINT)
        time.sleep(0.5)
        if name == "finish.sh":
            finished.append((world.league / "pilot-logs/.pilots-8.json").is_file())
        if fails:
            raise table.GameError("finish.sh failed with exit code 1:\nNo result yet")
        return script(root, name, *args)

    return fake


def ctrl_c(fake, *args):
    """Runs play.py with pretend pilots, and returns its exit code and what it printed to stderr."""
    table.table_script = fake
    play.run_game = functools.partial(runner.run_game, **base, adapters=quiet)
    sys.argv = ["play.py", *args, "--all", "claude", "--log-dir", str(world.top / "ctrl-c")]
    printed, out = io.BytesIO(), io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
    errors = io.TextIOWrapper(printed, encoding="utf-8", newline="\n")
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(errors):
        code = play.main()
        errors.flush()
    table.table_script = script
    return code, printed.getvalue().decode()


def staging():
    return list((world.league / "pilot-logs").glob(".pilots-*"))


def stopped_cleanly(got, end):
    """Whether the run stopped and left no table. Before its last lines Python may complain that the signal of
    raise_signal met a loop that was closing."""
    code, text = got
    said_open = "still open" in text or "may still be open" in text
    return code == 130 and text.endswith(end) and not said_open


GameTable.decisions.clear()
got = ctrl_c(stop_during("draw.py"), "8", "--draw")
check("a stop before a table opens: only Stopped", stopped_cleanly(got, "Stopped.\n"), got)

GameTable.decisions.clear()
got = ctrl_c(stop_during("finish.sh"), "8")
check(
    "a stop while finish.sh runs waits for it",
    finished == [True] and not staging(),
    (got, finished),
)
check("and says nothing about an open table", stopped_cleanly(got, "done\nStopped.\n"), got)

GameTable.decisions.clear()
code, text = ctrl_c(stop_during("finish.sh", fails=True), "8")
found = re.search(r"Manifest: (.+)", text)
good = code == 130 and found and "No result yet" in text and "is still open" in text
check(
    "a stop while finish.sh fails: the table is open, with its manifest",
    good and not staging(),
    text,
)
if found:
    Path(found[1]).unlink()

(world.top / "open.json").write_text(json.dumps(manifest(port, game="8")), "utf-8")
joined = ("--manifest", str(world.top / "open.json"))
GameTable.decisions.clear()
code, text = ctrl_c(stop_during("finish.sh", fails=True), *joined)
good = code == 130 and "which you joined, is still open" in text and "Manifest:" not in text
check("a stop with a joined table left open says so", good, text)
GameTable.decisions.clear()
got = ctrl_c(stop_during("finish.sh"), *joined)
check("but not after it is saved", stopped_cleanly(got, "done\nStopped.\n"), got)


def interrupt_main_thread():
    """A Ctrl-C that also wakes a main thread which waits, as one from a terminal does. On Linux raise_signal
    would stay with the thread that calls it."""
    if os.name == "nt":
        signal.raise_signal(signal.SIGINT)
    else:
        signal.pthread_kill(threading.main_thread().ident, signal.SIGINT)


def stop_twice(what, *args):
    """A finish.sh that gets a second Ctrl-C once the run says it waits, and ends only after play.py has."""
    said, workers, ended = [], [], []
    waiting, release = threading.Event(), threading.Event()

    def note(text):
        said.append(text)
        if text.startswith("Waiting for"):
            waiting.set()

    def fake(root, name, *rest):
        if name != "finish.sh":
            return script(root, name, *rest)
        workers.append(threading.current_thread())
        interrupt_main_thread()
        waiting.wait(10)
        time.sleep(0.3)  # for the run to be waiting again
        interrupt_main_thread()
        release.wait(20)
        ended.append(True)
        return "done"

    table.say = note
    GameTable.decisions.clear()
    code, text = ctrl_c(fake, *args)
    early = not ended
    release.set()
    for worker in workers:
        worker.join(10)
    table.say = lambda text: None
    waits = [x for x in said if x.startswith("Waiting for")]
    once = len(waits) == 1 and waits[0].endswith("(Ctrl-C again to stop waiting).")
    check(f"{what}: says once that it waits", once, said)
    check(f"{what}: a second stop does not wait for finish.sh", code == 130 and early, (code, text))
    check(
        f"{what}: the table only may be open",
        "may still be open" in text and "is still open" not in text,
        text,
    )
    return text


text = stop_twice("two stops, joined table", *joined)
check("two stops, joined table: names it", "which you joined, may still be open" in text, text)
text = stop_twice("two stops, own table", "8")
found = re.search(r"Manifest: (.+)", text)
check("two stops, own table: says where the manifest is", found, text)
if found:
    Path(found[1]).unlink()
check("no pilot folder is left", not pilot_folders("8"), pilot_folders("8"))

world.close()
finish()
