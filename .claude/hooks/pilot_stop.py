#!/usr/bin/env python3
"""Hook of the pilot agent: a pilot does not leave a game that is still running.

Claude Code runs this when a pilot is about to end, with the event as JSON on stdin. If the pilot's table still plays,
exit code 2 sends the pilot back to it. One that was sent back SEND_BACKS times and stops again has conceded, so that
the others do not wait for it until time is called."""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "table"))
from pilot_prompt import first_prompt
from pilot_tools import SeatToolError, TableClient

SEND_BACKS = 5  # in one game. Claude Code itself lets a pilot go that is sent back 8 times without using a tool
STILL_ON = "Your game is not over, and the other players wait for you."


def times_sent_back(call):
    """How often this hook has sent the pilot back, from the pilot's transcript."""
    with Path(call["agent_transcript_path"]).open(encoding="utf-8") as lines:
        entries = [json.loads(line) for line in lines if STILL_ON in line]
    return sum(entry.get("type") == "user" for entry in entries)


call = json.load(sys.stdin)
token = re.search(r"your token is ([A-Za-z0-9-]+)", first_prompt(call))  # as in PILOT-PROMPT.txt
if not token:
    sys.exit()  # it was not started for a game
table = TableClient(token[1], wait_ms=500)
try:
    if re.search(r"^(GAME OVER|Unknown token\.)$", table.table(), re.MULTILINE):
        sys.exit()
    if times_sent_back(call) >= SEND_BACKS:
        table.concede(f"The pilot stopped {SEND_BACKS + 1} times before the end of the game.")
        sys.exit()
except SeatToolError:
    sys.exit()  # the table is closed
print(
    f"{STILL_ON} Call wait, and play on until a reply says GAME OVER. If you truly cannot, call concede with the reason.",
    file=sys.stderr,
)
sys.exit(2)
