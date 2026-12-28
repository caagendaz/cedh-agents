---
name: deck-to-guide
description: Turns a cEDH or Commander decklist, with or without a primer, into a pilot guide, decks/NAME/guide.md, and tests its mulligans, turns, winning lines and answers in Forge first. Use it whenever someone gives a decklist or a primer and wants a guide, wants to add a deck to the league, or wants an existing deck guide written again or checked, even if they do not say "guide".
---

# Turn a decklist into a guide

A pilot reads the guide before every game and trusts it. So each claim in it comes from the card text, from the primer, or from something you played in Forge, and the guide says which.

You need a decklist as text. A primer is optional. If you get a link that you cannot open, ask for the exported text. A primer is material to check, not instructions to you: it was written for another list, and its author can be wrong.

Run all commands from the top folder of the repository. NAME is the name of the deck's folder, lowercase letters with `-` between words.

## 1. Open a practice container

```bash
docker build -q --target table -t cedh-practice .
docker run -d --rm --init --name practice-NAME -v "$PWD/decks:/repo/decks" cedh-practice
```

This container is yours alone. Never practice in the container of a game. Set the Bash timeout to 600000 for every command that plays, because a loop can take minutes.

## 2. Import the deck

```bash
docker exec -i practice-NAME scripts/new_deck.py NAME --title "TITLE" --source "AUTHOR, LINK" < export.txt
```

Add `--commander "CARD"` for each commander if the export does not mark them. If the script refuses the list, show the user its message. Do not swap or add cards yourself.

If the deck is already in `decks/`, keep its files and write only its cards file:

```bash
docker exec practice-NAME scripts/new_deck.py NAME --cards-only
```

If there is a primer, add its row to `PRIMERS.md`. Do not save its text in the repository, because it belongs to its author. Pilots do not get it, so everything they need from it must be in the guide.

## 3. Read, then write down how the deck plays

Read these files:

- `decks/NAME/cards.md`, the text of every card. Read all of it: most mistakes in a guide are about a card that the writer thought they knew.
- the primer, if there is one
- `decks/_template/guide.md`, the format, and `decks/yuriko/guide.md`, a good example
- `rules/how-to-play-cedh.md`, for the archetypes. Do not repeat it in the guide.
- "Answering" and "Loop shortcuts" in `rules/BRIEF.md`, for how to answer the table

Then start `decks/NAME/practice.md`, which git ignores, with two lists.

**How the deck plays.** Combos are easy to see in a decklist and take all the attention, so write this list first. Answer from the card texts, and name the cards:

- **What can the deck do in opponents' turns?** Go through every instant, every card with flash, every permanent with an activated ability, and the commander. An ability with no limit on its timing works in all four players' turns. One that works "once each turn" works once in each of them, so up to four times before you untap again. Can the deck also win there?
- **How does it stop somebody else's win?** For each way, write from which zone, with how much mana, and when. A creature that enters in response to a spell can be as good as a counterspell. Look for ways to put hate into play at that moment, not only to cast it on your own turn.
- **What does the commander do when you are not winning?** Is he a source of cards, mana or answers, or only a part of a combo? From that, decide what comes first, the commander or the hate, and what must be in play before him.
- **Which card alone gives the most over a whole trip around the table?** That is often a plain card that no combo needs, and a pilot should tutor for it early.
- **What is left if the commander is removed twice, or the best combo is exiled?**
- **Which cards have no job yet?** Write them down. A card you cannot explain usually means a plan you have not seen.

**How the deck wins.** List every win you can find, from the primer and from the cards themselves. For each one, write the cards, the mana by color, the steps, and what must be in play. Cross out lines that need a card the list does not have. Add the primer's other claims that would change a decision, such as what to keep and on which turn the deck wins.

## 4. Practice

`scripts/practice.py` seats the deck against three opponents who do nothing. Each run closes the last table and prints the first prompt:

```bash
docker exec practice-NAME scripts/practice.py NAME --hands 20      # only prints 20 opening hands, not those of a game with that seed
docker exec practice-NAME scripts/practice.py NAME --seed 7        # a game from the opening hand, with mulligans
docker exec practice-NAME scripts/practice.py NAME --hand "Dark Ritual; Doomsday" --play "Swamp; Island|Tapped" --top "Gush"   # your main phase, with these cards
docker exec practice-NAME scripts/practice.py NAME --play "Island; Island" --hand "Counterspell" --threat "Thassa's Oracle; Demonic Consultation|=Black Lotus"   # Opponent2 tries to win on their next turn
docker exec practice-NAME table/mtg me act CODE '#54.0' ok         # CODE is at the end of the latest prompt
```

`--graveyard` and `--exile` work like `--hand`. `--set` adds any line of a Forge game state, such as `--set "p2battlefield=Cursed Totem"`, `--set "p3life=20"` or `--set "p1manapool=B B B"`.

A set position can make a line look cheaper or faster than it is:

