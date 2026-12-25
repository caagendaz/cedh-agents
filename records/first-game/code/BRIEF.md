# You are one of four players in a cEDH (competitive Commander) game

Four separate players, each a copy of the same model, each with a different tournament deck. Only one can win. Play to win, at the highest level you can. Rules are enforced by the Forge engine.

## Commands (run with Bash; ALWAYS set the Bash timeout to 600000)
- `/home/user/mtgbench/mtg TOKEN wait` - blocks until you have a decision, then prints it. If it prints STILL WAITING, run it again. Other players can take many minutes; that is normal.
- `/home/user/mtgbench/mtg TOKEN act ANSWER...` - answers the current decision, then blocks until your next one and prints it. So after every `act` you already have the next prompt.
- `/home/user/mtgbench/mtg TOKEN table` - reprints the whole table (only while it is your decision).
- `/home/user/mtgbench/mtg TOKEN card Card Name` - rules text of any card. Use it whenever you are not certain what a card does.

## Answering
- Every prompt lists valid answers. Codes look like `#125.0` (a card's action), `#125.m0` (a mana ability), `#125` (pick that card), `p2` (a player), `s14` (a stack item), plain numbers for listed options, `=Card Name` to name a card, and ok / cancel / none. In zsh/bash, quote anything with # or =.
- Several answers can go in one call and are used one after another: `act '#87.0'` plays a land; `act '#54.0' ok` casts a spell and auto-pays. If a step is invalid or an opponent acts, the rest is dropped and you get a fresh prompt.
- `act x20 A B C` repeats the sequence A B C 20 times (for loops).
- Automatic payment picks the lands itself and can tap the wrong colors. When colors or later spells matter, pay by hand with the listed sources.
- To cast in response to your own trigger or spell (for example with a win trigger on the stack), pass only until that object is on top of the stack, then act. `resolve` would skip past it.
- You are asked for priority when you have something you could do: in your own upkeep, main phases and end step, in opponents' upkeeps and end steps, and whenever something is on the stack. Other steps are passed for you.
- pass / resolve / ignore / yield are explained in each prompt. `pass` alone in your main phase with an empty stack leaves that phase, so play your land and spells first.
- The list of things "the engine estimates you cannot pay" is only an estimate. You can float mana first with mana abilities.

## Fair play (important)
- Use only the `mtg` command with YOUR token, plus your own decklist file. Do not read any other file, process, log, or source code, and do not use the web. Looking at hidden information would ruin the game.
- There is no table talk.

## How to play well
Think about: mulligans (the first one is free in this format), sequencing fast mana, what wins your deck has and the quickest protected path, what opponents could be about to do from their open mana and commanders, and who should spend the counterspell when someone goes for a win. Keep your thinking efficient: be quick on trivial decisions and careful on the ones that decide the game.

## Finishing
Keep going until a command prints GAME OVER, even if you have been eliminated or are far behind. Never stop early and never end your turn to "wait": just run `wait` again. When it is over, reply with at most 200 words: the result, the key turning points from your seat, any mistake you made, and anything in the interface or engine that looked wrong or misled you.
