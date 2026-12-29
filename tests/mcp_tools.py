"""mcp_tools.py PORT [CLASSES] : four MCP clients play a short game through mcp_server.py, each with its own server, as the pilots do. No agents are used."""

import os
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import anyio
from drv import *
from mcp import Client, StdioServerParameters

port = int(sys.argv[1])
cls = sys.argv[2] if len(sys.argv) > 2 else CP
L = ["turn=5", "activeplayer=p0", "activephase=MAIN1", "removesummoningsickness=true"]
for i in range(4):
    L += [f"p{i}life=40", f"p{i}battlefield=Island;Island;Island"]
    L += [f"p{i}hand=Rhystic Study;Brainstorm", f"p{i}library=" + ";".join(["Island"] * 20)]
state = f"/tmp/cedh-tests/mcp{port}.state"
open(state, "w").write("\n".join(L) + "\n")
t = T(port, state, cls, opts=["-DmaxTurns=2"])
ok = []
tried = set()
talks = []
ended = set()
NOTE = 'Keep: it\'s "fine" (CC) > $5 `x` #3\nand a second line'
SERVER = StdioServerParameters(
    command="python3",
    args=[ROOT + "/table/mcp_server.py"],
    env={"MTG_PORT": str(port), "PATH": os.environ["PATH"]},
)


def check(n, c, x=""):
    ok.append(bool(c))
    print("ok " if c else "BAD", n, "" if c else str(x)[-1200:], flush=True)


def once(k):
    return k not in tried and not tried.add(k)


def code(r):
    m = re.search(r"Answer code: (\d+)\s*$", r)
    return m and m[1]


async def seat(i):
    async with Client(SERVER) as c:

        async def call(tool, **a):
            r = await c.call_tool(tool, {"token": f"a{i}", **a})
            text = r.content[0].text
            if "does not answer" in text:
                raise ConnectionError(text)
            return text, r.is_error

        if i == 0:
            names = sorted(x.name for x in (await c.list_tools()).tools)
            want = ["act", "card", "concede", "note", "say", "table", "wait"]
            check("the table tools", names == want, names)
            r, _ = await call("card", name="Thassa's Oracle")
            check("card with an apostrophe", "Merfolk" in r and not code(r), r)
            r, _ = await call("wait", token="wrong")
            check("wrong token", "Unknown token" in r, r)
        r, _ = await call("wait")
        if i == 0:
            r2, _ = await call("note", reason=NOTE)
            check("note", "Noted" in r2, r2)
            r2, e = await call("act", code="none", answers=["ok"])
            check("no act without the code of the prompt", e and "Not used" in r2, r2)
        while "GAME OVER" not in r:
            k = code(r)
            if not k:
                r, _ = await call("wait")
                continue
            d = r.split("--- DECISION")[-1]
            if "--- TABLE TALK ---" in r:
                talks.append((i, r))
                vote = {"kind": "refuse", "text": "No deal."}
                r, _ = await call(
                    "say", code=k, **(vote if "say agree" in r else {"kind": "nothing"})
                )
                continue
            m = re.search(r"^  (#\d+\.0)  Cast Rhystic", d, re.MULTILINE)
            if i == 0 and m and once("word"):
                r, _ = await call("say", code=k, text="agree")
            elif i == 0 and m and once("talk"):
                r, _ = await call(
                    "say", code=k, text="Anyone want a draw?", kind="draw", show=["Brainstorm"]
                )
                check("own say returns a prompt with a new code", code(r) not in (None, k), r)
            elif i == 0 and m and once("deal"):
                r, _ = await call(
                    "say", code=k, text="No attacks.", kind="deal", partners=["p2", "p3"], until=3
                )
            elif i == 0 and m and once("double"):
                out = []

                async def go(answers, out=out, k=k):
                    out.append(await call("act", code=k, answers=answers))

                async with anyio.create_task_group() as g:
                    g.start_soon(go, [m[1], "ok"])
                    g.start_soon(go, ["pass"])
                good = [x for x, e in out if not e]
                bad = [x for x, e in out if e]
                check(
                    "of two acts sent together one is used",
                    len(good) == 1 and "Not used" in bad[0],
                    out,
                )
                r = good[0]
            else:
                r, _ = await call(
                    "act", code=k, answers=["pass"] if "You have priority" in d else passive(r)
                )
        ended.add(i)
        check(f"P{i + 1} saw the end without a code", not code(r), r)


async def main():
    with anyio.move_on_after(200):
        async with anyio.create_task_group() as g:
            for i in range(4):
                g.start_soon(seat, i)


anyio.run(main)


class Waits(BaseHTTPRequestHandler):
    """A table where nobody has a decision until a player leaves a note."""

    noted = threading.Event()

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        if "/note/" in self.path:
            self.noted.set()
        in_time = self.noted.wait(20)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"in time" if in_time else b"late")

    def log_message(self, *_):
        pass


async def forty_pilots():
    """The pilots of ten tables share one server. While they wait, the player to act must get through."""
    ThreadingHTTPServer.request_queue_size = 64
    table = ThreadingHTTPServer(("127.0.0.1", 0), Waits)
    threading.Thread(target=table.serve_forever, daemon=True).start()
    server = StdioServerParameters(
        command="python3",
        args=[ROOT + "/table/mcp_server.py"],
        env={"MTG_PORT": str(table.server_port), "PATH": os.environ["PATH"]},
    )
    replies = []
    async with Client(server) as c:

        async def wait(i):
            replies.append((await c.call_tool("wait", {"token": f"a{i}"})).content[0].text)

        async with anyio.create_task_group() as tasks:
            for i in range(40):
                tasks.start_soon(wait, i)
            await anyio.sleep(3)
            await c.call_tool("note", {"token": "a40", "reason": "my move"})
    check("forty waiting pilots do not hold up another", replies == ["in time"] * 40, replies)


anyio.run(forty_pilots)
log = open(t.out + "/transcript.log").read()
check(
    "note is in the log whole",
    "it's" in log and "(CC) > $5 `x` #3 and a second line" in log,
    re.findall("REASON.*", log),
)
heard = {i for i, r in talks if "SHOWS Brainstorm" in r and "Anyone want a draw?" in r}
check("the others heard the talk", heard == {1, 2, 3}, talks)
check(
    "a text that is also a command is only said",
    'RogThras: "agree"' in log,
    re.findall("TALK.*", log),
)
check(
    "a deal is offered with its partners and its last turn",
    'P1 OFFERS P2, P3 A DEAL until the end of turn 3: "No attacks."' in log,
    re.findall("TALK.*", log),
)
check("all four finished", len(ended) == 4, ended)
check("no faults", not re.search("HARNESS|TIMED|ngine error", log))
print("PASS" if all(ok) else "FAIL", flush=True)
t.close()
os._exit(0 if all(ok) else 1)
