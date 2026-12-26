#!/usr/bin/env python3
"""Hook of the pilot agent: a pilot does not leave a game that is still running.

Claude Code runs this when a pilot is about to end, with the event as JSON on stdin. If the pilot's table still plays,
exit code 2 sends the pilot back to it. One that was sent back SEND_BACKS times and stops again has conceded, so that
the others do not wait for it until time is called."""

import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "table"))
from pilot_prompt import first_prompt
from pilot_tools import SeatToolError, TableClient

SEND_BACKS = 5  # in one game. Claude Code itself lets a pilot go that is sent back 8 times without using a tool
STILL_ON = "Your game is not over, and the other players wait for you."


def count_file(call):
    """Where this hook counts how often it sent this pilot back. Not in the transcript: rivals' table talk is in there."""
    # a pilot that runs as the main session has no agent_id
    pilot = re.sub(r"[^A-Za-z0-9_-]", "_", call.get("agent_id") or call["session_id"])
    return Path(tempfile.gettempdir(), f"mtg-pilot-stop-{pilot}")


call = json.load(sys.stdin)
try:
    prompt = first_prompt(call)
except (OSError, ValueError, KeyError) as e:
    sys.exit(
        f"The pilot was not sent back to its game: its first prompt could not be read. {type(e).__name__}: {e}"
    )
token = re.search(r"your token is ([A-Za-z0-9-]+)", prompt)  # as in PILOT-PROMPT.txt
if not token:
    sys.exit()  # it was not started for a game
table = TableClient(token[1], wait_ms=500)
try:
    if re.search(r"^(GAME OVER|Unknown token\.)$", table.table(), re.MULTILINE):
        sys.exit()
    count = count_file(call)
    sent_back = int(count.read_text()) if count.exists() else 0
    if sent_back >= SEND_BACKS:
        table.concede(f"The pilot stopped {SEND_BACKS + 1} times before the end of the game.")
        sys.exit()
except SeatToolError:
    sys.exit()  # the table is closed
count.write_text(str(sent_back + 1))
print(
    f"{STILL_ON} Call wait, and play on until a reply says GAME OVER. If you truly cannot, call concede with the reason.",
    file=sys.stderr,
)
sys.exit(2)
