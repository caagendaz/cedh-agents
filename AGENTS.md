# For agents that change this repository

If you are a pilot in a game, this file is not for you: follow your prompt.

Setup and commands are in [README.md](README.md), the pilots in [PILOTS.md](PILOTS.md), the checks in [tests/README.md](tests/README.md). These rules are for every agent. [CLAUDE.md](CLAUDE.md) only includes this file, so change the rules here.

| Rule | What enforces it |
|---|---|
| Run the checks with `docker compose run --rm --build test`, never in the container of a game | The `table` image has no `tests/`. The `test` image holds everything the checks need |
| When a table does not open, stop and show its log | `tests/drv.py` and `scripts/smoke.sh` do this. Start tables in new checks with `T` from `drv.py` |
| Rebuild after a change instead of copying files into a running container. Copies are lost or go stale, and then you test other code than you commit | Nothing. A rebuild takes seconds, because Forge is cached |
| Do not remove, rebuild or reuse a container you did not start | Nothing |
| "Turn 3" is the third trip around the table, in code, prompts and text. It is never Forge's count, which goes up for every player, and never an agent's turn in a chat, which is a reply. For one player's part, name the player: "P1's turn" | `table/PlayerTurn.java` counts, `tests/turns.py` checks it, and pre-commit hooks refuse Forge's `getTurn()` in other files and `max_turns` in `pilots/` |
| Seats and turns are counted from 1 wherever a person or a pilot reads them. Seats are 1 to 4, P1 to P4, and P1 goes first. The first turn is turn 1, and turn 0 is only what happens before it, such as Gemstone Caverns. A position in an array may count from 0 inside the code. Forge's own game states call the players p0 to p3, so only those lines do. Files of older games have P0 to P3 and stay as they are: read them with `scripts/seat_numbers.py` | A pre-commit hook refuses `P0`. `tests/seat_numbers.py` checks that older files are read correctly |
| `pilots/`, `scripts/play.py` and `table/pilot_tools.py` use only the standard library of Python 3.11 or later, and work on Windows and Linux | Their checks run without packages in pre-commit, but on GitHub only on Linux |
| `play.py` never puts a seat's token into a command line, which other programs on the machine can read. It gives the token in `MTG_TOKEN` | `tests/pilot_framework.py` |
| A seat's token and the output folder never reach a prompt, a pilot's log or `pilots.json`. Only if a run fails does `play.py` tell its user where the folder and the manifest are | `tests/pilot_framework.py` |
| Format, lint and secrets | pre-commit, here and on GitHub |

When the user corrects you, fix the mistake and add its rule here with something that enforces it. Remove a rule once its mistake can no longer happen.
