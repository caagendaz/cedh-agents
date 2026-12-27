"""What one pilot may do: the table commands, reading its own files, and editing its notebook.

mcp_server.py serves this over MCP. A program that calls a model's API itself can use SeatTools directly: give the model
TOOL_SPECS and pass each of its calls to dispatch_tool. Needs only the standard library, so it runs in the container and
on the host."""

# The pilot agent's hook imports this file with the system's Python, which is 3.9 on macOS.
from __future__ import annotations

import contextlib
import http.client
import itertools
import json
import os
import re
import shutil
import time
import urllib.parse
import urllib.request
from collections.abc import Iterator, Sequence
from pathlib import Path

if os.name == "nt":
    import msvcrt
else:
    import fcntl

MAX_WAIT_MS = 540_000  # as in Seat.java, which answers STILL WAITING after this long
MIN_WAIT_MS = 500
LOCK_SECONDS = 10
MIN_REPLY_BYTES = 1_000
PART_NOTE_BYTES = 150  # room for what PartedTools says at the end of a part


class SeatToolError(Exception):
    """A refused or failed call. The text is meant for the pilot."""


def _spec(name: str, description: str, required: Sequence[str] = (), /, **properties: dict) -> dict:
    schema = {
        "type": "object",
        "properties": properties,
        "required": list(required),
        "additionalProperties": False,
    }
    return {"name": name, "description": description, "input_schema": schema}


def _strings(description: str) -> dict:
    return {"description": description, "items": {"type": "string"}, "type": "array"}


_CODE = {"description": "The answer code at the end of your latest prompt.", "type": "string"}
# In act and say, because a note of its own is one more request, which reads the whole game again. A note explains a
# play. Claude's safeguards refuse a prompt that asks for a model's private reasoning, and then the pilot cannot play.
_NOTE = {
    "default": "",
    "description": "A short explanation of this play for the record of the game: the plan, and what on the table speaks for it. No other player sees it. It saves you a call of the tool note.",
    "type": "string",
}
# Decision.java only names these answers. In a prompt, this text would be read again with every later one. A tool's
# description stays when a pilot's game is summarized.
_PASSING = (
    "When you have priority, you can also answer with one of these. "
    "pass = pass priority once: the top of the stack resolves if everyone passes, and with an empty stack the game "
    "moves to the next step. "
    "resolve = keep passing until the stack is empty or an opponent casts or activates something. "
    "ignore = pass, and never ask again this game about this same source; unignore undoes that. "
    "yield = pass until this player's turn ends, attacks included, unless an opponent casts or activates something. "
    "It never skips your own main phase from upkeep. "
    "endstep = pass until the end step before your next turn, the usual time for a fetchland or another ability that "
    "can wait. It asks sooner only if you are attacked, if an opponent targets you or something of yours, or if you "
    "can use a card that you did not have yet, and it never skips your own main phase from upkeep. "
    "nextturn = pass until your next turn, whatever happens. "
    "You still hear table talk; if you say something there, endstep and nextturn end. "
    "When you cast or activate, you also pass priority. To keep it, end that answer with hold."
)

