# Guide study

Do Haiku pilots play differently when they get both the guides and the primer of their deck? Two setups with a fixed seed, decks and seats are played six times each, and then six times more. In every game two seats read the guides and the primer. The other two read only the primer in games 1 to 12, and only the guides in games 13 to 24. `run.py` has the schedule.

The seed fixes the first seven cards of every player and the first order of each library. All players share one stream of random numbers, so a different mulligan or search changes the later shuffles.

1. Put the primers into `league/primers/DECK/1.txt`, `2.txt` and so on. Git ignores them, because the texts belong to their authors.
2. `python3 records/guide-study/run.py 0` plays the practice game.
3. `python3 records/guide-study/run.py --tables 6` plays games 1 to 24. Run it again for games without a result. A long Kinnan loop can fill a table's memory: start the container with `TABLE_HEAP=2g`.
