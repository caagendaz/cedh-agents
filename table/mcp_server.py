"""The table as an MCP server.

With a token and --pilot it serves one seat: nine tools, for the table, the pilot's files and its notebook, and no tool
asks for the token. Without them it serves the six table tools, which do what the mtg command does and take the token: the pilots of one
Claude Code session share one copy."""

import argparse
import functools
import os
from collections.abc import Callable
from pathlib import Path

import anyio
import anyio.to_thread
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, TextContent, Tool
from pilot_tools import MAX_WAIT_MS, TABLE_SPECS, SeatToolError, SeatTools, TableClient

LEAGUE = Path(__file__).resolve().parent.parent / "league"
TOKEN = {"description": "Your secret token, from your first prompt.", "type": "string"}


class ToolServer(MCPServer):
    """Serves tools with the schemas and the checks of pilot_tools.py, so that they are the same for every program."""

    def __init__(self, specs: list[dict], run_tool: Callable[[str, dict], str]):
        super().__init__("table")
        self.specs = specs
        self.run_tool = run_tool

    async def list_tools(self) -> list[Tool]:
        return [Tool(**spec) for spec in self.specs]

    async def call_tool(self, name: str, arguments: dict, context=None) -> CallToolResult:
        try:
            # in a thread, because the table can take minutes to answer
            text = await anyio.to_thread.run_sync(self.run_tool, name, arguments)
        except SeatToolError as e:
            raise ToolError(str(e)) from e
        return CallToolResult(content=[TextContent(type="text", text=text)])


def seat_server(seat: SeatTools) -> ToolServer:
    """All nine tools, for one seat."""
    return ToolServer(seat.specs, seat.dispatch_tool)


def token_server(client: Callable[[str], TableClient]) -> ToolServer:
    """The six table tools, for whoever gives a token. client makes the TableClient of a token."""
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
    args.add_argument("--pilot", help="who sits there, as in league/seating.csv: pilot-05/kinnan")
    args.add_argument("--league-dir", type=Path, default=LEAGUE)
    args.add_argument(
        "--notebook-path", type=Path, help="the seat's notebook, if not the pilot's usual one"
    )
    args.add_argument("--host", default="127.0.0.1", help="where the table is")
    # TableClient finds it out by itself: start.sh ends each token with the port of its table
    args.add_argument("--port", type=int, help="the table's port, if not the one in the token")
    args.add_argument("--wait-ms", type=int, default=MAX_WAIT_MS)
    return args


async def serve(server: ToolServer) -> None:
    # A waiting pilot keeps a thread busy. The default of 40 is too few for ten tables: the player to act could not answer.
    anyio.to_thread.current_default_thread_limiter().total_tokens = 200
    await server.run_stdio_async()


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
        server = seat_server(seat)
    else:
        server = token_server(functools.partial(TableClient, **table))
    anyio.run(serve, server)


if __name__ == "__main__":
    main()