TABLE_SPECS = [
    _spec(
        "wait",
        "Blocks until you have a decision, then returns it. If it returns STILL WAITING, call it again. Other players can take many minutes.",
    ),
    _spec(
        "act",
        f"Answers the current decision, then blocks until your next one and returns it. {_PASSING}",
        ["code", "answers"],
        note=_NOTE,
        code=_CODE,
        answers=_strings(
            'Answers used one after another, for example ["#54.0", "ok"] to cast a spell and pay automatically.'
        ),
    ),
    _spec(
        "say",
        'Talks to the whole table, out loud, then blocks until you have to answer again. Prompts write this as: say KIND show="Card Name" "TEXT".',
        ["code"],
        note=_NOTE,
        code=_CODE,
        text={
            "default": "",
            "description": "What every player hears. May be empty for agree, refuse, nothing and leave.",
            "type": "string",
        },
        kind={
            "default": "talk",
            "description": "talk = only speak. draw = propose a draw. takeback = ask for the last spell to be taken back. deal = offer a deal, with text as its terms. agree or refuse = answer a proposal. nothing = no reply. leave = stay out of the rest.",
            "enum": ["talk", "draw", "takeback", "deal", "agree", "refuse", "nothing", "leave"],
            "type": "string",
        },
        show={"default": []} | _strings("Names of cards in your hand to show to everyone."),
        partners={"default": []}
        | _strings('Only for a deal: who you offer it to, for example ["p1"].'),
        until={
            "default": 0,
            "description": "Only for a deal: the last turn on which it holds.",
            "type": "integer",
        },
    ),
    _spec(
        "note",
        "Adds a short explanation of a play to the record of the game. No other player sees it. If you act or say something next, give the note there instead.",
        ["reason"],
        reason={"type": "string"},
    ),
    _spec("table", "Returns the whole table again. Works only while it is your decision."),
    _spec("card", "Returns the rules text of any card.", ["name"], name={"type": "string"}),
    _spec(
        "concede",
        "Gives up the game for you, for good. You are out as if you had been knocked out, and the others play on. Only for when you cannot go on playing, never as a move and never because you are behind.",
        ["reason"],
        reason={
            "description": "Why you cannot go on. Private: no other player ever sees it.",
            "type": "string",
        },
    ),
]

FILE_SPECS = [
    _spec("list_files", "Lists the files you may read, and says what each one is for."),
    _spec(
        "read_file",
        "Returns the text of one of the files that list_files names. Every other file is refused.",
        ["path"],
        path={
            "description": 'The path as list_files prints it, for example "guides/_how-to-play-cedh.md".',
            "type": "string",
        },
    ),
    _spec(
        "edit_notebook",
        "Replaces one piece of text in your own notebook. Read the notebook again just before you change it.",
        ["old_text", "new_text"],
        old_text={
            "description": "Text that is in the notebook exactly once. To add an entry, give the heading above it. May be empty only if the notebook is empty.",
            "type": "string",
        },
        new_text={
            "description": "What replaces old_text. Repeat the parts of old_text that must stay.",
            "type": "string",
        },
    ),
]

TOOL_SPECS = TABLE_SPECS + FILE_SPECS

# Not in TOOL_SPECS, because only a pilot with PartedTools has it.
MORE_SPEC = _spec(
    "more",
    "Returns the next part of a long reply. The part before it says when there is one, and what to give here.",
    ["part"],
    part={"description": 'Which part, for example "3-2".', "type": "string"},
)


def notebook_of(pilot: str) -> str:
    """The lasting notebook of a pilot, ID/DECK, under league/. start.sh makes it before the pilot's first game."""
    return f"notebooks/pilots/{pilot}.md"


def is_allowed_read(rel_posix: str, pilot: str) -> bool:
    """Whether this pilot, ID/DECK, may read this path under league/. .claude/hooks/pilot_files.py asks this too."""
    if "\\" in rel_posix or "\0" in rel_posix or ".." in rel_posix.split("/"):
        return False
    ident, deck = (re.escape(x) for x in pilot.split("/"))
    mine = ("BRIEF.md", "LEAGUE.md", "guides/_how-to-play-cedh.md")
    mine += (notebook_of(pilot), f"briefs/{pilot}.md")
    others = rf"decks/[a-z-]+\.txt|guides/[a-z-]+\.md|primers/{deck}[^/]*\.txt"
    # everything else that this pilot has learned
    others += rf"|notebooks/pilots/{ident}/[A-Za-z0-9_-]+\.md|handover/{ident}/{deck}\.md"
    return rel_posix in mine or bool(re.fullmatch(others, rel_posix))


