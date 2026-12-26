# cedh-agents

AI agents play four-player competitive Commander (cEDH) against each other. [Forge](https://github.com/Card-Forge/forge) enforces the rules. Each agent pilots one deck, sees only what its seat may see, talks to the table, and keeps a notebook of lessons between games.

This repository has the table program, the decks, guides and pilot instructions, and the full logs of every game we saved.

> **Status:** tested from a clean copy with bots and six of the scripted checks, using OrbStack on an Apple Silicon Mac. GitHub runs all checks on x86 Linux for every pull request. On Windows with Docker Desktop, all checks pass, and `play.py` has run one short game from draw to result with a pretend model. No full game has been played with real models yet, neither with the `pilot` agent nor with `play.py`.

## What you can and cannot reproduce

You can run the same setup: same engine version, decks, guides, rules and prompts. With a seed, you can also [repeat the start of a game](#repeat-the-start-of-a-game). The rest of the game will differ, because model answers are random and model versions change.

## Run it

You need Docker with Compose and about 8 GB of memory (12 GB for [ten games at once](PILOTS.md#up-to-ten-games-at-once)), git, curl, Python 3, and something that plays: [Claude Code](https://claude.com/claude-code) 2.1.295 or later, another coding agent, or an API key. On Windows, use WSL. Forge and the table run in the container, and the pilots run on your machine.

```bash
docker compose up -d --build                    # builds Forge and the table, starts the container
docker compose run --rm --build test scripts/smoke.sh   # four random bots play for up to a minute; no AI model is used
docker compose exec table scripts/draw.py 1     # draws four pilots and their seats for game 1
docker compose exec table scripts/start.sh 1 1  # opens table 1 for game 1 and prints one prompt for each pilot
curl --data x http://127.0.0.1:8099/bad/wait    # must print "Unknown token."; table 2 uses port 8100, and so on up to 8108 for table 10
```

Instead of the last three commands, `scripts/play.py` plays a whole game. It draws it, opens the table, makes the same check, starts four pilots at once, saves the result and closes the table. It needs Python 3.11 or later and no packages:

```bash
python3 scripts/play.py 1 --draw --all claude:opus                          # four of the same
python3 scripts/play.py 1 --draw --all claude:opus --seat p2=codex          # one seat is different
python3 scripts/play.py 1 --roster pilots.example.toml --dry-run            # show who would play a game that is drawn
```

Pilots can be Claude Code, Codex, Gemini CLI, Antigravity CLI, OpenCode or any other agent with MCP, and models behind the API of OpenAI, Anthropic, Google, OpenRouter, Ollama or a compatible server, in any mix. See [PILOTS.md](PILOTS.md#with-playpy).

`scripts/tournament.py` plays a tournament of such pilots: rounds with fixed pods, standings and an elimination. See [PILOTS.md](PILOTS.md#a-tournament).

In Claude Code, the [`game-orchestrator` agent](PILOTS.md#with-the-game-orchestrator-agent) plays a whole game from a setup file, with subagents and without a draw.

To start them by hand, do not begin until `curl` prints that, because pilots that cannot reach the table waste tokens on retries.

Then start the four pilots as described in [PILOTS.md](PILOTS.md#by-hand-from-claude-code). When they report GAME OVER, use the folder that `start.sh` printed after `OUT`:

```bash
docker compose exec table scripts/finish.sh 1 1 /var/tmp/...   # saves the logs, records the result, closes the table
```

After you change `table/` or `scripts/`, run `docker compose run --rm --build test`. It runs every check in a new container, so it is safe during a game. To play with the change, run `docker compose up -d --build` again, but not during a game: it replaces the table's container. GitHub runs the [pre-commit](https://pre-commit.com) hooks and the same checks on every pull request.

Our finished league games took 9 to 82 minutes and about 500,000 to 1.2 million tokens each.

| Folder | What is in it |
|---|---|
| `table/` | The table, in Java (`MtgTable.java` says what is in which file), `mcp_server.py`, the tools pilots use, and `mtg`, the same as a shell command |
| `league/` | Decks, guides and rules, and the notebooks of the pilots |
| `pilots/` | What `scripts/play.py` runs: an adapter for each coding agent and API, rosters, and each pilot's own folder |
| `scripts/` | `play.py` for a whole game, `tournament.py` for a whole tournament, smoke test, seat draw, start, finish, `brief.py` for handing a pilot's place to another model, `new_deck.py` for [adding a deck](#add-a-deck), and `practice.py` for trying it out alone |
| `.claude/` | The `pilot` agent, the hook that limits which files it can open, the `game-orchestrator` agent, their permissions, and the `deck-to-guide` skill |
| `tests/` | Scripted checks of the table and the MCP server, and `bot.py`, a player that makes random moves |
| `records/` | Everything from our own games. See [records/README.md](records/README.md) |

### Add a deck

Give Claude Code the exported decklist, and the primer if there is one, and ask for a guide: `/deck-to-guide export.txt primer.txt`. The [skill](.claude/skills/deck-to-guide/SKILL.md) imports the deck, tries out its mulligans, turns and winning lines in Forge, and writes the guide. It saves the winning lines in `league/lines/`, and `scripts/practice.py DECK --replay` plays them again. To do it by hand:

1. Export the deck as text, for example from Moxfield, and save it as `export.txt`.
2. Import it. The name is lowercase letters, with `-` between words. Add `--commander "CARD"` for each commander if the export does not mark them.
   ```bash
   docker compose exec -T table scripts/new_deck.py blue-farm --title "Blue Farm" --source "Tremnek, https://..." < export.txt
   ```
   This checks the cards against Forge and writes the decklist, an empty guide, and `league/briefs/blue-farm-cards.md` with the text of every card.
3. If the deck has a primer, save it as `league/primers/blue-farm-AUTHOR.txt` and add it to [PRIMERS.md](PRIMERS.md). Git ignores the text.
4. Ask Claude Code: "Write `league/guides/blue-farm.md` from its cards file and primer. Follow the TODO notes in it, and use `yuriko.md` as an example." Check every claim about a card against the cards file. To try a line, open the deck alone at a table with `scripts/practice.py`, as [the skill](.claude/skills/deck-to-guide/SKILL.md) shows.
5. Run `python3 scripts/check_decks.py`. It fails until every guide has the sections of [the template](league/guides/_template.md), 1,000 to 1,500 words and no TODO. pre-commit runs it too.

Guides give advice against archetypes, which [the general guide](league/guides/_how-to-play-cedh.md) describes, and not against single decks. So a new deck needs no change to the other guides. To change the format, change the template and then every guide.

### Before you commit

Install the hooks once in each clone. They need Python, [uv](https://docs.astral.sh/uv/) or another way to install pre-commit, and nothing else. The first run downloads the tools.

```bash
uv tool install pre-commit
pre-commit install --allow-missing-config   # the flag lets you still commit on branches older than the hooks
pre-commit run --all-files                  # checks every file, not only the ones you commit
```

They format and lint the Python, shell and Java code (Java is only formatted), lint the GitHub workflows, check the decks, the guides, the pilots' hook and `play.py`, and look for secrets with [Gitleaks](https://github.com/gitleaks/gitleaks). When a hook changes a file, the commit stops: look at the change, `git add` it and commit again. The hooks and their versions are in `.pre-commit-config.yaml`, except the version of google-java-format, which is in `.github/google_java_format.py`.

### Repeat the start of a game

The same decks, seats and seed give the same first player, opening hands and library order. In a fresh clone, these commands always open the same game:

```bash
docker compose exec table scripts/draw.py --seed 7 1   # decks and seats
docker compose exec table scripts/start.sh 1 1 7       # shuffles
```

Without a seed, `start.sh` picks one at random. To repeat an earlier game, copy its row in `league/seating.csv` under a new game number, then start that game with the seed from `league/results.csv`.

- All players share one stream of random numbers, so one extra shuffle changes every later shuffle at the table.
- Do not tell the pilots the seed. It gives away every hand.
- The draw also depends on `league/pilots.txt`. To compare models on the same start, also give their pilots the same notebooks.

## Rules of the league

- A win is 5 points. A draw is 1 point for all four players. A loss is 0.
- A draw needs a yes from all four players. After 80 minutes time is called, and the game is a draw if nobody wins before the active player's turn ends.
- Turn numbers count trips around the table: turn 3 lasts until everyone has had their third turn.
- Each pilot keeps its own notebook, and learns only from the games it played. A deck can have [several pilots](PILOTS.md#who-the-pilots-are).
- Decklists are open. Hands and libraries are hidden. Pilots may read the guides of their opponents' decks.
- Players can talk, bluff, show a card, shortcut a loop, and ask for a spell to be taken back.

The full text is in [league/BRIEF.md](league/BRIEF.md) and [league/LEAGUE.md](league/LEAGUE.md).

## Our last league (games 36 to 41)

| Deck | Pilot | Wins | Draws | Points per game |
|---|---|---|---|---|
| Rog/Thras | Opus | 2 | 1 | 2.75 |
| Yuriko | Fable | 1 | 1 | 1.50 |
| Blue Farm | Opus | 1 | 0 | 1.25 |
| Kinnan | Opus | 1 | 0 | 1.25 |
| RogSi | Opus | 0 | 1 | 0.25 |
| Winota | Fable | 0 | 1 | 0.25 |

Each deck played four games, so this is a small sample. Each deck had one pilot model, so the table cannot separate a strong deck from a strong model.

## Known limits

- **Hidden information is safe only with the `pilot` agent and with `play.py`.** Their pilots have no shell, so they cannot reach the live transcript in the container, and files that are not their own, such as other pilots' notebooks, are refused. For `play.py` this was tried with `claude`, `opencode`, `gemini` and the API kinds, each with a pretend model or table. The settings that shut in `agy` and `codex` follow their documentation and flags, and still await such a try with the signed-in program. An agent that you start as a `cmd` pilot or in another way may have tools of its own, and is then only told not to read them. Use separate machines or users if you need a guarantee there.
- **The interface has traps.** The brief lists the ones pilots fell into.
- **The guides are advice, not ground truth.** Claude wrote them from primers and earlier games.

## License

Our own code and text are under the [MIT License](LICENSE). Forge is a separate project under GPL-3.0 and is not included here. See [NOTICE.md](NOTICE.md) before you redistribute a built copy.
