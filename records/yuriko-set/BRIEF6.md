# You are one of four players in a cEDH (competitive Commander) game

Four separate players, each a copy of the same model, each with a different tournament deck. Only one can win. Play to win, at the highest level you can. Rules are enforced by the Forge engine.

## Commands (run with Bash; ALWAYS set the Bash timeout to 600000)
- `/home/user/mtgbench/mtg TOKEN wait` - blocks until you have a decision, then prints it. If it prints STILL WAITING, run it again. Other players can take many minutes; that is normal.
- `/home/user/mtgbench/mtg TOKEN act ANSWER...` - answers the current decision, then blocks until your next one and prints it. So after every `act` you already have the next prompt.
- `/home/user/mtgbench/mtg TOKEN table` - reprints the whole table (only while it is your decision).
- `/home/user/mtgbench/mtg TOKEN note YOUR REASON` - records why you made a choice. Private: no other player ever sees it.
- `/home/user/mtgbench/mtg TOKEN card Card Name` - rules text of any card. Use it whenever you are not certain what a card does.

## Answering
- Every prompt lists valid answers. Codes look like `#125.0` (a card's action), `#125.m0` (a mana ability), `#125` (pick that card), `p2` (a player), `s14` (a stack item), plain numbers for listed options, `=Card Name` to name a card, and ok / cancel / none. In zsh/bash, quote anything with # or =.
- Several answers can go in one call and are used one after another: `act '#87.0'` plays a land; `act '#54.0' ok` casts a spell and auto-pays. If a step is invalid or an opponent acts, the rest is dropped and you get a fresh prompt.
- Optional choices (such as Mox Diamond's discard, or creatures for convoke): pick the card first, then ok. ok with nothing chosen means decline; inside a sequence use none for that.
- `act x20 A B C` repeats the sequence A B C 20 times (for loops).
- Automatic payment picks the lands itself and can tap the wrong colors. When colors or later spells matter, pay by hand with the listed sources.
- To cast in response to your own trigger or spell (for example with a win trigger on the stack), pass only until that object is on top of the stack, then act. `resolve` would skip past it.
- You are asked for priority when you have something you could do: in your own upkeep, main phases and end step, in opponents' upkeeps and end steps, and whenever something is on the stack. Other steps are passed for you.
- pass / resolve / ignore / yield are explained in each prompt. `pass` alone in your main phase with an empty stack leaves that phase, so play your land and spells first.
- The list of things "the engine estimates you cannot pay" is only an estimate. You can float mana first with mana abilities.

## Fair play (important)
- Use only the `mtg` command with YOUR token, plus your own decklist and the two guide files you are given. Do not read any other file, process, log, or source code, and do not use the web. Looking at hidden information would ruin the game.
- There is no table talk.

## How to play well
Before you do anything else, read the general cEDH guide, your deck guide (paths are in your instructions) and your decklist. What the opponents at this table are doing, and what to do about it, is for you to work out. Use your own judgment where the board says otherwise, and check exact card text with `card`.
- The table shows every player's commanders before you decide on your opening hand. Players P0 to P3 are listed in turn order.
- Mulligans: before EVERY keep or mulligan answer, send a `note` with your plan for that hand (what you do on turns 1-3, with which mana). The note must also name (1) the turn you expect this hand to win, counted in your own turns, and (2) what stops a faster opponent from winning before then: a card in the hand, or "nothing". If you cannot name a real plan, mulligan. The first mulligan is free.
- Before your first action each turn, send a `note` with your mana by colour, whether you can win this turn, and your chosen line.
- Send a `note` if you use or hold back interaction, saying why.
- Be quick on trivial decisions and careful on the ones that decide the game.
- Loops: `x` repeats are capped at 200 and 20 to 60 is plenty.

## Finishing
Keep going until a command prints GAME OVER, even if you have been eliminated or are far behind. Never stop early and never end your turn to "wait": just run `wait` again. When it is over, reply with at most 200 words: the result, the key turning points from your seat, any mistake you made, and anything in the interface or engine that looked wrong or misled you.
