#!/usr/bin/env python3
"""pilot_tools_test.py : checks table/pilot_tools.py against a pretend league and a pretend table. Needs no container and no packages."""

import contextlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from pilot_helpers import ROOT, PretendTable, check, finish, refusal, serve

sys.path.insert(0, str(ROOT / "table"))
import pilot_tools
from pilot_tools import (
    MORE_SPEC,
    TOOL_SPECS,
    PartedTools,
    SeatToolError,
    SeatTools,
    allowed_read_paths,
    is_allowed_read,
    learned_files,
    split_text,
)

for name in ("MTG_PORT", "http_proxy", "HTTP_PROXY"):
    os.environ.pop(name, None)
refused = refusal(SeatToolError)


folder = tempfile.TemporaryDirectory()
TOP = Path(folder.name).resolve()
LEAGUE = TOP / "league"
NOTEBOOK = "# RogSi\n\n## Lessons\n- Mulligan more.\n\n## Game log\n"
PILOT = "pilot-02/rog-si"
OWN = f"notebooks/pilots/{PILOT}.md"
RIVAL = "notebooks/pilots/pilot-09/rog-si.md"  # another pilot of the same deck
MINE = ["BRIEF.md", "LEAGUE.md", f"briefs/{PILOT}.md", "decks/kinnan.txt"]
MINE += ["decks/rog-si.txt", "guides/_how-to-play-cedh.md", "guides/kinnan.md", "guides/rog-si.md"]
MINE += [f"handover/{PILOT}.md", "notebooks/pilots/pilot-02/matchups.md"]  # what else it learned
MINE += [OWN, "primers/rog-si-author.txt"]
NOT_MINE = ["PILOT-PROMPT.txt", "seating.csv", "results.csv", "pilots.txt"]
NOT_MINE += ["briefs/pilot-09/rog-si.md", "briefs/rog-si-cards.md", "guides/_template.md"]
NOT_MINE += [RIVAL, "notebooks/pilots/pilot-01/kinnan.md", "notebooks/_template.md"]
NOT_MINE += [f"notebooks/by-pilot/opus/{PILOT}.md", "setups/12.toml"]
NOT_MINE += ["notebooks/pilots/pilot-09/matchups.md", "handover/pilot-09/rog-si.md"]
NOT_MINE += ["primers/kinnan-author.txt", "games/game-1/transcript.log"]
NOT_MINE += [f"20261225-2238-3f9a/game-0/{x}" for x in ("transcript.log", "game.log", "talk.log")]
NOT_MINE += ["pilot-logs/0-20261225-223800/P0-kinnan.jsonl"]
for name in MINE + NOT_MINE:
    file = LEAGUE / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(NOTEBOOK if name == OWN else f"text of {name} é\n", "utf-8")
(TOP / "secret.txt").write_text("secret")
SHARED = "gamelogs/leagues/20261225-2238-3f9a/game-0/transcript.log"  # next to league/
(TOP / SHARED).parent.mkdir(parents=True)
(TOP / SHARED).write_text("every hand")
seat = SeatTools("tok", PILOT, LEAGUE, port=1)

# --- which files a pilot may read
check("exactly its own files are allowed", allowed_read_paths(LEAGUE, PILOT) == MINE)

# --- what it has learned: not a file without a lesson, but also a file that it could not open, so that one can say so
MORE = LEAGUE / "notebooks/pilots/pilot-02"
template = (LEAGUE / "notebooks/_template.md").read_text("utf-8")
(LEAGUE / "notebooks/_template.md").write_text("# {PILOT}\n", "utf-8")
(MORE / "empty.md").write_text(" \n", "utf-8")
(MORE / "new.md").write_text("# pilot-02/new\r\n", "utf-8", newline="")
(MORE / "my notes.md").write_text("a lesson", "utf-8")
want = [f"notebooks/pilots/pilot-02/{x}.md" for x in ("matchups", "my notes")]
want += [OWN, f"handover/{PILOT}.md"]
got = learned_files(LEAGUE, PILOT)
check("what it has learned", sorted(got) == sorted(want), got)
got = allowed_read_paths(LEAGUE, PILOT)
check("lists no blank file and none that it cannot open", got == MINE, got)
for name in ("empty", "new", "my notes"):
    (MORE / f"{name}.md").unlink()
(LEAGUE / "notebooks/_template.md").write_text(template, "utf-8")
for name in MINE:
    for path in (name, "league/" + name):
        check(f"reads {path}", seat.read_file(path) == (LEAGUE / name).read_text("utf-8"))
