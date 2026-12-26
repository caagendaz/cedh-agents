"""What several parts of the runner need: messages, keeping secrets out of text, and calls that block."""

import asyncio
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import suppress
from typing import Any

HIDDEN = "[token]"
FROM_ROSTER = "(from the roster)"  # in a dry run, for a value that may hold a key


def say(text: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {text}", file=sys.stderr, flush=True)


def redact(text: str, *secrets: str, mark: str = HIDDEN) -> str:
    """The same text with every secret replaced. An empty secret is none."""
    for secret in filter(None, secrets):
        text = text.replace(secret, mark)
    return text


def columns(rows: list[tuple]) -> Iterator[str]:
    """The lines of a table whose columns are as wide as their longest entry."""
    widths = [max(len(str(x)) for x in column) for column in zip(*rows, strict=True)]
    for row in rows:
        yield "  ".join(str(x).ljust(w) for x, w in zip(row, widths, strict=True)).rstrip()


async def in_thread(call: Callable, *args: Any) -> Any:
    """asyncio.to_thread, but a call that hangs does not keep the program from ending. Table calls take minutes."""
    loop = asyncio.get_running_loop()
    done = loop.create_future()

    def settle(result: Any, error: BaseException | None) -> None:
        if done.done():  # cancelled in the meantime
            return
        if error is None:
            done.set_result(result)
        else:
            done.set_exception(error)

    def run() -> None:
        result, error = None, None
        try:
            result = call(*args)
        except BaseException as e:  # noqa: BLE001 it is raised again in the loop
            error = e
        with suppress(RuntimeError):  # the loop has ended
            loop.call_soon_threadsafe(settle, result, error)

    threading.Thread(target=run, daemon=True).start()
    return await done