def learned_files(league_dir: Path, pilot: str) -> list[str]:
    """The files under league/ with something that this pilot, ID/DECK, has learned: its notebooks and its handover.

    Not the empty ones, nor a notebook that is still the template. is_allowed_read says whether the pilot can open each."""
    league_dir = Path(league_dir)
    ident = pilot.split("/")[0]
    template = league_dir / "notebooks/_template.md"
    blank = _read(template) if template.is_file() else ""
    files = sorted((league_dir / "notebooks/pilots" / ident).glob("*.md"))
    found = []
    for file in [*files, league_dir / f"handover/{pilot}.md"]:
        if not file.is_file():
            continue
        text = _patiently(file.read_bytes).decode("utf-8", "replace").replace("\r\n", "\n")
        if text.strip() not in ("", blank.replace("{PILOT}", f"{ident}/{file.stem}").strip()):
            found.append(file.relative_to(league_dir).as_posix())
    return found


def _locate(league_dir: Path, rel_posix: str, pilot: str) -> Path | None:
    """The real file behind an allowed path. None if the path is not allowed, or is a link to a file that is not."""
    if not is_allowed_read(rel_posix, pilot):
        return None
    league_dir = league_dir.resolve()
    try:
        file = (league_dir / rel_posix).resolve()
    except (OSError, ValueError, RuntimeError):  # such as links in a circle
        return None
    if not file.is_relative_to(league_dir):
        return None
    return file if is_allowed_read(file.relative_to(league_dir).as_posix(), pilot) else None


def allowed_read_paths(league_dir: Path, pilot: str) -> list[str]:
    """The files under league/ that exist and that this pilot may read."""
    league_dir = Path(league_dir)
    found = {p.relative_to(league_dir).as_posix() for x in ("*", "*/*") for p in league_dir.glob(x)}
    # which are deeper
    found |= {notebook_of(pilot), f"briefs/{pilot}.md", *learned_files(league_dir, pilot)}
    located = ((rel, _locate(league_dir, rel, pilot)) for rel in found)
    return sorted(rel for rel, file in located if file and file.is_file())


def _patiently(action, *args):
    """Windows refuses to open or replace a file for the moment in which someone else has it open."""
    for _ in range(40):
        try:
            return action(*args)
        except PermissionError:
            if os.name != "nt":
                raise
            time.sleep(0.05)
    return action(*args)


def _read(file: Path) -> str:
    return _patiently(file.read_bytes).decode("utf-8").replace("\r\n", "\n")


def _write(file: Path, text: str) -> None:
    """Replaces the file in one step, so that nobody reads half of it. Call with its lock held."""
    part = file.with_name(f".{file.name}.tmp")
    part.write_text(text, encoding="utf-8", newline="\n")
    if file.exists():  # the server may run as root in the container, and the file belongs to a user
        shutil.copymode(file, part)
        if os.name != "nt":
            with contextlib.suppress(PermissionError):
                os.chown(part, file.stat().st_uid, file.stat().st_gid)
    _patiently(os.replace, part, file)