TRICKS = ["../secret.txt", "league/../secret.txt", f"decks/../{RIVAL}", "", ".", "decks"]
TRICKS += ["decks\\..\\seating.csv", "primers/rog-si\\..\\..\\seating.csv"]
TRICKS += [str(TOP / "secret.txt"), str(LEAGUE / "BRIEF.md"), "/etc/passwd", "C:/Windows/win.ini"]
TRICKS += ["league/league/BRIEF.md", "primers/rog-si/../../seating.csv", "decks/a\0.txt"]
TRICKS += ["primers/rog-si\0.txt", "BRIEF.md\n"]
TRICKS += [SHARED, f"../{SHARED}", f"league/../{SHARED}", str(TOP / SHARED)]
for path in NOT_MINE + TRICKS:
    check(f"refuses {path!r}", "may not read" in refused(seat.read_file, path), path)
check("says that a file is missing", "does not exist" in refused(seat.read_file, "decks/none.txt"))

try:
    (LEAGUE / "decks/outside.txt").symlink_to(TOP / "secret.txt")
    (LEAGUE / "decks/inside.txt").symlink_to(LEAGUE / RIVAL)
except OSError:  # Windows lets only administrators and developers make links
    print("--  links are not checked: this user may not make them")
else:
    for name in ("outside", "inside"):
        path = f"decks/{name}.txt"
        check(
            f"refuses a link {name} league/",
            "may not read" in refused(seat.read_file, path),
        )
        check(f"does not list a link {name} league/", path not in seat.list_files())
        (LEAGUE / path).unlink()

# The hook of the pilot agent takes the list from pilot_tools.py.
with tempfile.TemporaryDirectory() as session:
    transcript = Path(session, "agent-a1.jsonl")
    entry = {
        "type": "user",
        "message": {"role": "user", "content": f"Your notebook is league/{OWN}."},
    }
    transcript.write_text(json.dumps(entry) + "\n", "utf-8")
    for path in MINE + NOT_MINE:
        call = {"transcript_path": str(transcript), "agent_id": "a1", "tool_name": "Read"}
        call["tool_input"] = {"file_path": str(ROOT / "league" / path)}
        hook = subprocess.run(
            [sys.executable, ROOT / ".claude/hooks/pilot_files.py"],
            input=json.dumps(call),
            capture_output=True,
            text=True,
        )
        same = hook.returncode == (0 if is_allowed_read(path, PILOT) else 2)
        check(f"the hook agrees about {path}", same, hook)

files = seat.list_files()
listed = [line.strip() for line in files.splitlines() if line.startswith("  ")]
check("lists every allowed file once", sorted(listed) == MINE, files)
rivals = files.split("Guides of the other decks", 1)[-1]
check("and which guide", "guides/kinnan.md" in rivals and "guides/rog-si.md" not in rivals, files)
check("says which deck is its own", "Your 100 cards:\n  decks/rog-si.txt\n" in files, files)
(LEAGUE / OWN).unlink()
check("always lists the notebook", OWN in seat.list_files())
for path in (OWN, "league/" + OWN):
    why = refused(seat.read_file, path)
    check(f"a missing notebook is empty: {path}", not why and seat.read_file(path) == "", why)
nowhere = TOP / "pilots/none/rog-si.md"
empty = SeatTools("t", PILOT, LEAGUE, notebook_path=nowhere)
check("also one that was moved", empty.read_file(OWN) == "")
check("reading it does not make it", not nowhere.exists())
seat.edit_notebook("", NOTEBOOK)
check("starts a missing notebook", seat.read_file(OWN) == NOTEBOOK)

why = refused(SeatTools, "t", "pilot-02/no-such", LEAGUE)
check("needs a deck that exists", "no deck no-such" in why, why)
for pilot in ("rog-si", "pilot-02", "pilot-02/../kinnan", "pilot-.*/rog-si", "opus/rog-si", ""):
    why = refused(SeatTools, "t", pilot, LEAGUE)
    check(f"{pilot!r} is not a pilot", "is not a pilot" in why, why)

