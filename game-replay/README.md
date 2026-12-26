# cEDH replay viewer

A log-driven, four-seat post-game reconstruction. The parser reads authorized local logs; it does not run games or write to the source directory.

## Build a replay

Requires Python 3.10+; no Python package dependencies.

```powershell
python parse_replay.py PATH_TO_GAME_DIRECTORY --output public-replay-data.json --public
python build_replay.py public-replay-data.json game-replay-public.html
```

Open the HTML file in a modern desktop browser. It is self-contained and does not need a web server. Use Play, pause, frame stepping, the timeline and speed controls. Hover or focus a card to inspect the captured description. Enable voice to hear verbatim captured table talk; captions work without voice support.

For personal post-game analysis only, omit `--public` to generate a private replay. It may include hidden hand snapshots and explicitly logged decision notes; even when hands are hidden in the viewer, the private HTML contains those data. Never publish or commit it. Private decision narration requires a locally supported speech synthesis voice; it is skipped rather than sent to a remote voice service.

## Accuracy

Frames follow decision-point observations, not every engine action. Unsampled intervals hold last observed state; carried-forward hands are marked as potentially stale. Life totals at the end can be last observed rather than zero when seats lose through empty libraries. Captured public engine lines use the first timestamp at which they were observed, rather than a guessed exact execution time. Card tiles use text from authorized logs, not official card artwork.

At higher playback speeds, queued speech may trail the board; use 1x for dense dialogue. No audio was recorded during the original match. Voice availability varies with installed browser speech voices.

## Privacy and review

Publish only source code and inspected public-safe exports. The public mode masks all hand identities, removes private decision speech/events, and restricts card references to public observations. Audit any future game's unusual hidden zones before sharing.

Game 9001 validation: 415 private frames (354 sampled); public 379 frames; 13 public table-talk cues, 42 privately logged decision cues; final result Kinnan wins turn 7, seed 42. This initial prototype has browser checks for card inspection, snapshot stepping, end-of-game display, and voice toggle; live audio playback across browsers remains to be tested.