@contextlib.contextmanager
def _locked(file: Path) -> Iterator[None]:
    """One writer at a time, among threads and processes. The system frees the lock if its holder dies."""
    file.parent.mkdir(parents=True, exist_ok=True)
    # A file of its own, because _write puts a new file in the place of the notebook.
    lock = os.open(file.with_name(f".{file.name}.lock"), os.O_RDONLY | os.O_CREAT, 0o666)
    try:
        deadline = time.monotonic() + LOCK_SECONDS
        while True:
            try:
                if os.name == "nt":
                    msvcrt.locking(lock, msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except (BlockingIOError, PermissionError):
                if time.monotonic() > deadline:
                    raise TimeoutError("another program is changing it. Try again") from None
                time.sleep(0.02)
        try:
            yield
        finally:
            if os.name == "nt":
                msvcrt.locking(lock, msvcrt.LK_UNLCK, 1)
    finally:
        os.close(lock)  # also ends flock


def _checked(spec: dict, arguments: dict) -> dict:
    """The arguments of a model's call, if they fit the tool. Models make mistakes that Python would only trip over later."""
    name, schema = spec["name"], spec["input_schema"]
    if not isinstance(arguments, dict):
        raise SeatToolError(f"{name} takes an object with its arguments.")
    known = schema["properties"]
    wrong = [f"{x} is missing" for x in schema["required"] if x not in arguments]
    wrong += [f"there is no argument {x}" for x in arguments if x not in known]
    good = {}
    for key in arguments.keys() & known.keys():
        value, want = arguments[key], known[key]
        if isinstance(value, str) and want["type"] != "string":
            with contextlib.suppress(ValueError):  # some models send '["ok"]' for ["ok"]
                value = json.loads(value)
        if want["type"] == "array":
            fits = isinstance(value, (list, tuple)) and all(isinstance(x, str) for x in value)
        else:
            fits = type(value) is {"string": str, "integer": int}[want["type"]]
        if not fits:
            wrong.append(
                f"{key} must be {'a list of strings' if 'items' in want else want['type']}"
            )
        elif "enum" in want and value not in want["enum"]:
            wrong.append(f"{key} must be one of {', '.join(want['enum'])}")
        good[key] = value
    if wrong:
        raise SeatToolError(f"{name} was not run: {'; '.join(wrong)}.")
    return good


class TableClient:
    """The table commands of the player who holds this token."""

    specs = TABLE_SPECS

    def __init__(
        self,
        token: str,
        host: str = "127.0.0.1",
        port: int | None = None,
        wait_ms: int = MAX_WAIT_MS,
    ):
        self.token = token
        self.host = host
        # start.sh ends each token with the port of its table
        own = re.search(r"-(\d{4})$", token)
        self.port = port or int(own[1] if own else os.environ.get("MTG_PORT") or 8099)
        self.wait_ms = min(max(int(wait_ms), MIN_WAIT_MS), MAX_WAIT_MS)

    def _post(self, command: str, *lines: str, code: str = "", blocks: bool = False) -> str:
        body = "\n".join(" ".join(x.split("\n")) for x in lines).encode()
        path = "/".join(urllib.parse.quote(x, safe="") for x in (self.token, command, code))
        if blocks and self.wait_ms != MAX_WAIT_MS:
            path += f"?wait_ms={self.wait_ms}"
        # never through a proxy, which would see the token
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(
                f"http://{self.host}:{self.port}/{path}",
                body,
                timeout=max(60, self.wait_ms / 1000 + 50),
            ) as r:
                reply = r.read().decode()
        except (OSError, http.client.HTTPException) as e:
            raise SeatToolError(
                f"The table does not answer: {e}. If wait fails as well, the table is closed: stop and report it."
            ) from e
        if reply.startswith("!! Not used:"):
            raise SeatToolError(reply)
        return reply

    def wait(self) -> str:
        return self._post("wait", blocks=True)

    def act(self, code: str, answers: Sequence[str], note: str = "") -> str:
        if note.strip():
            self.note(note)
        return self._post("act", *answers, code=code, blocks=True)

    def say(
        self,
        code: str,
        text: str = "",
        kind: str = "talk",
        show: Sequence[str] = (),
        partners: Sequence[str] = (),
        until: int = 0,
        note: str = "",
    ) -> str:
        if note.strip():
            self.note(note)
        words = [f"show={card}" for card in show]
        if kind == "deal":
            words.append("deal=" + ",".join(partners))
        elif kind != "talk":
            words.append(kind)
        elif not show and text.strip(" .").lower() in ("", "nothing", "say nothing"):
            words, text = ["nothing"], ""
        if until:
            words.append(f"until={until}")
        if text:
            words.append("text=" + text)
        return self._post("say", *words, code=code, blocks=True)

    def note(self, reason: str) -> str:
        return self._post("note", reason)

    def table(self) -> str:
        return self._post("table")

    def card(self, name: str) -> str:
        return self._post("card", name)

    def concede(self, reason: str) -> str:
        return self._post("concede", reason)

    def dispatch_tool(self, name: str, arguments: dict) -> str:
        """Runs one call of a model."""
        spec = next((x for x in self.specs if x["name"] == name), None)
        if spec is None:
            names = ", ".join(x["name"] for x in self.specs)
            raise SeatToolError(f"There is no tool {name}. The tools are {names}.")
        return getattr(self, name)(**_checked(spec, arguments))


class SeatTools(TableClient):
    """Everything one pilot of the league may do in one game: the table commands, its files and its notebook."""

    specs = TOOL_SPECS

    def __init__(
        self,
        token: str,
        pilot: str,
        league_dir: Path,
        host: str = "127.0.0.1",
        port: int | None = None,
        wait_ms: int = MAX_WAIT_MS,
        notebook_path: Path | None = None,
    ):
        """pilot is an ID and a deck, such as pilot-05/kinnan. notebook_path puts its notebook elsewhere. It starts as a
        copy of the lasting one in league_dir."""
        super().__init__(token, host, port, wait_ms)
        if not re.fullmatch(r"pilot-[0-9]+/[a-z-]+", pilot):
            raise SeatToolError(f"{pilot!r} is not a pilot, pilot-NUMBER/DECK.")
        self.pilot = pilot
        self.deck = deck = pilot.split("/")[1]
        self.league_dir = Path(league_dir).resolve()
        self._brief = f"briefs/{pilot}.md"  # brief.py copies the lasting notebook into it
        self._notebook = notebook_of(pilot)
        self._moved = notebook_path is not None
        self.notebook_path = Path(notebook_path or self.league_dir / self._notebook).absolute()
        if not (self.league_dir / f"decks/{deck}.txt").is_file():
            raise SeatToolError(f"There is no deck {deck} in {self.league_dir / 'decks'}.")

    def _file(self, path: str) -> Path:
        file = _locate(self.league_dir, path, self.pilot)
        if file is None:
            raise SeatToolError(
                f"Pilots may not read {path}. You play {self.deck}: read only the files that list_files names. "
                "Opponents' decklists and guides are open. The notebooks of other pilots are not."
            )
        if self._moved and file == self.league_dir / self._brief:
            raise SeatToolError(
                f"Pilots may not read {path} here: it holds this pilot's lasting notebook, and you keep a copy "
                "of your own. Read your guide, notebook and decklist one by one."
            )
        return file

    def ensure_notebook(self) -> Path:
        """Where the notebook is. A notebook that was moved is first copied from the one in league_dir."""
        first = self._file(self._notebook)
        if not self._moved:
            return first
        file = self.notebook_path.resolve()
        if not file.exists() and first.is_file():
            with _locked(file):
                if not file.exists():  # another game may have been faster
                    _write(file, _read(first))
        return file

    def list_files(self) -> str:
        paths = set(allowed_read_paths(self.league_dir, self.pilot)) | {self._notebook}
        if self._moved:
            paths.discard(self._brief)
        groups = (
            ("The rules of the game and of the league. Read both in full", r"(BRIEF|LEAGUE)\.md"),
            ("How to play, in general and with your deck", rf"guides/(_.*|{self.deck}\.md)"),
            ("Your notebook. Change it with edit_notebook", re.escape(self._notebook)),
            ("More of what you have learned. Read it in full", r"notebooks/.*|handover/.*"),
            ("Your 100 cards", rf"decks/{self.deck}\.txt"),
            ("Other decks. Read those of your three opponents", r"decks/.*"),
            ("Guides of the other decks. Read those of your three opponents", r"guides/.*"),
            ("Primers for your deck. Long: look things up in them", r"primers/.*"),
            ("What you take over from the pilot before you, in one file", r"briefs/.*"),
        )
        text = []
        for label, pattern in groups:
            mine = sorted(x for x in paths if re.fullmatch(pattern, x))
            paths -= set(mine)
            if mine:
                text.append(f"{label}:\n" + "".join(f"  {x}\n" for x in mine))
        return "\n".join(text)

    def read_file(self, path: str) -> str:
        path = path.removeprefix("league/")
        file = self._file(path)
        try:
            if path == self._notebook:
                file = self.ensure_notebook()
                if not file.exists():  # nobody has written in it yet
                    return ""
            return _read(file)
        except (FileNotFoundError, IsADirectoryError):
            raise SeatToolError(f"{path} does not exist. list_files names the files.") from None
        except (OSError, ValueError) as e:
            raise SeatToolError(f"{path} could not be read: {e}.") from e

    def edit_notebook(self, old_text: str, new_text: str) -> str:
        old, new = (x.replace("\r\n", "\n") for x in (old_text, new_text))
        try:
            file = self.ensure_notebook()
            with _locked(file):
                text = _read(file) if file.exists() else ""
                at = text.find(old)
                if not old and text:
                    raise SeatToolError(
                        "Nothing was changed: old_text may be empty only if the notebook is empty. "
                        "Give the text to replace, for example the heading above your new entry."
                    )
                if at < 0:
                    raise SeatToolError(
                        f"Nothing was changed: old_text is not in your notebook. Read {self._notebook} again "
                        "and copy the text exactly."
                    )
                if old and text.find(old, at + 1) >= 0:
                    raise SeatToolError(
                        "Nothing was changed: old_text is in your notebook more than once. "
                        "Give more of the text around it."
                    )
                _write(file, text[:at] + new + text[at + len(old) :])
        except (OSError, ValueError) as e:
            raise SeatToolError(f"{self._notebook} could not be changed: {e}.") from e
        return f"Updated {self._notebook}."


def split_text(text: str, size: int) -> list[str]:
    """Pieces of at most size bytes in UTF-8 that together are the text. It cuts after a line where it can."""
    pieces, rest = [], text.encode()
    while len(rest) > size:
        at = rest.rfind(b"\n", 0, size) + 1
        if not at:
            at = size
            while rest[at] & 0xC0 == 0x80:  # never inside a character
                at -= 1
        pieces.append(rest[:at].decode())
        rest = rest[at:]
    return [*pieces, rest.decode()]


class PartedTools:
    """The tools of a client, for a program that cuts long replies: a pilot gets them in parts, and reads on with more.

    A cut reply looks complete to a pilot, or names a file that it cannot open."""

    def __init__(self, client: TableClient, max_bytes: int):
        self.client = client
        self.max_bytes = max(max_bytes, MIN_REPLY_BYTES)
        self.specs = [*client.specs, MORE_SPEC]
        self._replies = itertools.count(1)
        self._parts: dict[str, str] = {}

    def _first_part(self, reply: str) -> str:
        """The reply, or its first part if it is too long. The other parts wait for more."""
        if len(reply.encode()) <= self.max_bytes:
            return reply
        first, *others = split_text(reply, self.max_bytes - PART_NOTE_BYTES)
        number, count = (
            next(self._replies),
            len(others) + 1,
        )  # a pilot can ask for several files at once

        def noted(text: str, part: int) -> str:
            if part == count:
                return text
            line = "" if text.endswith("\n") else "\n"
            return (
                f"{text}{line}[Part {part} of {count}. Before you do anything else, read on: "
                f'call more with part "{number}-{part + 1}".]'
            )

        self._parts |= {f"{number}-{i}": noted(x, i) for i, x in enumerate(others, 2)}
        return noted(first, 1)

    def dispatch_tool(self, name: str, arguments: dict) -> str:
        """Runs one call of a model."""
        if name == "more":
            part = _checked(MORE_SPEC, arguments)["part"]
            if part not in self._parts:
                raise SeatToolError(f"There is no part {part}. Give it as the part before it says.")
            return self._parts[part]
        try:
            return self._first_part(self.client.dispatch_tool(name, arguments))
        except SeatToolError as e:
            raise SeatToolError(self._first_part(str(e))) from e
