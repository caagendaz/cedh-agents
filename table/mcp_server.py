"""The table as an MCP server.

With a token and --pilot it serves one seat: tools for the table, the pilot's files and its notebook, and no tool
asks for the token. Without them it serves the table tools, which do what the mtg command does and take the token. The
pilots of one Claude Code session share one such copy in the container."""

import argparse
import functools
import os
from collections.abc import Callable
from pathlib import Path

import anyio
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, TextContent, Tool
from pilot_tools import (
    MAX_WAIT_MS,
    TABLE_SPECS,
    PartedTools,
    SeatToolError,
    SeatTools,
    TableClient,
)

LEAGUE = Path(__file__).resolve().parent.parent / "league"
# Claude Code puts a reply over 50,000 characters into a file that a pilot cannot open, with the answer code in it. With
# 400 creatures a prompt had 103,000. This is the most that it allows.
LONG_REPLIES = {"anthropic/maxResultSizeChars": 500_000}
TOKEN = {"description": "Your secret token, from your first prompt.", "type": "string"}


class ToolServer(MCPServer):
    """Serves tools with the schemas and the checks of pilot_tools.py, so that they are the same for every program."""

    def __init__(self, specs: list[dict], run_tool: Callable[[str, dict], str]):
        super().__init__("table")
        self.specs = specs
        self.run_tool = run_tool

    async def list_tools(self) -> list[Tool]:
        return [Tool(**spec, _meta=LONG_REPLIES) for spec in self.specs]

    async def call_tool(self, name: str, arguments: dict, context=None) -> CallToolResult:
        try:
            # in a thread, because the table can take minutes to answer
            text = await anyio.to_thread.run_sync(self.run_tool, name, arguments)
        except SeatToolError as e:
            raise ToolError(str(e)) from e
        return CallToolResult(content=[TextContent(type="text", text=text)])


def seat_server(seat: SeatTools | PartedTools) -> ToolServer:
    """All the tools, for one seat."""
    return ToolServer(seat.specs, seat.dispatch_tool)


def token_server(client: Callable[[str], TableClient]) -> ToolServer:
    """The table tools, for whoever gives a token. client makes the TableClient of a token."""
    specs = []
    for spec in TABLE_SPECS:
        schema = spec["input_schema"]
        properties = {"token": TOKEN, **schema["properties"]}
        required = ["token", *schema["required"]]
        schema = {"type": "object", "properties": properties, "required": required}
        specs.append({**spec, "input_schema": schema})

    def run_tool(name: str, arguments: dict) -> str:
        arguments = dict(arguments)
        token = arguments.pop("token", None)
        if not isinstance(token, str):
            raise SeatToolError(f"{name} was not run: give your token, from your first prompt.")
        return client(token).dispatch_tool(name, arguments)

    return ToolServer(specs, run_tool)


def options() -> argparse.ArgumentParser:
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument(
        "--token",
        default=os.environ.get("MTG_TOKEN") or None,
        help="serve only the seat of this token. Better set MTG_TOKEN, which other programs cannot read",
    )
    args.add_argument("--pilot", metavar="ID/DECK", help="who plays there, such as pilot-05/kinnan")
    args.add_argument("--league-dir", type=Path, default=LEAGUE)
    args.add_argument(
        "--notebook-path", type=Path, help="the seat's notebook, if not the pilot's lasting one"
    )
    args.add_argument("--host", default="127.0.0.1", help="where the table is")
    args.add_argument(
        "--port", type=int, help="the table's port, if not the end of the token, MTG_PORT or 8099"
    )
    args.add_argument("--wait-ms", type=int, default=MAX_WAIT_MS)
    args.add_argument(
        "--max-reply-bytes",
        type=int,
        help="with --pilot: give longer replies in parts, for a program that would cut them",
    )
    return args


def main() -> None:
    parser = options()
    args = parser.parse_args()
    table = {"host": args.host, "port": args.port, "wait_ms": args.wait_ms}
    if bool(args.token) != bool(args.pilot):
        parser.error("give both a token, in MTG_TOKEN or --token, and --pilot, or neither")
    if args.token:
        try:
            seat = SeatTools(
                args.token, args.pilot, args.league_dir, notebook_path=args.notebook_path, **table
            )
        except SeatToolError as e:
            parser.error(str(e))
        limit = args.max_reply_bytes
        server = seat_server(PartedTools(seat, limit) if limit else seat)
    else:
        server = token_server(functools.partial(TableClient, **table))
    anyio.run(serve, server)


async def serve(server: ToolServer) -> None:
    # A waiting pilot keeps a thread busy. The default of 40 is too few for ten tables: the player to act could not answer.
    anyio.to_thread.current_default_thread_limiter().total_tokens = 200
    await server.run_stdio_async()


if __name__ == "__main__":
    main()
