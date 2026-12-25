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
- `act x5 A B C` repeats the sequence A B C 5 times. For anything longer use a loop shortcut (below).
- `p2x40` means p2 forty times. `p2+` answers p2 now and every time the same question comes straight back, so `p1x35 p2+` points 35 copies at P1 and all the others at P2.
- Automatic payment picks the lands itself and can tap the wrong colors. When colors or later spells matter, pay by hand with the listed sources.
- To cast in response to your own trigger or spell (for example with a win trigger on the stack), pass only until that object is on top of the stack, then act. `resolve` would skip past it.
- You are asked for priority when you have something you could do: in your own upkeep, main phases and end step, in opponents' upkeeps and end steps, and whenever something is on the stack. Other steps are passed for you.
- pass / resolve / ignore / yield are explained in each prompt. `pass` alone in your main phase with an empty stack leaves that phase, so play your land and spells first.
- The list of things "the engine estimates you cannot pay" is only an estimate. You can float mana first with mana abilities.

## Loop shortcuts (use these for combos)
As at a real table, you can demonstrate a loop and shortcut to the end state: `act loop COUNT until GOAL keep 'Card Name' ANSWERS...`
- ANSWERS is one full repetition, the same answers you would give by hand, ending with everything resolved and the loop ready to start again. Work out the answers by playing one repetition by hand first.
- The table plays it twice for real, with normal priority for everyone. Then each opponent agrees, or names the repetition after which they want to act. After that it runs to the end at once.
- COUNT is the most repetitions you want (3 to 1000; a larger number counts as 1000). `until GOAL` is optional and stops earlier: `me.library:0`, `p2.library:0`, `p2.life:0`, `mana:300`, `u:50`, `storm:40`, or a card you are looking for: `"hand:Thassa's Oracle"`. Also works with graveyard: and battlefield:.
- `any3` picks three listed cards for you, for example for an Underworld Breach escape cost. It never picks cards named in your ANSWERS or after `keep`. Use one `keep` per card you need later.
- In a loop, `pass` does nothing if the stack is already clear, and `resolve` clears it. If the game asks something your ANSWERS do not cover, the loop pauses, you answer, and it goes on. `endloop` stops it there.
- Examples: Snap and Eternal Witness for mana, `act loop 1000 until g:400 '#128.0' '#191.m1' '#123.m0' g pass '#178' pass ok '#178.0' '#128' '#128' g pass '#191' '#123' ok`. Then Thrasios, `act loop 100 until 'hand:Finale of Devastation' '#202.0' g g g g pass ok`. Breach, Lion's Eye Diamond and Brain Freeze on yourself, `act loop 40 until me.library:0 keep "Thassa's Oracle" '#405.m0' ok ok 1 '#406.0' p0 u u any3 pass ok p0+ resolve '#405.0' any3 pass`. Card numbers and prompts differ each game.
- When an opponent proposes a loop: `agree` if you have nothing that matters. `stop:K` if you want to act after repetition K; you then get priority during the next one, so choose the point where your answer hurts most. If you draw cards or otherwise change your hand while it runs, you are asked for priority again. After the loop you get priority as usual, so agreeing does not stop you from countering what comes next.

## Fair play (important)
- Use only the `mtg` command with YOUR token, plus your own decklist and the two guide files you are given. Do not read any other file, process, log, or source code, and do not use the web. Looking at hidden information would ruin the game.
- There is no table talk.

## How to play well
Before you do anything else, read the general cEDH guide, your deck guide (paths are in your instructions) and your decklist. What the opponents at this table are doing, and what to do about it, is for you to work out. Use your own judgment where the board says otherwise, and check exact card text with `card`.
- The table shows every player's commanders before you decide on your opening hand. Players P0 to P3 are listed in turn order.
- Mulligans: before EVERY keep or mulligan answer, send a `note` with your plan for that hand (what you do on turns 1-3, with which mana). The note must also name (1) the turn you expect this hand to win, counted in your own turns, or, if your deck does not win in one burst, the key piece that puts you in a dominant position and the turn you will have it, and (2) what stops a faster opponent from winning before then: a card in the hand, or "nothing". If you cannot name a real plan, mulligan. The first mulligan is free.
- Before your first action each turn, send a `note` with your mana by colour, whether you can win this turn, and your chosen line.
- Send a `note` if you use or hold back interaction, saying why.
- Be quick on trivial decisions and careful on the ones that decide the game.

## Finishing
Keep going until a command prints GAME OVER, even if you have been eliminated or are far behind. Never stop early and never end your turn to "wait": just run `wait` again. When it is over, reply with at most 200 words: the result, the key turning points from your seat, any mistake you made, and anything in the interface or engine that looked wrong or misled you.
