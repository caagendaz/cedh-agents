# How to start the pilots

There is no program that starts the pilots. In our league, one Claude Code session started them by hand, and you can do the same.

1. Open Claude Code in the top folder of this repository, and accept when it asks whether you trust the folder. Trust in a parent folder does not count. Without it, Claude Code leaves out the pilots' table tools and the hook that guards the files, and says so only in its debug log. A session that never shows the question, such as `claude -p` or another app, needs the same: run `claude` in this folder once and accept.
2. Run `docker compose exec table scripts/draw.py GAME` and `docker compose exec table scripts/start.sh TABLE GAME`. The second one prints the output folder and four prompts, one for each seat. Each prompt holds a secret token for that seat.
3. Run the `curl` check from the [README](README.md#run-it). Do not start the pilots until it prints `Unknown token.`
4. Before the first game on a machine, have one `pilot` subagent list its tools and stop. It must name `wait`, `act`, `say`, `note`, `table` and `card`. Pilots without them read all their files before they find out, which wastes tokens.
5. Ask Claude Code to start four `pilot` subagents at the same time, one with each prompt. They must run in parallel, because every player waits for the others.
6. Wait until all four report back. Do not tell them the output folder, because the transcript there shows every hand.
7. Run `docker compose exec table scripts/finish.sh TABLE GAME OUT`.

If the pilots cannot play, run `docker compose restart table`. That closes all tables without a result. Then start again from `start.sh`. A closed table cannot be reopened, so any restart of the container ends the games in it. Their logs stay in the output folders.

Pilots edit their own file in `league/notebooks/`. That notebook is all they remember from one game to the next. Commit it after each game if you want a history.

## The pilot agent

[.claude/agents/pilot.md](.claude/agents/pilot.md) defines the `pilot` agent. It has the six table tools, Read and Edit, and no shell, so it cannot reach the container or the live transcript. A hook, [.claude/hooks/pilot_files.py](.claude/hooks/pilot_files.py), refuses every Read of a file that LEAGUE.md does not list for the pilot's deck, such as an opponent's guide, and every Edit outside its own notebook. It takes the deck from the pilot's first prompt, so use the prompt as `start.sh` prints it. It needs `python3` on your machine and Claude Code 2.1.295 or later. If it fails, the call is refused. [.claude/settings.json](.claude/settings.json) allows the table tools and edits in `league/notebooks/`, so that pilots do not stop at permission prompts. It also turns off Claude Code's advisor, because a pilot could otherwise ask a stronger model how to play. That applies to every Claude Code session in this folder.

Each pilot starts its own copy of [table/mcp_server.py](table/mcp_server.py) in the container. The table ends each decision it sends with a code that the answer must quote. A model can send several calls at once, and the code stops it from answering a prompt it has not read.

## The settings we used

These games were played with the `table/mtg` shell command, before the `pilot` agent and its tools existed.

| Setting | Value |
|---|---|
| Agent type | `general-purpose` subagent, one for each seat, with no shared context |
| Opus pilots | No model given, so they used the session's model, `claude-opus-5-6` |
| Fable pilots | Model `fable`. The exact version was not recorded |
| Haiku pilot (RogSi, games 32 and 33) | Probably model `haiku`. The call was not kept |
| Effort | Not set, so the default |

These are quoted from the calls for games 39 to 41. For games 36 to 38 they are from memory.

The prompt is [league/PILOT-PROMPT.txt](league/PILOT-PROMPT.txt). It is the wording from games 39 to 41 with three changes: pilots use the table tools in place of the shell command, file paths are relative to this repository, and seats are called P0 to P3 as on the table, because "seat 1" confused a pilot. The exact prompts for games 1 to 33 were not kept.

## Two games at once

Table 2 works the same way: `docker compose exec table scripts/start.sh 2 GAME`. Its tokens end in `-2`. Two tables need about 8 GB of memory for Java alone.

## Handing a deck to another model

`docker compose exec table scripts/brief.py DECK` writes one file to `league/briefs/` with the deck, guide, notebook, opponents' lists and your primer, if you added one. If the old pilot leaves a note in `league/handover/DECK.md`, it is included. Give the new pilot that file together with the normal prompt.

## Other models

Any agent that supports MCP or can run shell commands can play. The hook does not cover other agents, so there the rule about files rests on trust. It needs the prompt, read access to `league/`, and one of these:

- the MCP server, started over stdio with `docker compose exec -T table python3 table/mcp_server.py` from this folder. One call can block for 9 minutes, so set the tool timeout to at least 10.
- the shell command `table/mtg`. The brief explains how to use it.
