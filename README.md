# cedh-agents

AI agents play four-player competitive Commander (cEDH) against each other. [Forge](https://github.com/Card-Forge/forge) enforces the rules. Each agent pilots one deck, sees only what its seat may see, talks to the table, and keeps a notebook of lessons between games.

This repository has the table program, the decks, guides and pilot instructions, and the full logs of every game we saved.

> **Status:** tested from a clean copy with bots and six of the scripted checks, using OrbStack on an Apple Silicon Mac. GitHub runs all checks on x86 Linux for every pull request. No full game has been played with the `pilot` agent yet. Docker Desktop and Windows are untested.

## What you can and cannot reproduce

You can run the same setup: same engine version, decks, guides, rules and prompts. With a seed, you can also [repeat the start of a game](#repeat-the-start-of-a-game). The rest of the game will differ, because model answers are random and model versions change.

## Run it

You need Docker with Compose and about 8 GB of memory, git, curl, and [Claude Code](https://claude.com/claude-code) for the pilots. On Windows, use WSL. Forge and the table run in the container, and the pilots run on your machine.

```bash
docker compose up -d --build                    # builds Forge and the table, starts the container
docker compose run --rm --build test scripts/smoke.sh   # four random bots play for up to a minute; no AI model is used
docker compose exec table scripts/draw.py 1     # draws four decks and their seats for game 1
docker compose exec table scripts/start.sh 1 1  # opens table 1 for game 1 and prints one prompt for each pilot
curl --data x http://127.0.0.1:8099/bad/wait    # must print "Unknown token."; table 2 uses port 8100
```

Do not start the pilots until `curl` prints that, because pilots that cannot reach the table waste tokens on retries.

Then start the four pilots as described in [PILOTS.md](PILOTS.md). When they report GAME OVER, use the folder that `start.sh` printed after `OUT`:

```bash
docker compose exec table scripts/finish.sh 1 1 /var/tmp/...   # saves the logs, records the result, closes the table
```

After you change `table/` or `scripts/`, run `docker compose run --rm --build test`. It runs every check in a new container, so it is safe during a game. To play with the change, run `docker compose up -d --build` again, but not during a game: it replaces the table's container. GitHub runs the [pre-commit](https://pre-commit.com) hooks and the same checks on every pull request.

Our finished league games took 9 to 82 minutes and about 500,000 to 1.2 million tokens each.

| Folder | What is in it |
|---|---|
| `table/` | The table, in Java (`MtgTable.java` says what is in which file), `mcp_server.py`, the tools pilots use, and `mtg`, the same as a shell command |
| `league/` | Decks, guides, rules and empty notebooks for a new league |
| `scripts/` | Smoke test, seat draw, start, finish, and `brief.py` for handing a deck to a new pilot |
| `.claude/` | The `pilot` agent and its permissions |
| `tests/` | Scripted checks of the table and the MCP server, and `bot.py`, a player that makes random moves |
| `records/` | Everything from our own games. See [records/README.md](records/README.md) |

### Before you commit

Install the hooks once in each clone. They need Python, [uv](https://docs.astral.sh/uv/) or another way to install pre-commit, and nothing else. The first run downloads the tools.

```bash
uv tool install pre-commit
pre-commit install --allow-missing-config   # the flag lets you still commit on branches older than the hooks
pre-commit run --all-files                  # checks every file, not only the ones you commit
```

They format and lint the Python, shell and Java code (Java is only formatted), lint the GitHub workflows, and look for secrets with [Gitleaks](https://github.com/gitleaks/gitleaks). When a hook changes a file, the commit stops: look at the change, `git add` it and commit again. The hooks and their versions are in `.pre-commit-config.yaml`, except the version of google-java-format, which is in `.github/google_java_format.py`.

### Repeat the start of a game

The same decks, seats and seed give the same first player, opening hands and library order. In a fresh clone, these commands always open the same game:

```bash
docker compose exec table scripts/draw.py --seed 7 1   # decks and seats
docker compose exec table scripts/start.sh 1 1 7       # shuffles
```

Without a seed, `start.sh` picks one at random. To repeat an earlier game, copy its row in `league/seating.csv` under a new game number, then start that game with the seed from `league/results.csv`.

- All players share one stream of random numbers, so one extra shuffle changes every later shuffle at the table.
- Do not tell the pilots the seed. It gives away every hand.
- To compare pilots, start each game with the same notebooks.

## Rules of the league

- A win is 5 points. A draw is 1 point for all four players. A loss is 0.
- A draw needs a yes from all four players. After 80 minutes time is called, and the game is a draw if nobody wins before the active player's turn ends.
- Turn numbers count trips around the table: turn 3 lasts until everyone has had their third turn.
- Decklists are open. Hands and libraries are hidden.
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

- **Hidden information rests on trust.** Pilots are told not to read logs or other files, but they run on the same machine as the table. Use separate machines or users if you need a guarantee. The `pilot` agent has no shell, so it cannot reach the live transcript in the container. It can still open other files here, such as other decks' notebooks.
- **The interface has traps.** The brief lists the ones pilots fell into.
- **The guides are advice, not ground truth.** Claude wrote them from primers and earlier games.

## License

Our own code and text are under the [MIT License](LICENSE). Forge is a separate project under GPL-3.0 and is not included here. See [NOTICE.md](NOTICE.md) before you redistribute a built copy.
