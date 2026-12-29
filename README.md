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
docker compose exec table scripts/draw.py       # draws four pilots and their seats for the next game, which is 0 in a new league
docker compose exec table scripts/start.sh 1 0  # opens table 1 for game 0 and prints one prompt for each pilot
curl --data x http://127.0.0.1:8099/bad/wait    # must print "Unknown token."; table 2 uses port 8100, and so on up to 8108 for table 10
```

Instead of the last three commands, `scripts/play.py` plays a whole game. It draws it, opens the table, makes the same check, starts four pilots at once, saves the result and closes the table. It needs Python 3.11 or later and no packages:

```bash
python3 scripts/play.py --draw --all claude:opus                            # four of the same
python3 scripts/play.py --draw --all claude:opus --seat p3=codex            # one seat is different
python3 scripts/play.py 0 --roster pilots.example.toml --dry-run            # show who would play a game that is drawn
```

Pilots can be Claude Code, Codex, Gemini CLI, Antigravity CLI, OpenCode or any other agent with MCP, and models behind the API of OpenAI, Anthropic, Google, OpenRouter, Ollama or a compatible server, in any mix. See [PILOTS.md](PILOTS.md#with-playpy).

`scripts/tournament.py` plays a tournament of such pilots: rounds with fixed pods, standings and an elimination. See [PILOTS.md](PILOTS.md#a-tournament).

In Claude Code, the [`game-orchestrator` agent](PILOTS.md#with-the-game-orchestrator-agent) plays a whole game from a setup file, with subagents and without a draw.

Each table's Java has 768 MB of heap. For a very large board, give the tables more with `TABLE_HEAP=3g docker compose up -d table`, not during a game, because it replaces the container.

To start them by hand, do not begin until `curl` prints that, because pilots that cannot reach the table waste tokens on retries.

Then start the four pilots as described in [PILOTS.md](PILOTS.md#by-hand-from-claude-code). When they report GAME OVER, use the folder that `start.sh` printed after `OUT`:

```bash
docker compose exec table scripts/finish.sh 1 0 /var/tmp/...   # saves the logs, records the result, closes the table
```

The logs are then in `league/ID/game-0/`. ID stands for your league, such as `20261225-2238-3f9a`. The first draw makes that folder, and all games of the league go into it. When the league has ended, you can [share it](#share-the-games-of-a-league).

After you change `table/` or `scripts/`, run `docker compose run --rm --build test`. It runs every check in a new container, so it is safe during a game. To play with the change, run `docker compose up -d --build` again, but not during a game: it replaces the table's container. GitHub runs the [pre-commit](https://pre-commit.com) hooks and the same checks on every pull request.

Our finished league games took 9 to 82 minutes and about 500,000 to 1.2 million tokens each.

| Folder | What is in it |
|---|---|
| `table/` | The table, in Java (`MtgTable.java` says what is in which file), `mcp_server.py`, the tools pilots use, and `mtg`, the same as a shell command |
| `decks/` | A folder for each deck: its list `main.txt`, its guide `guide.md`, and sometimes `lines.txt`, winning lines that `practice.py` plays again |
| `rules/` | The rules and the general guide that every pilot reads, their first prompt, and what a new notebook looks like |
| `examples/` | A setup of one game and a file of a tournament, to copy into `league/` |
| `league/` | The league that you play: its pilots, notebooks, seating, results and logs. Git ignores all of it, and a new clone has it empty |
| `pilots/` | What `scripts/play.py` runs: an adapter for each coding agent and API, rosters, and each pilot's own folder |
| `scripts/` | `play.py` for a whole game, `tournament.py` for a whole tournament, smoke test, seat draw, start, finish, `brief.py` for handing a pilot's place to another model, `share.py` and `get_games.py` for [sharing leagues](#share-the-games-of-a-league), `shorten.py`, which makes the shared logs small, `new_deck.py` for [adding a deck](#add-a-deck), and `practice.py` for trying it out alone |
| `.claude/` | The `pilot` agent, the hook that limits which files it can open, the `game-orchestrator` agent, their permissions, and the `deck-to-guide` skill |
| `tests/` | Scripted checks of the table and the MCP server, and `bot.py`, a player that makes random moves |
| `records/` | Decks, guides, code and notebooks from our first games. The games are in gamelogs. See [records/README.md](records/README.md) |
| `gamelogs/` | Leagues that people have shared, from [another repository](https://github.com/feimaomiao/gamelogs). Empty until you [get some](#share-the-games-of-a-league) |

### Share the games of a league

The repository [gamelogs](https://github.com/feimaomiao/gamelogs) has the games that people have shared, with a page for each league. You can read them there, or get those that you want into the folder `gamelogs/`:

```bash
python3 scripts/get_games.py          # lists the leagues, the newest first
python3 scripts/get_games.py 3f9a     # gets the league whose ID ends in 3f9a
python3 scripts/get_games.py 3f9a/3   # gets only game 3 of it, with the tables of the league
```

`--all` gets everything. Each run also brings `gamelogs/` up to date. This is for people and agents who study games, never for pilots, because the logs show every hand. It needs git 2.37 or later. `gamelogs/` is a git submodule, and a git worktree that has it filled can only be removed with `git worktree remove --force`.

Share your own league once, when it has ended. **gamelogs is public,** so do not share a league that is still being played.

You need git, the [GitHub CLI](https://cli.github.com) and write access to gamelogs. To get access, open an issue in this repository and accept the invitation that GitHub sends you. On GitHub, turn on **Keep my email addresses private** in your [email settings](https://github.com/settings/emails). Without it, GitHub writes your address into gamelogs when it merges, and the script cannot prevent that. Then set up git once on each machine:

```bash
gh auth login       # signs in to GitHub
gh auth setup-git   # lets git push with that login
```

After the last game:

```bash
python3 scripts/share.py --dry-run   # shortens the logs, checks them and prints where they are, but uploads nothing
python3 scripts/share.py             # opens a pull request, which merges by itself when its check passes
```

If a run stops halfway, run it again.

- **What is shared:** the finished games, the results and the notebooks, also those in `by-pilot/`. For a game of `play.py`, also who played each seat, how long, and the tokens. The rest of its `pilots.json` stays with you, because errors and replies can name accounts and local paths. The full logs stay in `league/ID/`. The shared `transcript.log` and `game.log` are short: they leave out the table and the options that each prompt repeats, and the phases in which nothing happened. The whole transcript is next to them, packed. Look for faults of the table in that one.
- **Unfinished games:** the script stops and names the games that are drawn but not finished. If you gave the league up, `--unfinished` shares the finished ones.
- **Personal data:** the script uploads nothing if it finds the path of a home folder, an email address, a key or a seat token, or your user name, the name of your machine, or a part of your name or address in git. The commit that it uploads has your GitHub login and GitHub's no-reply address. If one of these names is only a word of the game, allow it with `--public NAME`. For other names that nobody should see, such as those of your other machines, run `git config --global --add gamelogs.private NAME` once for each.
- **The rule of gamelogs:** its `main` branch must require the status check `check`. Without that rule, GitHub would merge unchecked files, so the script stops. An admin of gamelogs can turn it on again.

### Add a deck

Give Claude Code the exported decklist, and the primer if there is one, and ask for a guide: `/deck-to-guide export.txt primer.txt`. The [skill](.claude/skills/deck-to-guide/SKILL.md) imports the deck, tries out its mulligans, turns and winning lines in Forge, and writes the guide. It saves the winning lines in the deck's `lines.txt`, and `scripts/practice.py DECK --replay` plays them again. To do it by hand:

1. Export the deck as text, for example from Moxfield, and save it as `export.txt`.
2. Import it. The name is lowercase letters, with `-` between words. Add `--commander "CARD"` for each commander if the export does not mark them.
   ```bash
   docker compose exec -T table scripts/new_deck.py blue-farm --title "Blue Farm" --source "Tremnek, https://..." < export.txt
   ```
   This checks the cards against Forge and writes the folder `decks/blue-farm/` with the decklist, `main.txt`, an empty guide, `guide.md`, and `cards.md` with the text of every card. Git ignores `cards.md`.
3. If the deck has a primer, add its author and link to [PRIMERS.md](PRIMERS.md). Keep the text out of the repository, because it belongs to its author.
4. Ask Claude Code: "Write `decks/blue-farm/guide.md` from its cards file and this primer. Follow the TODO notes in it, and use Yuriko's guide as an example." Pilots read only the guide, never the primer. Check every claim about a card against the cards file. To try a line, open the deck alone at a table with `scripts/practice.py`, as [the skill](.claude/skills/deck-to-guide/SKILL.md) shows.
5. Run `python3 scripts/check_decks.py`. It fails until every guide has the sections of [the template](decks/_template/guide.md), 1,000 to 1,500 words and no TODO. pre-commit runs it too.

Guides give advice against archetypes, which [the general guide](rules/how-to-play-cedh.md) describes, and not against single decks. So a new deck needs no change to the other guides. To change the format, change the template and then every guide.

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
docker compose exec table scripts/draw.py --seed 7   # decks and seats of game 0
docker compose exec table scripts/start.sh 1 0 7     # shuffles
```

