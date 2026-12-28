"""A whole game of four pretend models at a pretend table, and pilots that crash or are stopped."""

import asyncio
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pilot_helpers import (
    DECKS,
    KEY,
    NOTEBOOK,
    OUT,
    PILOTS,
    TOKENS,
    GameTable,
    World,
    check,
    clean_environment,
    finish,
    manifest,
    pilot_folders,
    serve,
)

from pilots import runner, table
from pilots.adapters.api.loop import ApiAdapter
from pilots.adapters.api.messages import ModelReply, ToolCall
from pilots.types import Outcome, PilotSpec

clean_environment()
runner.say = table.say = lambda text: None
world = World()


class Brain:
    """A model that plays by the book, and tries to read an opponent's notebook in seat P2."""

    def __init__(self, spec):
        self.spec = spec
        self.step = -1

    def moved(self, message):
        return message

    def complete(self, system_prompt, messages, tools):
        if not tools:
            return self.reply("Summary: I keep my hand.")
        deck = re.search(r"\(file name: ([a-z-]+)\)", messages[0].content)[1]
        own = re.search(r"Your notebook is (\S+)\.", messages[0].content)[1]
        theirs = f"notebooks/pilots/{PILOTS[2]}.md"
        plan = [
            ("list_files", {}),
            ("read_file", {"path": theirs if deck == "rog-si" else "BRIEF.md"}),
            ("read_file", {"path": "rules/LEAGUE.md"}),
            ("wait", {}),
            ("note", {"reason": f"I am {TOKENS[DECKS.index(deck)]}"}),  # must not reach the logs
            None,  # stops too early
            ("act", {"code": "0", "answers": ["keep"]}),
            ("act", {"code": "1", "answers": ["pass"]}),
            ("read_file", {"path": own}),
            ("edit_notebook", {"old_text": "## Game log\n", "new_text": f"## Game log\n{deck}\n"}),
        ]
        self.step += 1
        if self.step >= len(plan):
            return self.reply(f"{deck} is done.")
        if plan[self.step] is None:
            return self.reply("I wait here.")
        return self.reply("", [ToolCall(f"c{self.step}", *plan[self.step])])

    @staticmethod
    def reply(text, calls=()):
        return ModelReply(text, list(calls), 100, 5, 50, "stop")


port = serve(GameTable).server_port
check("a table answers", runner.check_table_ready("127.0.0.1", port))
check("something else is no table", not runner.check_table_ready("127.0.0.1", 1))
before = world.files()
seats = {f"p{i + 1}": PilotSpec("openai", f"model-{i}", wait_ms=1000) for i in range(4)}
seats["p4"].max_context_tokens = 250  # so that P4 has to summarize
scripts = []


def script(root, name, *args):
    """In the place of the container."""
    staged = world.league / "pilot-logs/.pilots-7.json"
    scripts.append((name, args, staged.is_file() and json.loads(staged.read_text("utf-8"))))
    return "result"


table.table_script = script
old = pilot_folders()
game = {"manifest": manifest(port), "league_dir": world.league, "repo_root": world.top}
outcome = asyncio.run(
    runner.run_game(
        **game,
        adapters=lambda kind: ApiAdapter(kind, Brain),
        seat_overrides=seats,
        notebooks="by-pilot",
        log_dir=world.top / "game",
    )
)
got = [(x.seat, x.status, x.final_reply) for x in outcome.results]
want = [(f"P{i + 1}", "ok", f"{deck} is done.") for i, deck in enumerate(DECKS)]
check("four pilots play to the end, at the same time", got == want and outcome.ok, outcome)
for i, deck in enumerate(DECKS):
    mine = world.league / f"notebooks/by-pilot/openai-model-{i}/{PILOTS[i]}.md"
    text = mine.read_text("utf-8") if mine.is_file() else "missing"
    check(f"{deck} has its own notebook", text == NOTEBOOK.format(deck) + deck + "\n", text)
