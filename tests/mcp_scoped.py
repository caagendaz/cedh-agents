"""mcp_scoped.py PORT [CLASSES] : a table that answers STILL WAITING early when asked to, and mcp_server.py for one seat, with its files and its notebook. No agents are used."""

import os
import re
import shutil
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

import anyio
from drv import *
from mcp import Client, StdioServerParameters

sys.path.insert(0, ROOT + "/table")
from pilot_tools import MORE_SPEC, TOOL_SPECS, TableClient

port = int(sys.argv[1])
cls = sys.argv[2] if len(sys.argv) > 2 else CP
L = ["turn=5", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]
for i in range(4):
    L += [f"p{i}life=40", f"p{i}battlefield=Island;Island;Island"]
    L += [f"p{i}library=" + ";".join(["Island"] * 20)]
L += [f"p{i}hand=" for i in (1, 2, 3)]
L += ["p0hand=Brainstorm"]  # without a card to play, the table would not ask P0 before turn 3
state = f"/tmp/cedh-tests/scoped{port}.state"
open(state, "w").write("\n".join(L) + "\n")
t = T(port, state, cls, opts=["-DmaxTurns=2"], quiet=True)
ok = []

# The test image has only the decks, so the other files are made here.
folder = Path(tempfile.mkdtemp(prefix="cedh-scoped-"))
league = folder / "league"
shutil.copytree(ROOT + "/league/decks", league / "decks")
PILOT, RIVAL = "pilot-03/rog-thras", "notebooks/pilots/pilot-04/rog-thras.md"
MINE = f"notebooks/pilots/{PILOT}.md"
for name in ("BRIEF.md", "guides/rog-thras.md", "guides/yuriko.md", MINE, RIVAL):
    (league / name).parent.mkdir(parents=True, exist_ok=True)
    (league / name).write_text(f"text of {name}\n")
notebook = folder / "notebooks/rog-thras.md"
# The token is in the environment, as scripts/play.py gives it, and not in the command line.
SERVER = StdioServerParameters(
    command="python3",
    args=[ROOT + "/table/mcp_server.py", "--pilot", PILOT]
    + ["--league-dir", str(league), "--notebook-path", str(notebook)]
    + ["--port", str(port), "--wait-ms", "1000"],
    env={"MTG_TOKEN": "a0", "PATH": os.environ["PATH"]},
)
# By hand, the token may also be an option.
BY_HAND = StdioServerParameters(
    command="python3",
    args=[*SERVER.args, "--token", "a0"],
    env={"PATH": os.environ["PATH"]},
)
# As for a program that cuts long replies.
IN_PARTS = StdioServerParameters(
    command="python3", args=[*SERVER.args, "--max-reply-bytes", "1000"], env=SERVER.env
)


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-1200:], flush=True)


def timed(call):
    since = time.time()
    r = call()
    return r, time.time() - since


def code(r):
    return re.search(r"Answer code: (\d+)\s*$", r)[1]


def seat(i):
    r = t.wait(i)
    while r and "GAME OVER" not in r:
        r = t.act(i, *passive(r)) if "Answer code:" in r else t.wait(i)


for i in (1, 2, 3):
    threading.Thread(target=seat, args=(i,), daemon=True).start()
r = t.wait(0)
while "You have priority" not in r:
    r = t.act(0, *passive(r))

# P0 has to answer now, so nobody else has anything to do.
r, s = timed(TableClient("a1", port=port, wait_ms=1000).wait)
check("wait comes back after the time it was given", "STILL WAITING" in r and 0.9 < s < 10, (s, r))
url = f"http://127.0.0.1:{port}/a1/wait?wait_ms=1"
r, s = timed(lambda: urllib.request.urlopen(url, b"").read().decode())
check("but not before half a second", "STILL WAITING" in r and 0.4 < s < 10, (s, r))


