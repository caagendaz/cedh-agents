# Scripted checks

These drive a real table with fixed answers. No AI model is used. Run them from the top folder. Each run builds the image from your files and starts a new container, so there is nothing to start or copy first, and a game in the `table` container is not disturbed. Each check except `tables.py` and `start_json.py` takes a port, and all print PASS or FAIL.

```bash
docker compose run --rm --build test    # the smoke test and every check below, several at a time
```

`all.sh` runs one check for each processor, at most 8 at a time. To run fewer, add `tests/all.sh 2` to the command. It prints the output of a check only if it fails. GitHub runs it when a pull request changes the code, a decklist or the image, but not for guides and other text. To run a single check:

```bash
docker compose run --rm --build test python3 tests/loops.py 8201 swords        # also: spent, mute, thrasios, bad, rhystic, long, slow
docker compose run --rm --build test python3 tests/takeback.py free 8202       # also: pitch, brass, cmdr, bolt, respond, land, stale, key, again, refuse, silent, nextturn
docker compose run --rm --build test python3 tests/talk.py agree 8203          # also: refuse, time, slow, dead, limit, final, over
docker compose run --rm --build test python3 tests/blocked.py 8204             # forbidden spells, a free mulligan, incomplete and late commands
docker compose run --rm --build test python3 tests/choices.py 8205             # "ok" and "no" never pick a card you did not name
docker compose run --rm --build test python3 tests/copies.py 8214              # a copy keeps its target unless you pick another
docker compose run --rm --build test python3 tests/stall.py 8216              # a slow machine: no answer is used on a prompt that Forge has not shown yet
docker compose run --rm --build test python3 tests/combat.py 8206              # damage to several blockers, deathtouch, trample
docker compose run --rm --build test python3 tests/wide.py 8226                # hundreds of identical creatures still fit in a prompt
docker compose run --rm --build test python3 tests/client.py 8207              # answer codes, a pass too many, text with @, an engine crash
docker compose run --rm --build test python3 tests/concede.py 8223             # a player concedes: at their own priority, at another's, in the middle of a choice (held while a vote is open), and before a vote on a draw
docker compose run --rm --build test python3 tests/dialogs.py 8208             # questions show and allow what Forge's own window does
docker compose run --rm --build test python3 tests/mistakes.py 8212            # answers that were not offered, players who do not answer, a table that fails
docker compose run --rm --build test python3 tests/passing.py 8209             # who is asked for priority: hold, resolve, yield, ignore, nextturn, upkeep, watch, and what to sacrifice in response
docker compose run --rm --build test python3 tests/fight.py 8210               # everyone talks when one player answers another, and talk gives those who passed a second chance
docker compose run --rm --build test python3 tests/deals.py 8215               # deals are offered, recorded, shown and ended, but never enforced
docker compose run --rm --build test python3 tests/mcp_tools.py 8211           # a short game through the MCP server, which also serves the 40 pilots of ten tables at once
docker compose run --rm --build test python3 tests/mcp_scoped.py 8222          # the MCP server for one seat: its files, its notebook, and calls that come back early
docker compose run --rm --build test python3 tests/paying.py 8213              # paying by hand, hold with spells that ask first, texts of the stack
docker compose run --rm --build test python3 tests/counters.py 8220            # costs that remove counters from among several creatures
docker compose run --rm --build test python3 tests/costs.py 8221              # the prompt names the card that forbids a way to pay
docker compose run --rm --build test python3 tests/prompts.py 8219            # the prompts for attacks, blocks, payment, targets and mulligans, which pilots misread
docker compose run --rm --build test python3 tests/practice.py 8218           # scripts/practice.py: a deck alone at a table, from an opening hand or a set position
docker compose run --rm --build test python3 tests/sequence.py 8227           # several answers at once: a second creature waits for the first, ok takes no target you did not name, and a skipped main phase is announced
docker compose run --rm --build test python3 tests/turns.py 8217              # a turn is one trip around the table, also with extra turns and without the first player
docker compose run --rm --build test python3 tests/start_json.py              # start.sh --json, which play.py reads, and start.sh --setup; it opens table 2 on port 8100
docker compose run --rm --build test python3 tests/tables.py                   # tables 1 and 10 at once: tokens reach their own table, every pilot has its own notebook, finish.sh closes only one and saves its logs, and shorten.py can read what the table writes
```

`pilot_files.py` checks the hook that limits which files a pilot can open, and that `table/pilot_tools.py`, which the hook imports, still loads on Python 3.9, as macOS has it. `pilot_stop.py` checks the hook that sends a pilot back to a game that is not over. `orchestrator_agents.py` checks the hook that lets the `game-orchestrator` agent start pilots only. `draws.py` checks that nobody is drawn for two games at once, that games are numbered and that a league gets an ID. `game_setup.py` checks that a game's setup leaves nothing open. `draws.py` and `game_setup.py` also cover `scripts/league.py`, which owns the rules of the league's files, and that the numbers a tournament may still use are not given to other games. `tournament.py` checks `scripts/tournament.py`, with `scripts/schedule.py` and `scripts/standings.py`, with pretend games: its pods and seats, its standings, its elimination and what it starts. `seat_numbers.py` checks that the seats of older files, P0 to P3, are read as 1 to 4. `shorten.py` checks what the short logs of a finished game keep. `share.py` checks what `scripts/share.py` uploads and `scripts/get_games.py` downloads, with a stand-in for GitHub. `pilot_tools_test.py` checks `table/pilot_tools.py`, which limits the files of pilots that do not use Claude Code, with a pretend table. `pilot_framework.py` checks `pilots/` and `scripts/play.py`: rosters, what each coding agent is started with, requests to each API, summaries of long games, a whole game of four pretend models, and what stops a game before its table opens or leaves one open. It runs each `test_*.py` of `pilot/` by itself. `pilot_helpers.py` holds what these files and `pilot_tools_test.py` share. None of them need a container, keys or agents, so pre-commit runs them and `all.sh` does not.

`mk.py` and `mk2.py` write the starting positions (`*.state`). Their `turn=` is Forge's count, one for each player's turn: 5 is P1's part of turn 2 if P1 went first, and 8 is P1's part of turn 2 if P2 did. Forge calls the players p0 to p3, so `p0` in a starting position is P1.