after = {x: x.read_bytes() for x in before}
check("the first notebooks and all other files stay", after == before)
commands = [x[1] for x in GameTable.asked if x[0] == 1]
check("the table saw every command", commands == ["wait", "note", "act", "act"], commands)
check("with the pilot's patience", GameTable.asked[0][3] == "wait_ms=1000", GameTable.asked[0])
trace = [
    json.loads(x) for x in (world.top / "game/P2-rog-si.jsonl").read_text("utf-8").splitlines()
]
got = [x for x in trace if x["event"] == "tool" and x["is_error"]]
good = len(got) == 1 and f"may not read notebooks/pilots/{PILOTS[2]}.md" in got[0]["result"]
check("an opponent's notebook is refused, and the pilot plays on", good, got)
got = [x["reply"] for x in trace if x["event"] == "model"]
check("the log numbers the model's replies", got == list(range(1, 12)), got)
used = [x.usage for x in outcome.results]
check("the usage is added up", (used[0].api_calls, used[0].tool_calls) == (11, 9), used[0])
check("a long game is summarized", used[3].compactions and not used[0].compactions, used)
text = outcome.pilots_file.read_text("utf-8")
about = json.loads(text)
check("pilots.json has the seats", [x["deck"] for x in about["seats"]] == list(DECKS), text)
check("and their pilots", [x["id"] for x in about["seats"]] == [x[:8] for x in PILOTS], text)
check("and who played them", about["seats"][2]["pilot_label"] == "openai:model-2", text)
got = about["seats"][0]["settings"]
good = got["max_replies"] == 800 and got["wait_ms"] == 1000 and "max_budget_usd" not in got
check("and the settings that its kind honors", good, got)
for file in (world.top / "game").iterdir():
    text = file.read_text("utf-8")
    check(f"no secrets in {file.name}", not any(x in text for x in (*TOKENS, OUT, KEY)), text)
name, args, staged = scripts[0]
labels = ",".join(f"openai:model-{i}" for i in range(4))
seen = "/repo/league/pilot-logs/.pilots-7.json"
want = ("--pilots", labels, "--pilots-file", seen, "1", "7", OUT)
check("finish.sh gets the names and the file", (name, args) == ("finish.sh", want), scripts)
check("the file is there for finish.sh", staged == about, staged)
check("and gone afterwards", not list((world.league / "pilot-logs").glob(".pilots-*")))
check("the pilots' folders are gone", pilot_folders() == old, pilot_folders() - old)


class Broken:
    supported_options = frozenset()

    def __init__(self, act):
        self.act = act

    def problems(self, spec):
        return []

    async def run(self, ctx):
        return await self.act(ctx)


async def crash(ctx):
    raise RuntimeError(f"lost {ctx.assignment.token}")


async def sleep(ctx):
    await asyncio.sleep(60)


async def said(ctx):
    return Outcome("error", "half a game", f"gave up with {ctx.assignment.token}")


scripts.clear()
outcome = asyncio.run(
    runner.run_game(
        **game,
        adapters=lambda kind: Broken(crash),
        all_spec="claude",
        log_dir=world.top / "crash",
        finish=False,
    )
)
got = [(x.status, x.error) for x in outcome.results]
check("a crash is a result", got == [("error", "RuntimeError: lost [token]")] * 4, got)
check("and not a success", not outcome.ok and not scripts, scripts)
outcome = asyncio.run(
    runner.run_game(
        **game,
        adapters=lambda kind: Broken(said),
        all_spec="claude:opus",
        log_dir=world.top / "gave-up",
        finish=False,
    )
)
result = outcome.results[2]
got = (result.seat, result.deck, result.kind, result.model, result.pilot_label, result.final_reply)
want = ("P3", "kinnan", "claude", "opus", "claude:opus", "half a game")
check("the runner says who it was", got == want, result)
check("and hides the token in an error", result.error == "gave up with [token]", result.error)


async def stopped():
    """A run that is stopped after a moment, as with Ctrl-C."""
    run = runner.run_game(
        **game,
        adapters=lambda kind: Broken(sleep),
        all_spec="claude",
        notebooks="ephemeral",
        log_dir=world.top / "stopped",
    )
    task = asyncio.create_task(run)
    while not (world.top / "stopped").exists():
        await asyncio.sleep(0.05)
    await asyncio.sleep(0.3)
    task.cancel()
    await asyncio.wait([task])
    return task.cancelled()


check("a run can be stopped", asyncio.run(stopped()) and not scripts)
about = json.loads((world.top / "stopped/pilots.json").read_text("utf-8"))
check("which is on record", {x["status"] for x in about["seats"]} == {"cancelled"}, about)
ephemeral = world.league / "notebooks/ephemeral"
check("and leaves no folders", pilot_folders() == old and not ephemeral.exists())

world.close()
finish()
