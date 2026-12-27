#!/usr/bin/env python3
"""pilot_tools_test.py : checks table/pilot_tools.py against a pretend league and a pretend table. Needs no container and no packages."""

import contextlib
import json
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from pilot_helpers import ROOT, PretendTable, check, finish, refusal, serve

sys.path.insert(0, str(ROOT / "table"))
import pilot_tools
from pilot_tools import (
    TOOL_SPECS,
    SeatToolError,
    SeatTools,
    allowed_read_paths,
    is_allowed_read,
    learned_files,
    primer_files,
)

for name in ("MTG_PORT", "http_proxy", "HTTP_PROXY"):
    os.environ.pop(name, None)
refused = refusal(SeatToolError)


folder = tempfile.TemporaryDirectory()
TOP = Path(folder.name).resolve()
NOTEBOOK = "# RogSi\n\n## Lessons\n- Mulligan more.\n\n## Game log\n"
PILOT = "pilot-02/rog-si"
OWN = f"league/notebooks/pilots/{PILOT}.md"
RIVAL = "league/notebooks/pilots/pilot-09/rog-si.md"  # another pilot of the same deck
MINE = [f"decks/{x}/{y}" for x in ("kinnan", "rog-si") for y in ("guide.md", "main.txt")]
MINE += [f"league/briefs/{PILOT}.md", f"league/handover/{PILOT}.md"]
MINE += ["league/notebooks/pilots/pilot-02/matchups.md", OWN]  # the first is what else it learned
MINE += ["rules/BRIEF.md", "rules/LEAGUE.md", "rules/how-to-play-cedh.md"]
NOT_MINE = ["rules/PILOT-PROMPT.txt", "rules/notebook-template.md", "decks/_template/guide.md"]
NOT_MINE += [f"decks/rog-si/{x}" for x in ("cards.md", "lines.txt", "practice.md", "primer.txt")]
NOT_MINE += ["decks/loose.txt", "decks/rog-si/old/main.txt", "examples/setup.toml", "README.md"]
NOT_MINE += [f"league/{x}" for x in ("seating.csv", "results.csv", "pilots.txt", "setups/12.toml")]
NOT_MINE += ["league/briefs/pilot-09/rog-si.md", "league/handover/pilot-09/rog-si.md"]
NOT_MINE += [RIVAL, "league/notebooks/pilots/pilot-01/kinnan.md"]
NOT_MINE += ["league/notebooks/pilots/pilot-09/matchups.md"]
NOT_MINE += [f"league/notebooks/by-pilot/opus/{PILOT}.md", "league/games/game-1/transcript.log"]
LOGS = "league/20261225-2238-3f9a/game-0"
NOT_MINE += [f"{LOGS}/{x}" for x in ("transcript.log", "game.log", "talk.log")]
NOT_MINE += ["league/pilot-logs/0-20261225-223800/P0-kinnan.jsonl"]
for name in MINE + NOT_MINE:
    file = TOP / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(NOTEBOOK if name == OWN else f"text of {name} é\n", "utf-8")
(TOP / "secret.txt").write_text("secret")
SHARED = "gamelogs/leagues/20261225-2238-3f9a/game-0/transcript.log"  # next to league/
(TOP / SHARED).parent.mkdir(parents=True)
(TOP / SHARED).write_text("every hand")
seat = SeatTools("tok", PILOT, TOP, port=1)

# --- which files a pilot may read
check("exactly its own files are allowed", allowed_read_paths(TOP, PILOT) == MINE)

# --- what it has learned: not a file without a lesson, but also a file that it could not open, so that one can say so
MORE = TOP / "league/notebooks/pilots/pilot-02"
TEMPLATE = TOP / "rules/notebook-template.md"
template = TEMPLATE.read_text("utf-8")
TEMPLATE.write_text("# {PILOT}\n", "utf-8")
(MORE / "empty.md").write_text(" \n", "utf-8")
(MORE / "new.md").write_text("# pilot-02/new\r\n", "utf-8", newline="")
(MORE / "my notes.md").write_text("a lesson", "utf-8")
want = [f"league/notebooks/pilots/pilot-02/{x}.md" for x in ("matchups", "my notes")]
want += [OWN, f"league/handover/{PILOT}.md"]
got = learned_files(TOP, PILOT)
check("what it has learned", sorted(got) == sorted(want), got)
got = allowed_read_paths(TOP, PILOT)
check("lists no blank file and none that it cannot open", got == MINE, got)
for name in ("empty", "new", "my notes"):
    (MORE / f"{name}.md").unlink()
