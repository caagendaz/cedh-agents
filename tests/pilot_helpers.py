"""What pilot_tools_test.py and the files in tests/pilot/ share: checks, pretend servers and a pretend league."""

import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DECKS = ("blue-farm", "rog-si", "kinnan", "yuriko")
PILOTS = tuple(f"pilot-0{i}/{deck}" for i, deck in enumerate(DECKS, 1))
NOTEBOOK = "# {} notebook\n\n## Game log\n"
TOKENS = [f"token-of-seat-{i}" for i in range(4)]
OUT = "/var/tmp/folder-with-every-hand"
KEY = "dummy-test-key"
_results = []


def check(name, condition, detail=""):
    _results.append(bool(condition))
    print("ok " if condition else "BAD", name, "" if condition else str(detail)[-1500:], flush=True)


def finish():
    """Ends a file of checks. A file that checked nothing has failed."""
    passed = bool(_results) and all(_results)
    print("PASS" if passed else "FAIL", flush=True)
    sys.exit(not passed)


def refusal(*errors):
    """A function that makes a call and returns the text of its error, or an empty text if it went through."""

    def refused(call, *a, **k):
        try:
            call(*a, **k)
        except errors as e:
            return str(e)
        return ""

    return refused


def clean_environment():
    """Takes away what could send a check somewhere else, and gives each provider a pretend key."""
    for name in list(os.environ):
        if name.lower().endswith("_proxy") or name.endswith("_API_KEY") or name.startswith("MTG_"):
            del os.environ[name]
    os.environ.pop("OPENAI_BASE_URL", None)
    for name in ("OPENAI", "OPENROUTER", "ANTHROPIC", "GEMINI"):
        os.environ[f"{name}_API_KEY"] = KEY


# --- pretend servers


class PretendServer(BaseHTTPRequestHandler):
    """Answers every POST with what answer returns: a status, and bytes, text or JSON."""

    def answer(self, body):
        raise NotImplementedError

    def do_POST(self):
        status, reply = self.answer(self.rfile.read(int(self.headers["Content-Length"])))
        if isinstance(reply, str):
            reply = reply.encode()
        elif not isinstance(reply, bytes):
            reply = json.dumps(reply).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)

    def log_message(self, *a):
        pass


class PretendTable(PretendServer):
    """Records what it is asked, and answers with the next reply or an echo of the command."""

    asked: ClassVar = []
    replies: ClassVar = []

    def answer(self, body):
        self.asked.append((self.path, body.decode()))
        return 200, self.replies.pop(0) if self.replies else self.path.split("/")[2] + " done"


class PretendModel(PretendServer):
    """An API that records what it is asked, and answers with the next reply: a status and JSON."""

    asked: ClassVar = []
    replies: ClassVar = []

    def answer(self, body):
        self.asked.append((self.path, dict(self.headers), json.loads(body)))
        return self.replies.pop(0)


class GameTable(PretendServer):
    """A table whose four seats all have to come before anyone gets a decision, and then two decisions each."""

    everyone: ClassVar = threading.Barrier(4)
    decisions: ClassVar = {}
    asked: ClassVar = []

    def answer(self, body):
        _, token, command, *_ = self.path.split("?")[0].split("/")
        if token not in TOKENS:
            return 200, "Unknown token.\n"
        self.asked.append((TOKENS.index(token), command, body.decode(), self.path.split("?")[-1]))
        done = self.decisions.get(token, 0)
        if command == "note":
            return 200, "Noted (private).\n"
        if command == "wait" and done == 0:
            try:
                self.everyone.wait(20)
            except threading.BrokenBarrierError:
                return 200, "GAME OVER\nThe seats did not play at the same time.\n"
        if command == "act":
            done = self.decisions[token] = done + 1
        return 200, "GAME OVER\nP2 won\n" if done >= 2 else f"Keep this hand? code {done}\n"


def serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


# --- a pretend league and game


def manifest(port=8099, table=1, game="7"):
    """As start.sh --json prints it."""
    seats = [
        {
            "seat": f"P{i + 1}",
            "index": i + 1,
            "pilot": PILOTS[i],
            "deck": deck,
            "name": deck.title(),
        }
        for i, deck in enumerate(DECKS)
    ]
    for seat, token in zip(seats, TOKENS):
        seat["token"] = token
    return {"table": table, "game": game, "port": port, "out": OUT, "seats": seats}


class World:
    """A pretend league in a temporary folder, and the pilots' folders made from it. close removes them all."""

    def __init__(self):
        self.folder = tempfile.TemporaryDirectory()
        self.top = Path(self.folder.name).resolve()
        self.league = self.top / "league"
        self.contexts = []
        for name in ("rules/BRIEF.md", "rules/LEAGUE.md", "rules/how-to-play-cedh.md"):
            self.write(name, f"text of {name}\n")
        for pilot, deck in zip(PILOTS, DECKS):
            self.write(f"decks/{deck}/main.txt", "1 Sol Ring\n")
            self.write(f"decks/{deck}/guide.md", f"guide of {deck}\n")
            self.write(f"league/notebooks/pilots/{pilot}.md", NOTEBOOK.format(deck))

    def write(self, name, text):
        file = self.top / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, "utf-8", newline="\n")

    def context(self, spec, seat=1, **k):
        """The folder of one pilot. seat is a number, or a SeatAssignment."""
        from pilots.sandbox import create_seat_context
        from pilots.table import seat_assignments

        if isinstance(seat, int):
            seat = seat_assignments(manifest())[seat]
        k = {"repo_root": ROOT, "league_dir": self.league, "log_dir": self.top / "logs", **k}
        self.contexts.append(create_seat_context(seat, spec, **{"run_id": "r1", **k}))
        return self.contexts[-1]

    def files(self):
        return {x: x.read_bytes() for x in self.league.rglob("*") if x.is_file()}

    def close(self):
        from pilots.sandbox import cleanup

        for ctx in self.contexts:
            cleanup(ctx)
        self.folder.cleanup()


def pilot_folders(game="7"):
    """The pilots' folders of a game that are on this machine now."""
    return set(Path(tempfile.gettempdir()).glob(f"cedh-{game}-*"))


def has(command, *part):
    """Whether these arguments follow each other in the command."""
    return any(tuple(command[i : i + len(part)]) == part for i in range(len(command)))
