# cEDH replay viewer

A log-driven, four-seat post-game reconstruction. The parser reads authorized local logs; it does not run games or write to the source directory.

## Public replay: build, open, and share

Requires Python 3.10+; no Python packages.

```powershell
python parse_replay.py PATH_TO_GAME_DIRECTORY --output public-replay.json
python build_replay.py public-replay.json game-replay-public.html
```

Double-click the HTML file to open it in a modern browser. It contains the viewer, replay data and speech controls; you do not need a server. Click **Save HTML** in the public replay to download a copy. Send the public HTML as an attachment, or upload that single file to a static site (such as GitHub Pages) and share its URL according to that host's access settings. The viewer does not publish or create a public link automatically. Inspect a public export before distributing it.

- Play/pause, speed and frame stepping replay the observed game.
- Hover over or keyboard-focus any card to enlarge its name and recorded rules; click/tap to pause and pin the larger view. Escape or Close dismisses a pinned view. Graveyards and exile are inspectable too.
- The stack shows order, controller, object ID and full text, with previous/next stack navigation. Recent casts and resolutions include public engine events first seen in transcript summaries, even if no sampled stack contained the object.
- Enable voice to hear captured table talk. Captions work without voice support. No original spoken audio was recorded.
- The public export intentionally contains no private hand identities or decision narration. It shows recorded hand sizes instead.

## One-click publishing and public URL

The publisher uses a **separate, public GitHub Pages repository you control** and your existing GitHub CLI login. It never publishes from the default branch or sends a private replay.

One-time setup:

1. Create or select a dedicated public repository specifically for public replays (e.g. `yourname/cedh-replays`). Create a `gh-pages` branch with an initial `index.html` and a `.nojekyll` file.
2. In that repository's **Settings → Pages**, select **Deploy from a branch**, `gh-pages`, and `/ (root)`. See [GitHub's Pages setup guide](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site).
3. Install GitHub CLI if necessary and run `gh auth login`. The publisher does not ask for or store your access token. You need permission to write to the Pages branch.

For each new public replay:

```powershell
python parse_replay.py PATH_TO_GAME_DIRECTORY --output public-replay.json
python publish_replay.py public-replay.json --repo YOURNAME/cedh-replays
```

This opens a loopback-only local publishing dashboard with a public-safe preview. Review the replay, click **Publish replay**, confirm that anyone may view it, and click **Copy public link** when the upload completes. GitHub Pages may take a few minutes to deploy. The hosted replay itself also has a **Copy link** button. Recipients can open the link in a regular browser without being invited to a private repository. The command blocks private-postgame JSON, validates and rebuilds the public export, never overwrites a replay by default, and only sends the generated public HTML to the selected `gh-pages` branch. It does not enable Pages or create repositories automatically. Press Ctrl+C in the launcher to stop the local dashboard. Use `--cli` for terminal-only confirmation, `--preview-only` for an upload-free validation, and `--replace` only if intentionally replacing a previously published replay.

**Important:** public hosting is a disclosure to anyone, not merely people with the URL. Review the public export and ensure public table talk and game metadata are appropriate to distribute. Do not upload private HTML; private hands remain available in the separate local replay. Public replay files can persist in Git history even after deletion.

## Optional card artwork

Use a local **Oracle Cards** or **Default Cards** bulk JSON file from [Scryfall bulk data](https://scryfall.com/docs/api/bulk-data) to add thumbnail and zoom artwork:

```powershell
python build_replay.py public-replay.json game-replay-public.html --card-bulk PATH_TO_BULK_JSON
```

The builder matches only replay card names and embeds Scryfall CDN URLs, not the entire catalog. Enable **Images** in the viewer to permit third-party image requests. Without bulk data, only an explicitly clicked/pinned card requests its image by exact name (a hovered card uses the logged text only). Artwork may differ from the actual printing. Unknown cards and unattributed triggers remain text-only; failed image requests fall back to the logged text. The image service needs internet; playback, inspection, hand visibility and the public HTML download work offline. Card image requests can reveal card names to the external image provider. Leave images disabled if that is undesirable.

## Private poker-table-style replay

For local post-game analysis:

```powershell
python parse_replay.py PATH_TO_GAME_DIRECTORY --private --output private-replay.json
python build_replay.py private-replay.json game-replay-private.html
```

Click **Show hands** to reveal logged hands for each seat. Each hand is labelled observed, last seen (with timestamp; may be stale), or unavailable. Unknown-card placeholders do not imply actual card identity. The private HTML contains hand identities and explicit logged decision notes whether or not they're visible in the interface. **Do not publish, commit, or send the private replay outside an authorized audience.** Save HTML is intentionally unavailable in this mode; build an independent public export instead. Private decision narration uses local browser voices only.

## Accuracy and privacy

Frames are sampled at decision-points, not every engine action. Unsampled intervals hold the latest observation. A stack shown as empty is empty in the recorded observation, not necessarily throughout an unsampled interval. Captured engine events are labelled by first observation, not guessed action execution time. The parser avoids treating a targeted card as the source of a stack ability; image matching is exact. Final life totals can be last observed rather than zero when seats lose through empty libraries.

The public parser excludes hand identities, private decision speech/events, and hand-only reference entries. The standalone builder re-applies a public schema allowlist, removes hidden details/IDs, strips unknown metadata and rejects unknown privacy modes and invalid timestamps. These protections are not proof that arbitrary or novel log formats are safe to publish. Use the parser on authorized inputs and audit unusual hidden zones, embedded phrases or logs before sharing. The repository should contain source and synthetic tests only, not private snapshots or generated private HTML.

Run regression tests with `python -m unittest discover -s . -p test_replay.py` in this directory. No game or network is started by the tests.
