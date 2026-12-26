"""shorten.py : checks what scripts/shorten.py keeps of a small game written by hand. Needs no container."""

import lzma
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ok = []

LONG = "Kinnan, Bonder Prodigy (403) - " + "x" * 200

TRANSCRIPT = f"""\
[   2.4] P0 ASKED (BlueFarm)
    --- TABLE ---
    TURN 0 - active: P-1 - pregame
    P0 (YOU) BlueFarm | life 40 | hand 3 | library 91 | command zone: Kraum, Ludevic's Opus#99
    P1 Kinnan | life 40 | hand 2 | library 92 | command zone: Kinnan, Bonder Prodigy#403 (tax 2)
    YOUR HAND: Otawara, Soaring City#62, Lim-Dûl's Vault#33 {{U}}{{B}}, Walking Ballista#15 {{X}}{{X}}
    CARD TEXT (first time seen):
      Otawara, Soaring City | Legendary Land | {{T}}: Add {{U}}.
    --- DECISION 1 ---
    BlueFarm, you are going first! / Do you want to keep your hand?
      ok = Keep
      cancel = Mulligan

[  29.2] P0 REASON: Two lands and a Vault. Keep.
[  29.5] P0 ANSWERED ok
[  29.6] PACE decision seat=P0 wall_ms=27100 prompt=InputConfirmMulligan
[  30.0] P0 ASKED (BlueFarm)
    --- DECISION 2 ---
    You have priority.
      #62.0  Play land Otawara, Soaring City
      #15.0  Cast Walking Ballista {{cost: {{X}}{{X}}}} - something
      pass = pass priority once (moves to the next step) | yield = pass until this player's turn ends

[  31.0] P1 ASKED TO TALK (Kinnan)
    --- TABLE ---
    P1 (YOU) Kinnan | life 40 | hand 2 | library 92
    YOUR HAND: Clever Impersonator#54 {{2}}{{U}}{{U}}, Mountain#7
    --- TABLE TALK --- the game is paused; 9:00 left to talk about this interaction.
      say "TEXT" = answer the table

[  32.0] TALK P1 Kinnan: "Nobody is an archenemy yet."
[  32.5] P0 ASKED TO TALK (BlueFarm)
    --- TABLE TALK --- the game is paused; 8:59 left to talk about this interaction.
      say "TEXT" = answer the table

[  33.0] P0 ANSWERED #15.0 #15.0 #62.m0 0 ok p1 #999
[  34.0] P0 ASKED (BlueFarm)
    --- TABLE (changed parts only) ---
    P0 (YOU) BlueFarm | life 40 | hand 2 | library 91
       board: (hidden)#80 2/2, Walking Ballista#15 1/1[sick,1 +1/+1], Utopia Sprawl#9[on #62,chosen [white]], Sol Ring#8[T]
       lands: Otawara, Soaring City#62[T]
       exile: (hidden), Snapback#70
    YOUR HAND: Lim-Dûl's Vault#33 {{U}}{{B}}
    !! 'ok' is not available now. Dropped the rest of your sequence: p1 #999
    --- DECISION 3 ---
    Select a card from your library
      0: Forest #154
      1: Island #155
    Answer with one number.

[  35.0] P0 ANSWERED 1 0 #9 #8.m0 #80
[  36.0] P0 ASKED (BlueFarm)
    YOUR HAND: Lim-Dûl's Vault#33 {{U}}{{B}}
    --- DECISION 4 ---
    How many cards do you want to look at?
    Answer with one whole number from 0 to 3.

[  37.0] P0 ANSWERED 1
[  38.0] P1 ASKED (Kinnan)
    --- TABLE (changed parts only) ---
    P1 (YOU) Kinnan | life 40 | hand 1 | library 92
       board: Sol Ring#54[copy]
    YOUR HAND:{" "}
    --- DECISION 1 ---
    {LONG}
      0 Ad Nauseam; 1 Birgi, God of Storytelling; 2 Mountain
    Answer with 1 to 2 numbers joined by commas, no spaces (e.g. 0,2).

[  39.0] P1 ANSWERED 1,2 #54.m0 =Pact of 7 #54
[  40.0] P1 ASKED (Kinnan)
    !! Engine error: java.lang.IllegalStateException
    at forge.game
    --- DECISION 2 ---
    Select target spell
      s22 Demonic Consultation (21) - BlueFarm names a card.
      #70 Snapback #70 (Exile, BlueFarm)
      p0 BlueFarm
      cancel = do not pay (a spell or ability you are casting is taken back)

[  41.0] P1 TIMED OUT; harness gave the default answer
[  42.0] P1 ASKED (Kinnan)
    --- DECISION 3 ---
    Select target spell
      s22 Demonic Consultation (21) - BlueFarm names a card.
      cancel = do not pay (a spell or ability you are casting is taken back)

[  43.0] P1 ANSWERED cancel cancel s22 #70
[  44.0] LOOP P0 proposed until p1.life:0 max 40: #15.0 p1 | everyone agreed
[  45.0] TAKEBACK of Snapback by P0 restored in 12 ms
[  46.0] CHECK FAILED for the cost of Snapback: java.lang.NullPointerException
[  47.0] HARNESS ERROR P1: java.lang.RuntimeException: first line
second line
[  48.0] SOMETHING NEW that nobody has heard of
  with a second line
[1049.0] GAME OVER Winner: BlueFarm Turn 2.
OUTCOME P0 BlueFarm: win

P0 BlueFarm: decisions 4, tokens executed 9, timeouts 0

"""