TEMPLATE.write_text(template, "utf-8")
for name in MINE:
    check(f"reads {name}", seat.read_file(name) == (TOP / name).read_text("utf-8"))
TRICKS = ["secret.txt", "../secret.txt", "league/../secret.txt", f"decks/../{RIVAL}", "", "."]
TRICKS += ["decks", "decks/rog-si", "league", f"decks/kinnan/../../{RIVAL}", f"./{RIVAL}"]
TRICKS += ["decks/../main.txt", "decks/../rules/BRIEF.md", "decks//main.txt", "./rules/BRIEF.md"]
TRICKS += ["decks\\..\\league\\seating.csv", "decks/rog-si\\..\\..\\league\\seating.csv"]
TRICKS += [
    str(TOP / "secret.txt"),
    str(TOP / "rules/BRIEF.md"),
    "/etc/passwd",
    "C:/Windows/win.ini",
]
TRICKS += ["league/rules/BRIEF.md", "decks/rog-si/main.txt/../../../league/seating.csv"]
TRICKS += ["decks/rog-si/main\0.txt", "decks/a\0/main.txt", "rules/BRIEF.md\n", "BRIEF.md"]
TRICKS += [SHARED, f"../{SHARED}", f"league/../{SHARED}", str(TOP / SHARED)]
for path in NOT_MINE + TRICKS:
    check(f"refuses {path!r}", "may not read" in refused(seat.read_file, path), path)
check(
    "says that a file is missing",
    "does not exist" in refused(seat.read_file, "decks/none/main.txt"),
)

try:
    with tempfile.NamedTemporaryFile(delete=False) as beyond:
        beyond.write(b"secret")
    for name, target in (("outside", Path(beyond.name)), ("inside", TOP / RIVAL)):
        (TOP / "decks" / name).mkdir()
        (TOP / f"decks/{name}/main.txt").symlink_to(target)
except OSError:  # Windows lets only administrators and developers make links
    print("--  links are not checked: this user may not make them")
else:
    for name in ("outside", "inside"):
        path = f"decks/{name}/main.txt"
        check(
            f"refuses a link {name} the top folder", "may not read" in refused(seat.read_file, path)
        )
        check(f"does not list a link {name} the top folder", path not in seat.list_files())
        (TOP / path).unlink()
    os.unlink(beyond.name)
for name in ("outside", "inside"):
    with contextlib.suppress(FileNotFoundError):
        (TOP / "decks" / name).rmdir()

# The hook of the pilot agent takes the list from pilot_tools.py.
with tempfile.TemporaryDirectory() as session:
    transcript = Path(session, "agent-a1.jsonl")
    entry = {
        "type": "user",
        "message": {"role": "user", "content": f"Your notebook is {OWN}."},
    }
    transcript.write_text(json.dumps(entry) + "\n", "utf-8")
    for path in MINE + NOT_MINE:
        call = {"transcript_path": str(transcript), "agent_id": "a1", "tool_name": "Read"}
        call["tool_input"] = {"file_path": str(ROOT / path)}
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
check("and which guide", "decks/kinnan/guide.md" in rivals and "decks/rog-si/" not in rivals, files)
check("says which deck is its own", "Your 100 cards:\n  decks/rog-si/main.txt\n" in files, files)
(TOP / OWN).unlink()
check("always lists the notebook", OWN in seat.list_files())
why = refused(seat.read_file, OWN)
check("a missing notebook is empty", not why and seat.read_file(OWN) == "", why)
nowhere = TOP / "pilots/none/rog-si.md"
empty = SeatTools("t", PILOT, TOP, notebook_path=nowhere)
check("also one that was moved", empty.read_file(OWN) == "")
check("reading it does not make it", not nowhere.exists())
seat.edit_notebook("", NOTEBOOK)
check("starts a missing notebook", seat.read_file(OWN) == NOTEBOOK)

why = refused(SeatTools, "t", "pilot-02/no-such", TOP)
check("needs a deck that exists", "no deck no-such" in why, why)
for pilot in ("rog-si", "pilot-02", "pilot-02/../kinnan", "pilot-.*/rog-si", "opus/rog-si", ""):
    why = refused(SeatTools, "t", pilot, TOP)
    check(f"{pilot!r} is not a pilot", "is not a pilot" in why, why)