async def main():
    async with Client(SERVER) as c:

        async def call(tool, **a):
            r = await c.call_tool(tool, a)
            return r.content[0].text, r.is_error

        tools = (await c.list_tools()).tools
        names = sorted(x.name for x in tools)
        want = ["act", "card", "concede", "edit_notebook", "list_files", "note"]
        want += ["read_file", "say", "table", "wait"]
        check("the tools", names == want, names)
        long = [(x.meta or {}).get("anthropic/maxResultSizeChars") for x in tools]
        check("Claude Code shows a pilot long prompts too", long == [500_000] * len(tools), long)
        asks = [x.name for x in tools if "token" in x.input_schema["properties"]]
        check("no tool asks for a token", not asks, asks)

        r, e = await call("list_files")
        good = all(x in r for x in ("guides/rog-thras.md", "decks/yuriko.txt", MINE))
        check("lists its own files", good and RIVAL not in r, r)
        r, e = await call("read_file", path="league/guides/rog-thras.md")
        check("reads its own guide", not e and r == "text of guides/rog-thras.md\n", r)
        r, e = await call("read_file", path="decks/yuriko.txt")
        check("reads an opponent's decklist", not e and "[Commander]" in r, r)
        r, e = await call("read_file", path="guides/yuriko.md")
        check("reads an opponent's guide", not e and r == "text of guides/yuriko.md\n", r)
        for path in (RIVAL, f"decks/../{RIVAL}", str(league / "BRIEF.md")):
            r, e = await call("read_file", path=path)
            check(f"may not read {path}", e and "may not read" in r, r)
        text = f"text of {MINE}"
        r, e = await call("edit_notebook", old_text=text, new_text="A lesson.")
        check("edits its notebook", not e and notebook.read_text() == "A lesson.\n", r)
        first = (league / MINE).read_text()
        check("the notebook in league/ stays as it was", first == text + "\n", first)

        r, e = await call("wait")
        check("wait returns the prompt of its seat", not e and "You have priority" in r, r)
        r2, e = await call("table")
        check("table", not e and "Island" in r2, r2)
        r2, e = await call("card", name="Thassa's Oracle")
        check("card", not e and "Merfolk" in r2, r2)
        r2, e = await call("note", reason="nothing to do")
        check("note", not e and "Noted" in r2, r2)
        r2, e = await call("act", code="none", answers=["pass"])
        check("no act without the code of the prompt", e and "Not used" in r2, r2)
        since = time.time()
        r, e = await call("say", code=code(r), text="Hello.")
        check("say comes back in time", not e and time.time() - since < 10, r)
        while "Answer code:" not in r:
            r, e = await call("wait")
        if "--- TABLE TALK ---" in r:
            r, e = await call("say", code=code(r), kind="nothing")
        while "Answer code:" not in r:
            r, e = await call("wait")
        since = time.time()
        r, e = await call("act", code=code(r), answers=["pass"])
        check("act comes back in time", not e and time.time() - since < 10, r)


async def by_hand():
    async with Client(BY_HAND) as c:
        names = [x.name for x in (await c.list_tools()).tools]
        check(
            "--token also serves one seat",
            "read_file" in names and len(names) == len(TOOL_SPECS),
            names,
        )


async def in_parts():
    async with Client(IN_PARTS) as c:
        names = [x.name for x in (await c.list_tools()).tools]
        check(
            "--max-reply-bytes adds one tool",
            names == [x["name"] for x in (*TOOL_SPECS, MORE_SPEC)],
            names,
        )
        r = await c.call_tool("read_file", {"path": "decks/yuriko.txt"})
        got = [r.content[0].text]
        while note := re.search(r'\[Part .* part "([\d-]+)"\.\]$', got[-1]):
            got[-1] = got[-1][: note.start()]
            r = await c.call_tool("more", {"part": note[1]})
            got.append(r.content[0].text)
        whole = (league / "decks/yuriko.txt").read_text()
        check(
            "a long file comes in parts, and is whole", len(got) > 1 and "".join(got) == whole, got
        )


async def limited():
    with anyio.fail_after(120):
        await by_hand()
        await in_parts()
        await main()


anyio.run(limited)
log = open(t.out + "/transcript.log").read()
check("P0 said it", '"Hello."' in log, re.findall("TALK.*", log))
check("no faults", not re.search("HARNESS|TIMED|ngine error", log))
print("PASS" if all(ok) else "FAIL", flush=True)
t.close()
os._exit(0 if all(ok) else 1)