SHORT = f"""\
[   2.4] P0 HAND: Otawara, Soaring City; Lim-Dûl's Vault; Walking Ballista
[  29.2] P0 REASON: Two lands and a Vault. Keep.
[  29.5] P0: BlueFarm, you are going first! / Do you want to keep your hand? -> ok [Keep]
[  31.0] P1 HAND: Clever Impersonator; Mountain
[  32.0] TALK P1 Kinnan: "Nobody is an archenemy yet."
[  33.0] P0 -> #15.0 [Cast Walking Ballista] #15.0 [Walking Ballista] #62.m0 [Otawara, Soaring City] 0 ok p1 [Kinnan] #999
[  34.0] P0 !! 'ok' is not available now. Dropped the rest of your sequence: p1 #999
[  34.0] P0 HAND: Lim-Dûl's Vault
[  35.0] P0: Select a card from your library -> 1 [Island #155] 0 #9 [Utopia Sprawl] #8.m0 [Sol Ring] #80
[  37.0] P0: How many cards do you want to look at? -> 1
[  38.0] P1 HAND: empty
[  39.0] P1: Kinnan, Bonder Prodigy (403) - {"x" * 129}… -> 1,2 [Birgi, God of Storytelling; Mountain] #54.m0 [Sol Ring] =Pact of 7 #54
[  40.0] P1 !! Engine error: java.lang.IllegalStateException
at forge.game
[  41.0] P1 TIMED OUT; harness gave the default answer
[  43.0] P1: Select target spell -> cancel [do not pay] cancel s22 [Demonic Consultation (21) - BlueFarm names a card.] #70 [Snapback]
[  44.0] LOOP P0 proposed until p1.life:0 max 40: #15.0 p1 | everyone agreed
[  45.0] TAKEBACK of Snapback by P0 restored in 12 ms
[  46.0] CHECK FAILED for the cost of Snapback: java.lang.NullPointerException
[  47.0] HARNESS ERROR P1: java.lang.RuntimeException: first line
second line
[  48.0] SOMETHING NEW that nobody has heard of
  with a second line
[1049.0] GAME OVER Winner: BlueFarm Turn 2.
OUTCOME P0 BlueFarm: win

P0 BlueFarm: decisions 4, tokens executed 9, timeouts 0

"""

