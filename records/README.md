# Records of our own games

**The games are in [gamelogs](https://github.com/feimaomiao/gamelogs/tree/main/records),** in folders of the same names: logs, results, seating, and what lay next to them. Here are the decks, guides, code, notebooks and reports from that time.

These files are kept as they were used, so their scripts and briefs still contain paths from our machine, and some name logs that are now in gamelogs. To run the benchmark, use the folders at the top of the repository instead.

`transcript.log` has everything, including hidden hands, each question a player was asked, the answers, and the private notes marked `REASON`. `game.log` is Forge's public log. `talk.log` is the table talk.

The table used to count every player's turn, so turn numbers in these logs and results are about four times too high. Turn 15 in a log is turn 4 in the rest of this repository.

| Folder, here or in gamelogs | Games | What it was |
|---|---|---|
| `first-game/` | 1 | First test, with average decklists |
| `edhtop16-decks/`, `game-2/` | 2 | Tournament decklists and first guides |
| `game-3-decks/`, `game-3/` | 3 | Guides based on primers |
| `game-4-decks/`, `game-4/` | 4 | Seats rotated |
| `rotation-1/` | 4 replay, 5 to 7 | Shared general guide added |
| `rotation-2/` | 8 to 11 | New seating |
| `rotation-3/` | 12, 13 | Mulligan notes required. Game 12 was stopped on turn 4 |
| `yuriko-set/` | 16 to 25 | Yuriko replaces Kinnan |
| `league/` | 26 to 43 | Notebooks that last between games. Games 34, 35, 42 and 43 were cut off and do not count |
| `sixth-deck/` | Test 1 and 2 | Winota's test games, outside the standings |

Folders that start with `void-` hold games with an interface fault. Games 14 and 15 were never played.

The other folders are stages of the work: `combo-shortcuts/`, `table-talk/` and `takebacks/` are versions of the table, `guides-v2/` is a guide rewrite, `yuriko-primer/` has two models' reviews of a primer, `notebooks/` is a page of notes from the early games, and `feasibility/` and `rl-feasibility/` are first experiments with Forge.

## Versions

| Games | Forge commit |
|---|---|
| 1 to 13 | `0a1e23d17a47900c3923b0b892ab0bcd6368531a` |
| 16 to 25 and 36 to 41 | `9a6467e9bc2bc3fc3924d0d9d2bef631f8d950a6` |

Games 26 to 33 came after the move to the second commit, but we did not confirm it for them separately. Their table had no takebacks. Games 36 to 41 used the table in `table/`. Forge was not patched. Our own table program changed between the earlier games, and the saved copies are not exact snapshots for each game.

In games 36 to 39 the decks were drawn purely at random. From game 40 the decks with the fewest games came first, which is what `scripts/draw.py` does.

## Left out or changed

- Primers written by other people, including the copies inside two files in `league/briefs/`.
- The username of the project owner, which was in some decklist notes.
- Scripts that only built our report pages, and duplicate copies of some logs.