# --- the notebook
own = LEAGUE / OWN
said = seat.edit_notebook("## Game log\n", "## Game log\n### Game 1: won\n")
check("an edit is confirmed", said == f"Updated {OWN}.", said)
want = (NOTEBOOK + "### Game 1: won\n").encode()
check("an edit changes only its text, and keeps LF", own.read_bytes() == want, own.read_bytes())
why = refused(seat.edit_notebook, "Game", "x")
check("text that is there twice is refused", "more than once" in why, why)
seat.edit_notebook("Mulligan more.", "aaa")
why = refused(seat.edit_notebook, "aa", "x")
check("also if the two overlap", "more than once" in why, why)
why = refused(seat.edit_notebook, "not there", "x")
check("missing text is refused", f"Read {OWN} again" in why, why)
why = refused(seat.edit_notebook, "", "x")
check("empty text is refused", "may be empty only" in why, why)
check("refused edits change nothing", own.read_bytes() == want.replace(b"Mulligan more.", b"aaa"))
seat.edit_notebook("- aaa\r\n", "- bbb\r\n")
check(
    "CRLF from a model becomes LF", b"- bbb\n" in own.read_bytes() and b"\r" not in own.read_bytes()
)

errors = []


def add(i):
    mine = SeatTools("t", PILOT, LEAGUE)
    for j in range(10):
        with contextlib.suppress(SeatToolError):
            mine.read_file(OWN)
        if why := refused(mine.edit_notebook, "## Game log\n", f"## Game log\n- {i}.{j}\n"):
            errors.append(why)


threads = [threading.Thread(target=add, args=(i,)) for i in range(8)]
[x.start() for x in threads]
[x.join() for x in threads]
text = own.read_text("utf-8")
kept = sum(f"- {i}.{j}\n" in text for i in range(8) for j in range(10))
check("edits at the same time are all kept", kept == 80 and not errors, (kept, errors[:3]))

code = f"""
import sys
sys.path.insert(0, {str(ROOT / "table")!r})
from pilot_tools import SeatTools
for j in range(10):
    SeatTools("t", {PILOT!r}, {str(LEAGUE)!r}).edit_notebook("## Game log\\n", f"## Game log\\n- {{sys.argv[1]}}/{{j}}\\n")
"""
jobs = [subprocess.Popen([sys.executable, "-c", code, str(i)]) for i in range(4)]
codes = [x.wait() for x in jobs]
text = own.read_text("utf-8")
kept = sum(f"- {i}/{j}\n" in text for i in range(4) for j in range(10))
check("also those of several programs", kept == 40 and codes == [0] * 4, (kept, codes))

pilot_tools.LOCK_SECONDS = 0.2
with pilot_tools._locked(own):
    why = refused(seat.edit_notebook, "- bbb", "- ccc")
check("does not wait forever for the lock", "Try again" in why, why)

elsewhere = TOP / "pilots/a/rog-si.md"
moved = SeatTools("t", PILOT, LEAGUE, notebook_path=elsewhere)
before = own.read_text("utf-8")
check("a moved notebook starts as a copy", moved.read_file("league/" + OWN) == before)
moved.edit_notebook("- bbb", "- only here")
check("a moved notebook is edited", "- only here" in elsewhere.read_text("utf-8"))
check("the first notebook stays as it was", own.read_text("utf-8") == before)
check("the copy is made only once", "- only here" in moved.read_file(OWN))
edited = SeatTools("t", PILOT, LEAGUE, notebook_path=TOP / "pilots/b/x.md")
edited.edit_notebook("- bbb", "- edited first")
check("an edit also makes the copy", "- edited first" in edited.notebook_path.read_text("utf-8"))
check("no other files are left", not list(TOP.rglob("*.tmp")), list(TOP.rglob("*.tmp")))

# --- a brief holds the lasting notebook, so a pilot with a notebook of its own may not read it
BRIEF = f"briefs/{PILOT}.md"
check("with the lasting notebook the brief is listed", BRIEF in seat.list_files())
check("and read", seat.read_file(BRIEF) == (LEAGUE / BRIEF).read_text("utf-8"))
check("with a notebook of its own it is not listed", "briefs/" not in moved.list_files())
check("but the notebook is", OWN in moved.list_files())
for path in (BRIEF, "league/" + BRIEF):
    why = refused(moved.read_file, path)
    check(f"and {path} is refused", "may not read" in why and "lasting notebook" in why, why)
why = refused(moved.dispatch_tool, "read_file", {"path": BRIEF})
check("also to a model", "may not read" in why, why)

# --- the table
server = serve(PretendTable)
port = server.server_port
quick = SeatTools("tok", PILOT, LEAGUE, port=port, wait_ms=1500)
slow = SeatTools("tok", PILOT, LEAGUE, port=port)


