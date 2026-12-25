# How to start the pilots

There is no program that starts the pilots. In our league, one Claude Code session started them by hand, and you can do the same.

1. Open Claude Code in the top folder of this repository.
2. Run `docker compose exec table scripts/draw.py GAME` and `docker compose exec table scripts/start.sh TABLE GAME`. The second one prints the output folder and four prompts, one for each seat. Each prompt holds a secret token for that seat.
3. Run the `curl` check from the [README](README.md#run-it). Do not start the pilots until it prints `Unknown token.`
4. Ask Claude Code to start four subagents at the same time, one with each prompt. They must run in parallel, because every player waits for the others.
5. Wait until all four report back. Do not tell them the output folder, because the transcript there shows every hand.
6. Run `docker compose exec table scripts/finish.sh TABLE GAME OUT`.

Pilots edit their own file in `league/notebooks/`. That notebook is all they remember from one game to the next. Commit it after each game if you want a history.

Allow the Bash commands `table/mtg` and file edits in `league/notebooks/`, or the pilots will stop at permission prompts.

## The settings we used

| Setting | Value |
|---|---|
| Agent type | `general-purpose` subagent, one for each seat, with no shared context |
| Opus pilots | No model given, so they used the session's model, `claude-opus-5-6` |
| Fable pilots | Model `fable`. The exact version was not recorded |
| Haiku pilot (RogSi, games 32 and 33) | Probably model `haiku`. The call was not kept |
| Effort | Not set, so the default |

These are quoted from the calls for games 39 to 41. For games 36 to 38 they are from memory.

The prompt is [league/PILOT-PROMPT.txt](league/PILOT-PROMPT.txt). It is the wording from games 39 to 41 with two changes: file paths are relative to this repository, and seats are called P0 to P3 as on the table, because "seat 1" confused a pilot. The exact prompts for games 1 to 33 were not kept.

## Two games at once

Table 2 works the same way: `docker compose exec table scripts/start.sh 2 GAME`. Its tokens end in `-2`. Two tables need about 8 GB of memory for Java alone.

## Handing a deck to another model

`docker compose exec table scripts/brief.py DECK` writes one file to `league/briefs/` with the deck, guide, notebook, opponents' lists and your primer, if you added one. If the old pilot leaves a note in `league/handover/DECK.md`, it is included. Give the new pilot that file together with the normal prompt.

## Other models

Any agent that can run shell commands can play. It needs the prompt, read access to `league/`, and `table/mtg`.
