# Third-party material

**Forge.** The `Dockerfile` downloads [Forge](https://github.com/Card-Forge/forge), which is licensed under GPL-3.0. No Forge code or data files are in this repository, except the few lines that the patches in `forge-patches/` change and quote. Those patches are under GPL-3.0 too. We compared our Java files with Forge's source at the pinned commit and found no copied passages, only short common idioms.

`MtgTable.java` and the two Java probes in `records/` are our own source, under MIT, but they call and extend Forge classes. If you distribute a compiled program that combines them with Forge, such as the Docker image, the GPL-3.0 terms apply to that combined program.

**Magic: The Gathering.** Card names, and card text that appears in logs and guides, belong to Wizards of the Coast. The MIT license does not cover them. This is unofficial Fan Content permitted under the Fan Content Policy. Not approved/endorsed by Wizards. Portions of the materials used are property of Wizards of the Coast. ©Wizards of the Coast LLC.

**Decklists.** Each file in `league/decks/` names its source where we know it. The Winota list was built by Claude.

**Primers.** Some guides draw on primers written by other players. The primers are not included. See [PRIMERS.md](PRIMERS.md).
