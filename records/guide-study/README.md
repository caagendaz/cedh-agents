# Guide study

Do Haiku pilots play differently when they get the guides as well as the primer of their deck? Two setups with a fixed seed, decks and seats are played six times each. In every game two seats read the guides and the primer, and two read only the primer. `run.py` has the schedule.

The seed fixes the first seven cards of every player and the first order of each library. All players share one stream of random numbers, so a different mulligan or search changes the later shuffles.

1. Put the primers into `league/primers/DECK/1.txt`, `2.txt` and so on. Git ignores them, because the texts belong to their authors.
2. `python3 records/guide-study/run.py 0` plays the practice game.
3. `python3 records/guide-study/run.py --tables 6` plays games 1 to 12. Run it again for games without a result.