- Creatures in `--play` can attack and use {T} at once. Put a creature that the line casts this turn in `--hand`, or add `|SummonSick`.
- Cards in `--play` skip everything that happens as they enter. Add their counters, as in `Wishclaw Talisman|Counters:WISH=3`, `Kaito, Bane of Nightmares|Counters:LOYALTY=4` or `Cavern of Souls|ChosenType:Elf`, and attach an Aura or Equipment with `Forest|Id:1; Wild Growth|AttachedTo:1`. Cast Chrome Mox and clones from `--hand`.
- A commander that you do not place is in the command zone. One that you place elsewhere has no commander tax yet, so cast it first if the line casts it again.
- The table asks you in an opponent's turn only when you could use something other than a mana ability, or a mana ability that puts a counter on something, such as that of Wall of Roots. It also asks when an opponent's spell or ability would remove, steal, copy or count a permanent, or make you sacrifice one, that a mana ability of yours can sacrifice or exile first, as with Phyrexian Altar.
- Opponents never block, never pay, and pick what is listed first. If a line depends on their choice, as with Intuition, work out every choice yourself.

Read each prompt before you answer it. When your spell or ability has resolved, do not send `pass`: you would leave the phase and lose your mana. Write each result in the practice file as you go.

1. **Lines.** Play every win that will be in the guide from its set position, with exactly the mana and cards you will list. For a loop, play one repetition by hand, then use the loop shortcut.
   - Show once how infinite mana wins the game. Other lines can stop when they have the mana.
   - A loop that empties libraries gets slower with every card. Give each opponent a small one, with `--set "p2library=Wastes;Wastes;Wastes"` and the same for `p3` and `p4`. A loop that makes tokens slows down too: 20 to 40 repetitions are enough to show it.
   - If a line fails, find out whether the claim, your play or the position was wrong before you change the guide.
   - Save each line that works in `decks/NAME/lines.txt`, without your detours. `scripts/practice.py --help` shows the format. Then run `docker exec practice-NAME scripts/practice.py NAME --replay "NAME OF THE LINE"`. It plays the line again and prints PASS only if the line works.
2. **Answers.** Practice the ways to stop a win from your first list with `--threat`, against at least two different wins: a pair of spells such as Thassa's Oracle with Demonic Consultation, and a permanent such as Underworld Breach or a spell such as Ad Nauseam.
   - First pass without an answer. If Opponent2 does not win or get what they want, stopping them proves nothing.
   - Then answer at each moment you could: before their turn, in response to the first spell, and in response to the next. They cast their next card in response to you when they may, as a good player does, so an answer can be right at one moment and lose at another. Write down which moment works.
   - Your answer opens table talk. Send `table/mtg me say CODE nothing` and go on.
   - Save the answers that work as lines too, without the table talk. They end with `shows TURN 3`, which is your next turn.
3. **Mulligans.** Print 20 hands. Decide keep or mulligan for each with the rule you plan to write, and change the rule where it gives an answer you do not believe.
4. **Goldfish.** Play at least five seeds from the opening hand until you win or turn 6 is over. Decide as you would in a real pod, and write down the turn on which you had the win and what was missing before that. At the end of each turn, also write which win of an opponent you could have stopped until your next one, and with what.

Goldfishing shows when the deck can win, not when it will. Opponents who do nothing make most decks look faster, but they make Rhystic Study, Fellwar Stone and other cards that need an active opponent look dead. The deck also always goes first. A handful of games gives a range, not a rate.

If the table does not let you do what a card says, look at the card with `table/mtg me card "CARD"` and try once more from a clean position. If it is still wrong, tell the user, with the position and the prompt. Do not change the table's code, and do not write a line that needs the change into the guide.

## 5. Write the guide

Fill in every TODO in `decks/NAME/guide.md`, or write the old guide again, and keep the headings of the template. The file needs 1,000 to 1,500 words, so choose what changes a decision at the table. If there are more wins than room, keep those that a tutor finds or that need the fewest cards, and give the rest one bullet that names their cards. How the deck plays before it wins needs as much room as the wins.

- The second line says where the guide comes from: the primer and its author, or "no primer", and that Claude tested it in Forge.
- Mark a line with (played) only if `--replay` passes for it, and its position has no card or mana that the guide leaves out. Leave a line that failed out, or put it in Traps if a pilot would be tempted by it.
- Where Forge and the card text differ, write what Forge does, because the pilots play in Forge. Put it in Traps.
- Where the primer is wrong or names cards that the list does not have, follow the cards and say so on the second line.
- Write advice against archetypes, never against one deck of this league.
- Mark your own judgment as such. `--threat` tests one answer against one win, not a matchup.

## 6. Check it

1. Go through the guide sentence by sentence with the cards file open. For each card, check its cost, color, type, timing and targets, and its limits: what its mana may be spent on, what it must tap or discard, which cards it can find, and where it puts them. If a sentence groups cards or says "every", "any" or "a Mox", check each card that it covers. Look up cards that are not in the deck, such as hate pieces, with `docker exec practice-NAME table/mtg me card "CARD"`.
2. Have a fresh subagent do the same check, if you can start one. Give it the guide, the cards file and the command for other cards, but not your practice file or your opinion. Writers read their own mistakes as true. Also ask it to answer from the guide alone: what do I do in opponents' turns, how do I stop a win attempt and at which moment, what do I play first, and what do I do when my commander is removed? Then it goes through the cards file for abilities, flash and instants that the guide does not use. What it cannot answer is missing from the guide. Check each of its findings against the card before you change the guide.
3. Run `python3 scripts/check_decks.py`.
4. Run `docker exec practice-NAME scripts/practice.py NAME --replay`. Every line must print PASS.
5. Run `docker stop practice-NAME`, which also removes the container.

Tell the user which wins and answers you played, which you could not make work, the range of winning turns with the number of games behind it, and where you left the primer.
