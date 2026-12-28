"""scripts/play.py as a command: its dry run, and what it refuses."""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pilot_helpers import (
    DECKS,
    KEY,
    OUT,
    PILOTS,
    ROOT,
    TOKENS,
    World,
    check,
    clean_environment,
    finish,
    manifest,
    pilot_folders,
)

clean_environment()
world = World()
(world.top / "manifest.json").write_text(json.dumps(manifest()), "utf-16")  # as PowerShell saves it
(world.top / "bad.toml").write_text("[seats\n", "utf-8")


def command_line(*args):
    command = [sys.executable, ROOT / "scripts/play.py", *map(str, args)]
    return subprocess.run(command, capture_output=True, text=True, cwd=world.top)


def listing():
    return sorted(world.league.rglob("*")) + sorted((ROOT / "league").rglob("*"))


before, old = listing(), pilot_folders()
play = ("--manifest", world.top / "manifest.json", "--roster", ROOT / "pilots.example.toml")
play += ("--dry-run",)
done = command_line(*play, "--seat", "p3=agy:a/b", "--wait-ms", "1234")
check("a dry run", done.returncode == 0 and "Nothing was started" in done.stdout, done)
for part in ("claude", "codex", "agy:a/b", "openrouter", "--strict-mcp-config", "1234"):
    check(f"a dry run shows {part}", part in done.stdout, done.stdout)
check(
    "the roster's defaults count",
    "notebooks/by-pilot/opus-high/pilot-01/" in done.stdout,
    done.stdout,
)
check("a dry run shows no secrets", not any(x in done.stdout for x in (*TOKENS, OUT, KEY)))

roster = {
    "defaults": {"notebooks": "shared"},
    "pilots": {
        "a": {"kind": "cmd", "command": ["no-such-agent", "--key=secret-in-command"]},
        "b": {"kind": "claude", "extra_args": ["secret-in-extra-args"]},
        "c": {"kind": "codex", "command": ["secret-as-program"], "env": {"A": "secret-in-env"}},
    },
    "seats": {"p1": "a", "p2": "b", "p3": "c", "p4": "gemini"},
}
(world.top / "secrets.json").write_text(json.dumps(roster), "utf-8")
done = command_line(*play[:2], "--roster", world.top / "secrets.json", "--dry-run")
output = done.stdout + done.stderr
check("a dry run with secrets in the roster", done.returncode == 0, done)
check("hides command, extra_args and env", "secret-" not in output, output)
check("and says so", "(from the roster)" in output, output)

# A drawn game whose table is not open: there are no tokens, and none are made up.
world.write(
    "league/seating.csv", "game,seat1,seat2,seat3,seat4,sits_out\n9," + ",".join(PILOTS) + ",\n"
)
code = f"""
import asyncio, sys
sys.path.insert(0, {str(ROOT)!r})
from pilots.runner import run_game
from pilots.table import unopened_seats
seats = unopened_seats({str(world.league)!r} and __import__("pathlib").Path({str(world.league)!r}), "9", 2, "h")
assert [(x.seat, x.pilot, x.deck_name, x.token, x.port) for x in seats][0] == ("P1", "pilot-01/blue-farm", "BlueFarm", "", 8100), seats
out = asyncio.run(run_game("9", all_spec="claude", dry_run=True, league_dir={str(world.league)!r}))
assert [x["deck"] for x in out.plans] == {list(DECKS)!r}, out.plans
assert "[token]" not in str(out.plans[0]["command"]), out.plans
print("ok")
"""
done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
check("a dry run of a drawn game needs no token", done.stdout.strip() == "ok", done)
world.write(
    "league/seating.csv", "game,seat1,seat2,seat3,seat4,sits_out\n9," + ",".join(DECKS) + ",\n"
)
done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
check("a row without pilots is refused", "is not a pilot" in done.stderr, done)
(world.league / "seating.csv").unlink()

check("a dry run leaves nothing", listing() == before and pilot_folders() == old)
for args, part in (
    ((), "name a GAME"),
    (("7", "--manifest", "x"), "leave out GAME"),
    (("--manifest", "x", "--draw"), "not open yet"),
    (("7", "--seat", "claude"), "p1=SPEC"),
    (("--manifest", world.top / "none.json", "--all", "claude"), "Cannot read the manifest"),
    ((*play, "--seat", "p9=claude"), "no seat 'p9'"),
    ((*play[:2], "--roster", world.top / "bad.toml"), "bad.toml"),
    ((*play, "--wait-ms", "-5"), "wait_ms must be more than 0"),
):
    done = command_line(*args)
    good = done.returncode == 2 and part in done.stderr and "Traceback" not in done.stderr
    check(f"the command is refused: {part}", good, done)

world.close()
finish()