GAME = """\
MULLIGAN: BlueFarm has kept a hand of 7 cards
TURN: Turn 1 (BlueFarm)
PHASE: BlueFarm's Upkeep step
PHASE: BlueFarm's Main phase, precombat
LAND: BlueFarm played Otawara, Soaring City (62)
PHASE: BlueFarm's Declare Attackers Step
INFORMATION: TALK P1 Kinnan: "PHASE: and TURN: are only words here"
PHASE: BlueFarm's End step
TURN: Turn 1 (Kinnan)
PHASE: Kinnan's Main phase, precombat
INFORMATION: Lim-Dûl's Vault looks at five cards
STACK_ADD: BlueFarm cast Lim-Dûl's Vault
PHASE: Kinnan's End step
GAME_OUTCOME: BlueFarm has won
"""

SHORT_GAME = """\
MULLIGAN: BlueFarm has kept a hand of 7 cards
TURN: Turn 1 (BlueFarm)
PHASE: BlueFarm's Main phase, precombat
LAND: BlueFarm played Otawara, Soaring City (62)
TURN: Turn 1 (Kinnan)
PHASE: Kinnan's Main phase, precombat
INFORMATION: Lim-Dûl's Vault looks at five cards
STACK_ADD: BlueFarm cast Lim-Dûl's Vault
PHASE: Kinnan's End step
GAME_OUTCOME: BlueFarm has won
"""

RESULT = "Winner: BlueFarm Turn 1.\nKinnan has lost because life total reached 0\n"


def check(n, c, x=""):
    ok.append(bool(c))
    if not c:
        print("BAD", n, str(x)[-1200:], flush=True)


def run(script, *folders):
    command = [sys.executable, ROOT / "scripts" / script, *folders]
    r = subprocess.run(command, capture_output=True)
    return r.returncode, r.stdout + r.stderr


def files(folder):
    return {p.name: p.read_bytes() for p in folder.iterdir()}


def same_lines(name, got, want):
    got, want = got.decode("utf-8").split("\n"), want.split("\n")
    differ = [f"\n  got  {g}\n  want {w}" for g, w in zip(got, want) if g != w]
    check(name, got == want, "".join(differ) or f"{len(got)} lines, not {len(want)}")


with tempfile.TemporaryDirectory() as temp:
    source, target = Path(temp, "out"), Path(temp, "short")
    source.mkdir()
    target.mkdir()

    def shorten(transcript):
        (source / "transcript.log").write_bytes(transcript.encode())
        return run("shorten.py", source, target)

    whole = TRANSCRIPT.encode()
    (source / "game.log").write_bytes(GAME.encode())
    code, text = shorten(TRANSCRIPT)
    check("a finished game is shortened", code == 0, text)
    first = files(target)
    names = {"transcript-full.log.xz", "transcript.log", "game.log"}
    check("only the three logs are written", set(first) == names, set(first))
    check(
        "the source is not touched",
        files(source) == {"transcript.log": whole, "game.log": GAME.encode()},
    )
    check(
        "the whole transcript comes back", lzma.decompress(first["transcript-full.log.xz"]) == whole
    )
    same_lines("the short transcript", first["transcript.log"], SHORT)
    same_lines("the short game log", first["game.log"], SHORT_GAME)

    (source / "result.txt").write_bytes(RESULT.encode())
    (target / "result.txt").write_bytes(RESULT.encode())
    report = run("report.py", source)
    check(
        "the report works",
        report[0] == 0 and b"Ended on turn 1, in Kinnan's part" in report[1],
        report,
    )
    check("the report stays the same", run("report.py", target) == report, report)

    code, text = run("shorten.py", source, source)
    check(
        "the full logs are not replaced",
        code and b"same folder" in text and files(source)["transcript.log"] == whole,
        text,
    )

    before = files(target)
    for words, missing in (("YOUR HAND:", b"no hand"), ("--- DECISION", b"no question")):
        code, text = shorten(TRANSCRIPT.replace(words, "NEW WORDS"))
        check(f"without {words} it stops", code and missing in text, text)
    check("and writes nothing", files(target) == before)
    early = TRANSCRIPT[: TRANSCRIPT.index("[  29.2]")].replace("YOUR HAND:", "NEW WORDS")
    code, text = shorten(early)
    check("a game that ended before the first answer is shortened", code == 0, text)

print("PASS" if all(ok) else "FAIL", flush=True)
sys.exit(not all(ok))
