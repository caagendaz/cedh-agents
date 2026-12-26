"""The table as an MCP server: six tools over stdio that do what the mtg command does. The pilots of one Claude Code session share one copy in the container."""

import os
import re
import urllib.parse
import urllib.request
from typing import Annotated, Literal

import anyio
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

mcp = MCPServer("table")
Token = Annotated[str, Field(description="Your secret token, from your first prompt.")]
Code = Annotated[str, Field(description="The answer code at the end of your latest prompt.")]


def post(token: str, command: str, *lines: str, code: str = "") -> str:
    body = "\n".join(" ".join(x.split("\n")) for x in lines).encode()
    # start.sh ends each token with the port of its table
    own = re.search(r"-(\d{4})$", token)
    port = own[1] if own else os.environ.get("MTG_PORT", "8099")
    path = "/".join(urllib.parse.quote(x, safe="") for x in (token, command, code))
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/{path}", body, timeout=590) as r:
            reply = r.read().decode()
    except OSError as e:
        raise ToolError(
            f"The table does not answer: {e}. If wait fails as well, the table is closed: stop and report it."
        )
    if reply.startswith("!! Not used:"):
        raise ToolError(reply)
    return reply


@mcp.tool(structured_output=False)
def wait(token: Token) -> str:
    """Blocks until you have a decision, then returns it. If it returns STILL WAITING, call it again. Other players can take many minutes."""
    return post(token, "wait")


@mcp.tool(structured_output=False)
def act(
    token: Token,
    code: Code,
    answers: Annotated[
        list[str],
        Field(
            description='Answers used one after another, for example ["#54.0", "ok"] to cast a spell and pay automatically.'
        ),
    ],
) -> str:
    """Answers the current decision, then blocks until your next one and returns it."""
    return post(token, "act", *answers, code=code)


@mcp.tool(structured_output=False)
def say(
    token: Token,
    code: Code,
    text: Annotated[
        str,
        Field(
            description="What every player hears. May be empty for agree, refuse, nothing and leave."
        ),
    ] = "",
    kind: Annotated[
        Literal["talk", "draw", "takeback", "deal", "agree", "refuse", "nothing", "leave"],
        Field(
            description="talk = only speak. draw = propose a draw. takeback = ask for the last spell to be taken back. deal = offer a deal, with text as its terms. agree or refuse = answer a proposal. nothing = no reply. leave = stay out of the rest."
        ),
    ] = "talk",
    show: Annotated[
        list[str], Field(description="Names of cards in your hand to show to everyone.")
    ] = (),
    partners: Annotated[
        list[str], Field(description='Only for a deal: who you offer it to, for example ["p1"].')
    ] = (),
    until: Annotated[
        int, Field(description="Only for a deal: the last turn on which it holds.")
    ] = 0,
) -> str:
    """Talks to the whole table, out loud, then blocks until you have to answer again. Prompts write this as: say KIND show="Card Name" "TEXT"."""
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
    return post(token, "say", *words, code=code)


@mcp.tool(structured_output=False)
def note(token: Token, reason: str) -> str:
    """Records why you made a choice. Private: no other player ever sees it."""
    return post(token, "note", reason)


@mcp.tool(structured_output=False)
def table(token: Token) -> str:
    """Returns the whole table again. Works only while it is your decision."""
    return post(token, "table")


@mcp.tool(structured_output=False)
def card(token: Token, name: str) -> str:
    """Returns the rules text of any card."""
    return post(token, "card", name)


async def main():
    # A waiting pilot keeps a thread busy. The default of 40 is too few for ten tables: the player to act could not answer.
    anyio.to_thread.current_default_thread_limiter().total_tokens = 200
    await mcp.run_stdio_async()


if __name__ == "__main__":
    anyio.run(main)