def asked(call, *a, **k):
    PretendTable.asked.clear()
    call(*a, **k)
    return PretendTable.asked[0]


got = [asked(quick.wait), asked(quick.act, "1234", ["#5.0", "ok"]), asked(quick.say, "1234", "hi")]
want = [("/tok/wait/?wait_ms=1500", ""), ("/tok/act/1234?wait_ms=1500", "#5.0\nok")]
want += [("/tok/say/1234?wait_ms=1500", "text=hi")]
check("wait, act and say pass on the time to wait", got == want, got)
got = [asked(slow.wait), asked(slow.act, "1", ["ok"]), asked(slow.say, "1", kind="agree")]
want = [("/tok/wait/", ""), ("/tok/act/1", "ok"), ("/tok/say/1", "agree")]
check("the usual time is not passed on", got == want, got)
got = [asked(quick.note, "a\nb"), asked(quick.table), asked(quick.card, "Thassa's Oracle")]
want = [("/tok/note/", "a b"), ("/tok/table/", ""), ("/tok/card/", "Thassa's Oracle")]
check("note, table and card do not wait", got == want, got)
deal = {"kind": "deal", "show": ["Opt", "Sol Ring"], "partners": ["p1", "p2"], "until": 3}
got = asked(slow.say, "1", "No\nattacks.", **deal)[1]
want = "show=Opt\nshow=Sol Ring\ndeal=p1,p2\nuntil=3\ntext=No attacks."
check("say writes a deal as the table reads it", got == want, got)
got = [asked(slow.say, "1", x)[1] for x in ("", "Nothing.", "say nothing", "Nothing yet")]
want = ["nothing"] * 3 + ["text=Nothing yet"]
check("a pilot that says nothing is silent", got == want, got)
PretendTable.asked.clear()
slow.act("1", ["ok"], note="Why\nnot.")
slow.say("1", "hi", note="A bluff.")
slow.act("1", ["ok"], note=" ")
want = [("/tok/note/", "Why not."), ("/tok/act/1", "ok"), ("/tok/note/", "A bluff.")]
want += [("/tok/say/1", "text=hi"), ("/tok/act/1", "ok")]
check("act and say take a note, which comes first", PretendTable.asked == want, PretendTable.asked)
said = next(x["description"] for x in TOOL_SPECS if x["name"] == "act")
ways = ("pass", "resolve", "ignore", "unignore", "yield", "endstep", "nextturn", "hold")
check("act explains what prompts only name", all(x in said for x in ways), said)
PretendTable.replies[:] = ["!! Not used: old code.\n", "!! Nothing was said: no.\nprompt"]
check("an unused answer is an error", refused(slow.act, "1", ["ok"]) == "!! Not used: old code.\n")
check("other complaints of the table are not", slow.say("1", "x").startswith("!! Nothing"))
got = [SeatTools("t", PILOT, LEAGUE, wait_ms=x).wait_ms for x in (1, 700, 10**9)]
check("the time to wait has limits", got == [500, 700, 540_000], got)
got = [SeatTools(x, PILOT, LEAGUE).port for x in ("t", "t-8108")]
os.environ["MTG_PORT"] = "8300"
got += [SeatTools(x, PILOT, LEAGUE).port for x in ("t", "t-8108")]
check("the token tells the port", got == [8099, 8108, 8300, 8108], got)

calls = {
    "wait": {},
    "act": {"code": "1", "answers": ["ok"]},
    "say": {"code": "1", "text": "hi"},
    "note": {"reason": "x"},
    "table": {},
    "card": {"name": "Opt"},
    "concede": {"reason": "x"},
}
for name, arguments in calls.items():
    check(f"dispatch {name}", slow.dispatch_tool(name, arguments) == f"{name} done")
