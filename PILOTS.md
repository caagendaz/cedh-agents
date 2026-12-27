# How to start the pilots

`scripts/play.py` starts them for you, with any mix of models, and `scripts/tournament.py` plays [a whole tournament](#a-tournament) with them. In Claude Code, the [`game-orchestrator` agent](#with-the-game-orchestrator-agent) plays a game that you set up exactly. In our league, one Claude Code session started them by hand, and you can [do the same](#by-hand-from-claude-code).

## With play.py

`python3 scripts/play.py --draw --all SPEC` plays the next game from the draw to the saved result. It runs on your machine, needs Python 3.11 or later, and also runs on Windows itself, without WSL. A SPEC is a kind of pilot, `KIND:MODEL`, or the name of a profile in a roster:

| Kind | What plays | It needs |
|---|---|---|
| `claude`, `codex`, `gemini`, `agy`, `opencode` | That coding agent, with the table's tools and none of its own. `agy` is Google Antigravity CLI | The program, logged in |
| `cmd` | Any other agent that can use an MCP server, started with the `command` in the roster | You check that it has no other tools. A `model` or `effort` needs `{model}` or `{effort}` in the `command` or `extra_args` |
| `anthropic`, `openai`, `openrouter`, `gemini-api` | A model behind that API | `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, or `GEMINI_API_KEY` |
| `ollama`, `openai-compat` | A local or other server with Chat Completions | For `openai-compat`, a `base_url` |

- **Who plays:** `--all SPEC` for every seat, `--seat p0=SPEC` for one, or `--roster FILE`. Copy [pilots.example.toml](pilots.example.toml) to `pilots.toml` for a roster. It gives a pilot to each seat, or with `--by-deck` to each deck. `--seat` comes before `--all`, and `--all` before the roster. `play.py` does not read the models in [league/pilots.txt](#who-the-pilots-are), so name the same ones here if each pilot of your league is to keep its model.
- **Settings:** a pilot takes only those that its kind honors. `play.py` refuses any other setting that you give a pilot, such as `effort` for `gemini` or `temperature` for `claude`, and ignores it where it comes from `[defaults]`. `max_budget_usd` is the exception: only `claude` and `openrouter` can hold a pilot to a budget, so it is refused for every other kind, wherever it comes from.
- **Look first:** `--dry-run` shows what would start for a game that is drawn, and names missing programs and keys. It does not show the `command`, `extra_args` or `env` of a roster, which may hold secrets. `play.py` checks every pilot that could play before it draws the decks or opens a table.
- **Notebooks:** `--notebooks shared` is the lasting notebook of each [pilot of the league](#who-the-pilots-are), whatever model plays for it. `by-pilot` gives every model its own copy of that in `league/notebooks/by-pilot/`, so that no model learns from the games of another. `ephemeral` is a copy that is gone after the game, to compare models under the same conditions.
- **Several games at once:** draw them together with `draw.py`, then run one `play.py GAME --table N` for each, without `--draw`. The tables are 1 to 10.
- **A table that is open already:** save the output of `start.sh --json` in a file, and give it as `--manifest FILE`. `--no-finish` leaves the table open and does not run `finish.sh`.
- **If a run fails or you stop it** after it has opened a table, the table stays open. `play.py` saves what `start.sh` printed in a temporary file that only you can read, and prints where it is, the output folder, and the commands to go on or to save the result. The file holds the seats' tokens, so delete it after the game. Ctrl-C while `start.sh` or `finish.sh` runs waits for the script to end. A second Ctrl-C does not wait.
- **Results:** `finish.sh` adds the names of the pilots to `league/pilot_results.csv` and keeps `pilots.json` with the logs: who played, how long, and the tokens. What each pilot did is in `league/pilot-logs/`.
- **`--mcp-mode local`** runs the agents' MCP server with this machine's Python instead of in the container. That Python needs the package `mcp`. Models behind an API need no MCP server.

Claude Code 2.1.358, OpenCode 1.19.6 and Gemini CLI 0.74.1 were tried with a pretend table and a pretend model, and were offered only the tools of the table. Gemini CLI refused calls of `read_file` and `run_shell_command` as not found. The API kinds are checked the same way. Antigravity CLI 1.6.4 has played at a real table with Gemini Helium, and when asked, it named no tool of its own but `update_steps` and `manage_task`, which only keep its plan. `codex` is set up from its documentation and flags, and still awaits such a try: once the program is installed and signed in, look at a `--dry-run` and watch the logs of its first game.

Each coding agent is shut in differently. Seat tokens reach the MCP server in the environment variable `MTG_TOKEN`, never on a command line.

- `gemini` gets an allowlist, `tools.core`, that names only the table's tools, so it has no built-in ones.
- `agy` is allowed the table's tools and denied commands, files and web pages. Its permissions cannot refuse its web search or its subagents, so `play.py` starts it as an agent of its own, `pilot`, which lists none of them. MCP servers and plugins that you set up for all of `agy` still load. A run without a person cannot approve them, but look at your own `agy` settings for any that you have allowed for good. Sign in before the game: an `agy` that is not signed in opens a browser and waits. Its prompt goes in as one event of `stream-json` input, because `--print` would put it on the command line. The `init` event in a seat's `.stdout.log` lists every tool that `agy` has, also those that the pilot does not get. After a new version of `agy`, see what a pilot calls in the `step_update` events of that log in `league/pilot-logs/`: only tools of the table, whose names begin with `mcp_table_`.

Most of these programs cut the middle out of a long reply of a tool, and the pilot then plays without the rules or the cards that were there. So `codex` and `opencode` get a higher limit, and `agy`, `gemini` and `cmd` pilots get a long reply in parts, with one more tool, `more`, to read on. For `agy` and `cmd` a part has at most 10,000 bytes, because `agy` cuts everything over 10,240. A `cmd` pilot's program must therefore allow the tool `more` too. After a new version of one of these programs, search its logs in `league/pilot-logs/` for "truncated".

Models behind an API have no agent that keeps the conversation short, so `play.py` does it: at 72% of `max_context_tokens`, the model summarizes the older part of its game. `compact_threshold` changes that share. Set this limit for models with less than 128,000 tokens. Ollama cuts longer prompts without a word unless you start it with a higher `OLLAMA_CONTEXT_LENGTH`.

Some of OpenAI's newest models take tools only through its Responses API, which the `openai` kind does not speak. Play those with `codex`.

If a pilot stops before GAME OVER, the others wait for it until time is called, and there is no result until then. `docker compose restart table` closes the table without one.

### What a game costs

A pilot's model reads the whole game again before each answer, so a game costs about its length times the number of answers. Nearly all of that comes from the cache of the provider, which is much cheaper.

- **A shorter memory:** give a `claude` profile a `max_context_tokens` of its own, at least 100000. Claude Code then summarizes the game about 33,000 tokens before that limit, and the pilot plays on from the summary. The brief, the league's rules, the general guide, and the pilot's own guide and list stay, because such a pilot has them in its system prompt. The summaries are in the seat's `.compactions.jsonl` in `league/pilot-logs/`, and `pilots.json` counts them. A `claude` pilot ignores a smaller limit from `[defaults]`, and has no `compact_threshold`.
- **The same for `agy`:** its `max_context_tokens` is at least 50000, and `agy` summarizes the game right at that limit. The same files stay. `pilots.json` counts the summaries. The text of one is in `~/.gemini/antigravity-cli/brain/`, in the folder of the `conversation_id` that the seat's `.stdout.log` names. This uses the environment variable `AGY_CLI_AUTO_COMPACT_OVERRIDE`, which only the changelog of `agy` describes, so look for summaries in `pilots.json` after a new version.
- **When it pays:** always for Haiku, whose price is five times as high for each prompt over 100,000 tokens. For Opus and Sonnet, 130000 saves about a fifth of what our league's games would cost, by a simulation of its 78 Claude seats, but a summary can lose a detail that matters. In two test games, 27 summaries by Haiku kept every card in hand and 489 of 500 on the boards. Compare them with the logs after the first games of a dearer model too. For Fable it saves almost nothing, because most of its cost is new text and its own answers.
- **The cache:** Claude's cache forgets a game after 5 minutes. So `claude` and `anthropic` pilots wait for the table for 4 minutes at a time and then ask again. `wait_ms` changes that.

These settings count for the pilots of `play.py` and `tournament.py`, not for `pilot` subagents.

## A tournament

`scripts/tournament.py` plays a tournament with the pilots of `play.py`, so the entrants can be any mix of them. No model organizes it. A file fixes every pod, seat and shuffle, and `league/results.csv` gives the standings. Its games are games of the league: they have numbers, their rows and logs are where those of any game are, and you [share](README.md#share-the-games-of-a-league) them the same way.

1. Copy [league/tournaments/example.toml](league/tournaments/example.toml) to `league/tournaments/NAME.toml`, and fill in the seed, the rounds, the cut and the entrants. An entrant is a pilot ID, a deck and who plays for it.
2. `python3 scripts/tournament.py NAME` shows the pods of every round with the numbers of their games. Nothing is played yet. The games are numbered from 0, round by round and then the elimination. If the league has other games, set `first_game` in the file to a number after them. From its first game until it has a winner, a tournament reserves every number that its games may still get, so `draw.py` passes over them and `game_setup.py` refuses them.
3. `python3 scripts/tournament.py NAME --play` plays the next round, all its games at once, each at a table of its own. Add `--to-the-end` to go on round after round, `--roster pilots.toml` if entrants name profiles, and `--tables 1-4` to use fewer than ten tables.
4. Run it again for the next round. A game without a result is played again, and nothing else is.

The rules follow the [tournament rules of TopDeck.gg](https://topdeck.gg/mtr-ipg-addendum), except where this list says so:

- **Rounds.** The pods are fixed before the first game, so that every two entrants meet equally often. With 16 entrants and 5 rounds that is a round robin: everybody meets everybody else once. Real events pair each round by the standings instead.
- **Turn order.** P0 takes the first turn, as at every table here. The schedule gives every entrant each place in the turn order equally often, to within one game. Real events seat at random, although [the first seat wins more often than the last](https://topdeck.gg/articles/first-player-adv-silicon-dynasty).
- **Points.** 5 for a win, 1 for a draw, 0 for a loss.
- **Byes.** If the entrants are not a multiple of four, one to three of them sit out each round, and nobody twice before everybody has once. A bye counts as a win.
- **Ties.** First the points from the games against those with the same points, which real events do not count. Then the win rate of the opponents, each counted as 0.2 at least, as are the three opponents of a bye. Then a lot that the seed draws.
- **Elimination.** The best 4, 16 or 64 play on. Sixteen play in four pods, with the places 1-8-9-16, 2-7-10-15, 3-6-11-14 and 4-5-12-13 of the standings, and four play the final. Each pod sits in that order, so its best seed goes first. Only the winner of a pod plays on. After a draw, its best seed does.
- **Memory.** A pilot keeps its notebook from round to round, and from the league before. Two entrants may play the same deck, also at one table.
- **Failures.** A game whose table failed is played again with the same shuffles. A game that was aborted is played again with new ones, under another number: higher by the number of games in the whole tournament, so game 2 of 13 comes back as game 15.
- **A new league.** In a league without games, the first round makes the folder for the logs, as the first draw does, and `league/pilots.txt` with the entrants and their models.

Every pilot is told what its game decides: which round it is, or that only the winner plays on. From the second round on, it is also told the standings and its own place in them. They name each pilot by its ID and deck with its points, never its model. An elimination game has the same 80 minutes as any other, where TopDeck.gg gives it 180.

## With the game-orchestrator agent

[.claude/agents/game-orchestrator.md](.claude/agents/game-orchestrator.md) plays one game with four `pilot` subagents, from its setup to the saved result. Nothing is drawn. It only runs two scripts and copies the prompts, so it runs on Haiku. It holds every seat's token, so a hook, [.claude/hooks/orchestrator_agents.py](.claude/hooks/orchestrator_agents.py), refuses to start any agent but a `pilot`.

1. Once on each machine, do steps 1 and 4 of [the next section](#by-hand-from-claude-code).
2. Copy [league/setups/example.toml](league/setups/example.toml) to `league/setups/GAME.toml`, and fill it in:
   - `seed` fixes every opening hand and library.
   - The four `[[seats]]` are in turn order. The first one is P0, who goes first. Each names its `pilot`, `deck`, `model` and `memory`.
3. Ask Claude Code: "Start the game-orchestrator agent for game 12." Add the table if it is not 1.

**Memory** is what the pilot knows when it sits down. What it has learned is its notebook, every other file in `league/notebooks/pilots/ID/`, such as notes on a matchup, and the note in `league/handover/ID/DECK.md`.

| `memory` | What it has learned | Guides and primers |
|---|---|---|
| `all` | yes | yes |
| `own` | yes | no |
| `guides` | nothing, a new pilot | yes |
| `none` | nothing, a new pilot | no |

A pilot without guides is told so in its prompt, and the hook that guards the files refuses them. Every pilot reads the rules and the decklists, and writes in its notebook after the game. So a pilot that started with `none` has `own` in its next setup.

`start.sh --setup` prints who plays, with which model and memory files. It opens no table if the setup leaves something out, if a pilot with `all` or `own` has learned nothing on this machine, if one with `guides` or `none` has, or if the game has been played.

A pilot that stops before GAME OVER is [sent back](#the-pilot-agent) to the table. Only a pilot that ends with an error, such as a usage limit, leaves the others waiting: the table then answers for it, 25 minutes for each decision, until time is called.

## By hand, from Claude Code

1. Open Claude Code in the top folder of this repository, and accept when it asks whether you trust the folder. Trust in a parent folder does not count. Without it, Claude Code leaves out the pilots' table tools and the hook that guards the files, and says so only in its debug log. A session that never shows the question, such as `claude -p` or another app, needs the same: run `claude` in this folder once and accept.
2. Run `docker compose exec table scripts/draw.py`. It prints the number of the next game and who plays it. Then run `docker compose exec table scripts/start.sh TABLE GAME`, which prints the output folder and four prompts, one for each seat. Each prompt holds a secret token for that seat.
3. Run the `curl` check from the [README](README.md#run-it). Do not start the pilots until it prints `Unknown token.`
4. Before the first game on a machine, have one `pilot` subagent list its tools and stop. It must name `wait`, `act`, `say`, `note`, `table`, `card` and `concede`. Pilots without them read all their files before they find out, which wastes tokens.
5. Ask Claude Code to start four `pilot` subagents at the same time, one with each prompt and the model named above it. They must run in parallel, because every player waits for the others.
6. Wait until all four report back. Do not tell them the output folder, because the transcript there shows every hand.
7. Run `docker compose exec table scripts/finish.sh --pilots M0,M1,M2,M3 TABLE GAME OUT`, with the models of P0 to P3, such as `claude:opus`. Without `--pilots`, the game is missing from `league/pilot_results.csv`.

If the pilots cannot play, run `docker compose restart table`. That closes all tables without a result. Then start again from `start.sh`. A closed table cannot be reopened, so any restart of the container ends the games in it. Their logs stay in the output folders.

Each pilot has its own notebook, and it is all that the pilot remembers from one game to the next. Commit the notebooks after each game if you want a history.

## Who the pilots are

`league/pilots.txt` lists the lasting pilots of the league, one on each line: an ID, a deck and the model that plays it, such as `pilot-05/kinnan claude:opus`. The first `draw.py` writes it: one pilot for each deck, or as many as you ask for with `--pilots 16`, who then share the decks evenly. To choose them yourself, write the file before the first draw. For example, `pilot-01/kinnan claude:opus` and `pilot-02/kinnan claude:fable` compare two models on one deck, and four pilots for each of four decks fill four tables with the same decks.

- **An ID keeps its deck and notebook all league,** and its model, unless you [hand its place to another](#handing-a-pilots-place-to-another-model). `draw.py` does not know your models, so add them to the file before the first game. `start.sh` prints the model above each prompt: start that pilot with it every time. Each game is a new subagent, which remembers only what is in the notebook.
- **Opponents see the ID, but not the model.** So they can remember who broke a deal, even if several pilots play the same deck.
- **Pilots learn only from their own games.** `pilot-05/kinnan` writes to `league/notebooks/pilots/pilot-05/kinnan.md`, and no other pilot can open that file, not even one with the same deck. What a pilot knows about a deck it has not met comes from its decklist and the guides.
- **Give a pilot only its prompt.** Anything that you add from another game reaches it too.
- **To start a new league,** first [share the old one](README.md#share-the-games-of-a-league). Then move `pilots.txt`, the setups, `handover/`, `seating.csv`, `results.csv`, `pilot_results.csv`, `notebooks/pilots/`, `notebooks/by-pilot/`, `pilot-logs/` and the folder with the logs out of `league/` into a folder of its own. The next draw makes a new folder for the logs. If you have moved the old league before you shared it, use `scripts/share.py --league FOLDER`.
- **Do not share a league that is still being played.** Shared games are public and show every hand, so a pilot with web access could read them.
- **The folder with the logs** has the ID of the league as its name, such as `league/20261225-2238-3f9a/`: when the league began, in UTC, and four random hex digits. In a league from before IDs, the logs are in `league/games/`. Rename that folder to such an ID before the next draw.

## The pilot agent

[.claude/agents/pilot.md](.claude/agents/pilot.md) defines the `pilot` agent. It has the table tools, Read and Edit, and no shell, so it cannot reach the container or the live transcript. A hook, [.claude/hooks/pilot_files.py](.claude/hooks/pilot_files.py), refuses every Read of a file that LEAGUE.md does not list for the pilot, such as another pilot's notebook, and every Edit outside its own notebook. It takes the pilot's ID and deck from its first prompt, so use the prompt as `start.sh` prints it. It needs `python3` on your machine and Claude Code 2.1.295 or later. If it fails, the call is refused.

A second hook, [.claude/hooks/pilot_stop.py](.claude/hooks/pilot_stop.py), runs when a pilot ends. If its game is still on, the pilot is sent back to the table. The sixth time, the hook concedes for it. A pilot that cannot go on can also `concede` itself. The player is then out, as if knocked out, and the others play on without waiting. The hook asks the table on `127.0.0.1`, so the ports of `compose.yaml` must be open there. Pilots of `play.py` have the `concede` tool but not this hook.

[.claude/settings.json](.claude/settings.json) allows the table tools and edits in `league/notebooks/`, so that pilots do not stop at permission prompts. It also turns off Claude Code's advisor, because a pilot could otherwise ask a stronger model how to play. That applies to every Claude Code session in this folder.

The pilots of a session share one copy of [table/mcp_server.py](table/mcp_server.py) in the container. The table ends each decision it sends with a code that the answer must quote. A model can send several calls at once, and the code stops it from answering a prompt it has not read.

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

## Up to ten games at once

Tables 2 to 10 work the same way as table 1. Each token ends in the port of its table, so the pilots' tools find the right one. For the first four games of a league with 16 pilots:

```bash
docker compose exec table scripts/draw.py --pilots 16 --games 4   # games 0 to 3. --pilots only for the first draw of a league
for n in 0 1 2 3; do docker compose exec table scripts/start.sh $((n + 1)) $n; done   # table, then game
```

- **Memory:** a table takes about 0.5 GB in a game of normal length and 1.1 GB in a very long one. Give Docker 8 GB for up to six tables and 12 GB for ten. `start.sh` refuses to open another table when less than 900 MB is left, or with a [bigger `TABLE_HEAP`](README.md#run-it) more, counting what the open tables may still grow into.
- **Start whole tables.** Begin all four pilots of a table together. Claude Code runs up to 64 subagents at once, or 32 on a machine with 4 GB of memory or less. If it cannot run all of yours, start fewer tables, because players who are present would wait for those who are not.
- **Finish each table when its own game ends.** `finish.sh` closes only that table, so you do not have to wait for the others.
- **Draw the games of a round together,** and the next round when all of them are finished. Then nobody plays in two of them, and no table has the same deck twice. A deck can be at several tables, each time with another pilot.
- **The 80 minutes are real time.** If a usage limit slows the pilots down, more games end as draws.

## Handing a pilot's place to another model

`docker compose exec table scripts/brief.py ID/DECK` writes one file to `league/briefs/` with the deck, guide, notebook, opponents' lists and guides, and your primer, if you added one. If the old pilot leaves a note in `league/handover/ID/DECK.md`, it is included. Change the model in `league/pilots.txt`, and give the new pilot that file together with the normal prompt.

## Other models

[play.py](#with-playpy) starts most of them. To do it yourself: any agent that supports MCP or can run shell commands can play. The hook does not cover other agents, so there the rule about files rests on trust, unless the agent has only the tools of the first option. Start any other in a checkout where [gamelogs/](README.md#share-the-games-of-a-league) is empty, because those logs show every hand. It needs the prompt, read access to `league/`, and one of these:

- the MCP server for one seat, `docker compose exec -T -e MTG_TOKEN table python3 table/mcp_server.py --pilot ID/DECK`, with the seat's token in the environment variable `MTG_TOKEN`. It adds `list_files`, `read_file` and `edit_notebook`, which reach only the files that LEAGUE.md lists for that pilot, so the agent needs no other access. If its calls may not block for long, add `--wait-ms 50000`. If it cuts long replies, add `--max-reply-bytes 10000`, and its pilot gets them in parts. A program that calls a model's API itself can use the same tools from [table/pilot_tools.py](table/pilot_tools.py).
- the MCP server, started over stdio with `docker compose exec -T table python3 table/mcp_server.py` from this folder. One call can block for 9 minutes, so set the tool timeout to at least 10.
- the shell command `table/mtg`. The brief explains how to use it.