# --- the notebook
own = TOP / OWN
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
    mine = SeatTools("t", PILOT, TOP)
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
    SeatTools("t", {PILOT!r}, {str(TOP)!r}).edit_notebook("## Game log\\n", f"## Game log\\n- {{sys.argv[1]}}/{{j}}\\n")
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
moved = SeatTools("t", PILOT, TOP, notebook_path=elsewhere)
before = own.read_text("utf-8")
check("a moved notebook starts as a copy", moved.read_file(OWN) == before)
moved.edit_notebook("- bbb", "- only here")
check("a moved notebook is edited", "- only here" in elsewhere.read_text("utf-8"))
check("the first notebook stays as it was", own.read_text("utf-8") == before)
check("the copy is made only once", "- only here" in moved.read_file(OWN))
edited = SeatTools("t", PILOT, TOP, notebook_path=TOP / "pilots/b/x.md")
edited.edit_notebook("- bbb", "- edited first")
check("an edit also makes the copy", "- edited first" in edited.notebook_path.read_text("utf-8"))
check("no other files are left", not list(TOP.rglob("*.tmp")), list(TOP.rglob("*.tmp")))

# --- a brief holds the lasting notebook, so a pilot with a notebook of its own may not read it
BRIEF = f"league/briefs/{PILOT}.md"
check("with the lasting notebook the brief is listed", BRIEF in seat.list_files())
check("and read", seat.read_file(BRIEF) == (TOP / BRIEF).read_text("utf-8"))
check("with a notebook of its own it is not listed", "league/briefs/" not in moved.list_files())
check("but the notebook is", OWN in moved.list_files())
why = refused(moved.read_file, BRIEF)
check("and it is refused", "may not read" in why and "lasting notebook" in why, why)
why = refused(moved.dispatch_tool, "read_file", {"path": BRIEF})
check("also to a model", "may not read" in why, why)

# --- the table
server = serve(PretendTable)
port = server.server_port
quick = SeatTools("tok", PILOT, TOP, port=port, wait_ms=1500)
slow = SeatTools("tok", PILOT, TOP, port=port)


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
PretendTable.replies[:] = ["!! Not used: old code.\n", "!! Nothing was said: no.\nprompt"]
check("an unused answer is an error", refused(slow.act, "1", ["ok"]) == "!! Not used: old code.\n")
check("other complaints of the table are not", slow.say("1", "x").startswith("!! Nothing"))
got = [SeatTools("t", PILOT, TOP, wait_ms=x).wait_ms for x in (1, 700, 10**9)]
check("the time to wait has limits", got == [500, 700, 540_000], got)
got = [SeatTools(x, PILOT, TOP).port for x in ("t", "t-8108")]
os.environ["MTG_PORT"] = "8300"
got += [SeatTools(x, PILOT, TOP).port for x in ("t", "t-8108")]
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
check("dispatch read_file", "BRIEF" in slow.dispatch_tool("read_file", {"path": "rules/BRIEF.md"}))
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
server.shutdown()
server.server_close()
why = refused(slow.wait)
check("a closed table is an error", "does not answer" in why and "tok" not in why, why)

# --- what a pilot reads about its deck
deck = PILOT.split("/")[1]
for name, text in (("1", "first"), ("2", "second"), ("10", "last")):
    part = TOP / f"league/primers/{deck}/{name}.txt"
    part.parent.mkdir(parents=True, exist_ok=True)
    part.write_text(text, encoding="utf-8")
primer = [f"league/primers/{deck}/{x}.txt" for x in (1, 2, 10)]
guides = [f"decks/{deck}/guide.md", "rules/how-to-play-cedh.md"]
check("the parts of a primer in order", primer_files(TOP, deck) == primer)
for reads, sees in (("guides", (True, False)), ("primer", (False, True)), ("both", (True, True))):
    mine = SeatTools("t", PILOT, TOP, reads=reads)
    listed = mine.list_files()
    for files, seen in zip((guides, primer), sees, strict=True):
        for path in files:
            check(f"{reads}: {path} is listed: {seen}", (f"  {path}\n" in listed) == seen, listed)
            if not seen:
                why = refused(mine.read_file, path)
                check(f"{reads}: {path} is refused", "may not read" in why, why)
            elif path in primer:
                check(f"{reads}: {path} can be read", mine.read_file(path))
    why = refused(mine.read_file, "league/primers/other/1.txt")
    check(f"{reads}: no primer of another deck", "may not read" in why, why)
    others = [x for x in allowed_read_paths(TOP, PILOT, reads) if x.endswith("guide.md")]
    check(f"{reads}: guides of the other decks", bool(others) == sees[0], others)

# --- the schemas
names = ["wait", "act", "say", "note", "table", "card", "concede"]
names += ["list_files", "read_file", "edit_notebook"]
check("the tools", [x["name"] for x in TOOL_SPECS] == names)
check("the schemas are JSON", json.loads(json.dumps(TOOL_SPECS)) == TOOL_SPECS)
for spec in TOOL_SPECS:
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