Without a seed, `start.sh` picks one at random. To repeat an earlier game, copy its row in `league/seating.csv` under a new game number, then start that game with the seed from `league/results.csv`.

- All players share one stream of random numbers, so one extra shuffle changes every later shuffle at the table.
- Do not tell the pilots the seed. It gives away every hand.
- The draw also depends on `league/pilots.txt`. To compare models on the same start, also give their pilots the same notebooks.

## Rules of the league

- A win is 5 points. A draw is 1 point for all four players. A loss is 0.
- A draw needs a yes from all four players. After 80 minutes time is called, and the game is a draw if nobody wins before the active player's turn ends.
- Seats are 1 to 4, and P1 goes first. The first turn is turn 1. Turn 0 is only what happens before it, such as Gemstone Caverns. Logs of older games call the seats P0 to P3.
- Turn numbers count trips around the table: turn 3 lasts until everyone has had their third turn.
- Each pilot keeps its own notebook, and learns only from the games it played. A deck can have [several pilots](PILOTS.md#who-the-pilots-are).
- Decklists are open. Hands and libraries are hidden. Pilots may read the guides of their opponents' decks.
- Players can talk, bluff, show a card, shortcut a loop, and ask for a spell to be taken back.

The full text is in [rules/BRIEF.md](rules/BRIEF.md) and [rules/LEAGUE.md](rules/LEAGUE.md).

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
