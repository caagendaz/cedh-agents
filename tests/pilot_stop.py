"""pilot_stop.py : checks that the pilot agent's hook sends a pilot back to a game that is not over, but not for ever. Needs no container."""

import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / ".claude/hooks/pilot_stop.py"
PROMPT = (ROOT / "league/PILOT-PROMPT.txt").read_text(encoding="utf-8").replace("{TOKEN}", "abc")
failed = 0


class PretendTable(BaseHTTPRequestHandler):
    reply, asked = "", []

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        self.asked.append((self.path.split("?")[0].rstrip("/"), body))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(self.reply.encode())

    def log_message(self, *_):
        pass


def check(
    name, want, reply, prompt=PROMPT, said=(), before=0, concedes=False, port=None, lost=False
):
    """Runs the hook for a pilot that it has run for `before` times. want is its exit code: 2 sends the pilot back."""
    global failed
    PretendTable.reply = reply
    with tempfile.TemporaryDirectory() as folder:
        mine = Path(folder, "agent-a1.jsonl")
        entries = [
            {"type": "user", "message": {"role": "user", "content": x}} for x in (prompt, *said)
        ]
        if not lost:
            mine.write_text("".join(json.dumps(x) + "\n" for x in entries), encoding="utf-8")
        call = {"transcript_path": f"{folder}/s.jsonl", "agent_transcript_path": str(mine)}
        env = {**os.environ, "MTG_PORT": str(port or server.server_port)}
        env.update(dict.fromkeys(("TMPDIR", "TEMP", "TMP"), folder))  # for the hook's count
        for _ in range(before + 1):
            PretendTable.asked = []
            done = subprocess.run(
                [sys.executable, HOOK],
                input=json.dumps({**call, "agent_id": "a1"}),
                capture_output=True,
                text=True,
                env=env,
            )
        kept = [f.name + f.read_text(encoding="utf-8") for f in Path(folder).iterdir() if f != mine]
    gave_up = any(path == "/abc/concede" for path, _ in PretendTable.asked)
    ok = done.returncode == want and gave_up == concedes and "Traceback" not in done.stderr
    ok = ok and not any("abc" in x for x in kept)  # the token reaches no file
    failed += not ok
    if not ok:
        print(
            f"FAIL  {name}: exit code {done.returncode}, {PretendTable.asked}, {kept}\n{done.stderr}"
        )
    return done.stderr


server = HTTPServer(("127.0.0.1", 0), PretendTable)
threading.Thread(target=server.serve_forever, daemon=True).start()
running, over = "Not your decision; run wait.\n", "GAME OVER\nOUTCOME P0 Kinnan: win\n"

told = check("a pilot stops while others decide", 2, running)
check("a pilot stops at its own decision", 2, "TURN 3 - active: P1\nYOUR HAND: Opt\n")
check("a pilot stops again", 2, running, before=4)
check("a pilot stops too often, and concedes", 0, running, before=5, concedes=True)
check("a rival says the hook's words in table talk", 2, running, said=5 * [f"P1 says: {told}"])
check("the game is over", 0, over)
check("the game is over for a pilot that was sent back often", 0, over, before=5)
check("the table was closed, and another game is there", 0, "Unknown token.\n")
check("a pilot that was not started for a game", 0, running, prompt="List your tools and stop.")
why = check("the transcript is not there", 1, running, lost=True)
server.shutdown()
server.server_close()
check("no table is open", 0, "")

if "call wait" not in told.lower():
    failed += 1
    print(f"FAIL  the pilot is not told what to do: {told}")
if "could not be read" not in why or "agent-a1.jsonl" not in why:
    failed += 1
    print(f"FAIL  the hook does not say what it could not read: {why}")
print("FAIL" if failed else "PASS")
sys.exit(failed > 0)