check("dispatch list_files", "BRIEF.md" in slow.dispatch_tool("list_files", {}))
check("dispatch read_file", "BRIEF" in slow.dispatch_tool("read_file", {"path": "BRIEF.md"}))
edit = {"old_text": "- bbb", "new_text": "- ddd"}
check("dispatch edit_notebook", "Updated" in slow.dispatch_tool("edit_notebook", edit))
got = asked(slow.dispatch_tool, "act", {"code": "1", "answers": '["a", "b"]'})[1]
check("a list that a model sent as a string", got == "a\nb", got)
PretendTable.asked.clear()
for name, arguments, part in (
    ("shell", {}, "no tool shell"),
    ("__init__", {}, "no tool __init__"),
    ("act", {"code": "1"}, "answers is missing"),
    ("act", {"code": "1", "answers": "pass"}, "answers must be a list of strings"),
    ("act", {"code": 1234, "answers": ["ok"]}, "code must be string"),
    ("say", {"code": "1", "kind": "shout"}, "kind must be one of talk"),
    ("say", {"code": "1", "until": True}, "until must be integer"),
    ("wait", {"token": "a1"}, "no argument token"),
    ("wait", None, "takes an object"),
):
    why = refused(slow.dispatch_tool, name, arguments)
    check(f"dispatch refuses {name} {arguments}", part in why, why)
check("a refused call never reaches the table", not PretendTable.asked, PretendTable.asked)

# --- replies in parts, for a program that would cut them
LIMIT = 1000
parted = PartedTools(slow, LIMIT)
check("a pilot with parts has one more tool", parted.specs == [*TOOL_SPECS, MORE_SPEC])
check("a short reply stays whole", parted.dispatch_tool("wait", {}) == "wait done")


def read_on(first):
    """The parts of a reply as its pilot gets them, and their text without the notes."""
    got, text = [first], ""
    while note := re.search(
        r'\n?\[Part \d+ of \d+\..*call more with part "([\d-]+)"\.\]$', got[-1]
    ):
        text += got[-1][: note.start()] + "\n" * got[-1][: note.end()].count("\n[Part")
        got.append(parted.dispatch_tool("more", {"part": note[1]}))
    return got, text + got[-1]


lines = "".join(f"{i} é Lim-Dûl's Vault\n" for i in range(300))
for name, long in (("lines", lines), ("no final line break", lines + "Answer code: 1234")):
    PretendTable.replies[:] = [long]
    parts, text = read_on(parted.dispatch_tool("wait", {}))
    check(f"{name}: the parts are the whole reply", text == long, text[-200:])
    sizes = [len(x.encode()) for x in parts]
    check(f"{name}: no part is over the limit", max(sizes) <= LIMIT and len(sizes) > 5, sizes)
check("the answer code comes last, so nobody answers a prompt in part", "Answer code" in parts[-1])
check("and only there", not any("Answer code" in x for x in parts[:-1]))
PretendTable.replies[:] = [lines, lines.upper()]
first = [parted.dispatch_tool("wait", {}) for _ in range(2)]
texts = [read_on(x)[1] for x in first]
check("two long replies at once stay apart", texts == [lines, lines.upper()], first)
for text in ("é" * 999, "x" + "é€😀" * 300, "\n" * 2000, "", "a\n" * 500):
    pieces = split_text(text, 100)
    good = "".join(pieces) == text and all(0 < len(x.encode()) <= 100 for x in pieces if text)
    check(f"split_text loses nothing of {text[:4]!r}...", good, pieces[:3])
PretendTable.replies[:] = ["!! Not used: " + lines]
why = refused(parted.dispatch_tool, "act", {"code": "1", "answers": ["ok"]})
parts, text = read_on(why)
check("a long error comes in parts too", text == "!! Not used: " + lines and len(parts) > 5, why)
why = refused(parted.dispatch_tool, "more", {"part": "99-2"})
check("a part that is not there is refused", "no part 99-2" in why, why)
check("and so is no part", "part is missing" in refused(parted.dispatch_tool, "more", {}))
server.shutdown()
server.server_close()
why = refused(slow.wait)
check("a closed table is an error", "does not answer" in why and "tok" not in why, why)

# --- the schemas
names = ["wait", "act", "say", "note", "table", "card", "concede"]
names += ["list_files", "read_file", "edit_notebook"]
check("the tools", [x["name"] for x in TOOL_SPECS] == names)
check("the schemas are JSON", json.loads(json.dumps(TOOL_SPECS)) == TOOL_SPECS)
for spec in (*TOOL_SPECS, MORE_SPEC):
    schema = spec["input_schema"]
    known = schema["properties"]
    good = schema["type"] == "object" and set(schema["required"]) <= set(known)
    good = good and all(x["type"] in ("string", "integer", "array") for x in known.values())
    good = good and all("items" in x for x in known.values() if x["type"] == "array")
    good = good and all(("default" in v) != (k in schema["required"]) for k, v in known.items())
    good = good and spec["description"] and "token" not in known
    check(f"the schema of {spec['name']}", good, schema)

folder.cleanup()
finish()
