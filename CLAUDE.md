# For agents that change this repository

If you are a pilot in a game, this file is not for you: follow your prompt.

Setup and commands are in [README.md](README.md), the checks in [tests/README.md](tests/README.md).

| Rule | What enforces it |
|---|---|
| Run the checks with `docker compose run --rm --build test`, never in the container of a game | The `table` image has no `tests/`. The `test` image holds everything the checks need |
| When a table does not open, stop and show its log | `tests/drv.py` and `scripts/smoke.sh` do this. Start tables in new checks with `T` from `drv.py` |
| Rebuild after a change instead of copying files into a running container. Copies are lost or go stale, and then you test other code than you commit | Nothing. A rebuild takes seconds, because Forge is cached |
| Do not remove, rebuild or reuse a container you did not start | Nothing |
| "Turn 3" is the third trip around the table, in code, prompts and text. It is never Forge's count, which goes up for every player, and never an agent's turn in a chat. For one player's part, name the player: "P1's turn" | `table/PlayerTurn.java` counts, `tests/turns.py` checks it, and a pre-commit hook refuses Forge's `getTurn()` in other files |
| Format, lint and secrets | pre-commit, here and on GitHub |

When the user corrects you, fix the mistake and add its rule here with something that enforces it. Remove a rule once its mistake can no longer happen.
