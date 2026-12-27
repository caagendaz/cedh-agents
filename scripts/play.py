#!/usr/bin/env python3
"""play.py [GAME] : plays one game with four AI pilots, from opening the table to saving the result.

Runs on your machine, not in the container. A pilot is KIND or KIND:MODEL, or the name of a profile in the roster.
Coding agents: claude, codex, gemini, agy, opencode, cmd. APIs: openai, openrouter, ollama, openai-compat, anthropic,
gemini-api. See PILOTS.md and pilots.example.toml."""

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pilots.common import columns
from pilots.config import RosterConfig
from pilots.runner import GameResult, run_game
from pilots.table import GameError
from pilots.types import MCP_MODES, NOTEBOOK_MODES


def seat_option(text: str) -> tuple[str, str]:
    seat, equals, spec = text.partition("=")
    if not equals or not spec:
        raise argparse.ArgumentTypeError(f"{text!r} is not of the form p0=SPEC")
    return seat, spec


def options() -> argparse.ArgumentParser:
    args = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    args.add_argument(
        "game", nargs="?", metavar="GAME", help="its number. Not needed with --draw or --manifest"
    )
    args.add_argument("--table", type=int, choices=range(1, 11), default=1)
    args.add_argument("--seed", type=int, help="fixes the shuffles, and the draw with --draw")
    args.add_argument("--draw", action="store_true", help="first draw GAME, or the next game")
    who = args.add_argument_group("who plays")
    who.add_argument("--all", metavar="SPEC", help="the pilot of every seat")
    who.add_argument("--seat", metavar="p0=SPEC", type=seat_option, action="append", default=[])
    who.add_argument("--roster", type=Path, metavar="PATH", help="a .toml or .json file")
    who.add_argument(
        "--by-deck", action="store_true", help="use [decks] of the roster, not [seats]"
    )
    how = args.add_argument_group("how they play")
    how.add_argument(
        "--reads",
        metavar="p0=WHAT",
        type=seat_option,
        action="append",
        default=[],
        help="guides, primer or both. Default: guides. A primer is in league/primers/DECK/1.txt, 2.txt and so on",
    )
    how.add_argument("--notebooks", choices=NOTEBOOK_MODES, help="default: shared")
    how.add_argument("--mcp-mode", choices=MCP_MODES, help="default: docker")
    how.add_argument("--host", help="where the table answers. Default: 127.0.0.1")
    how.add_argument("--wait-ms", type=int, help="the longest that one call of a tool may block")
    args.add_argument(
        "--manifest", type=Path, metavar="PATH", help="join the table that start.sh --json opened"
    )
    args.add_argument("--log-dir", type=Path, metavar="PATH")
    args.add_argument("--no-finish", action="store_true", help="do not run finish.sh")
    args.add_argument("--dry-run", action="store_true", help="show the plan and start nothing")
    args.add_argument("--keep-workdirs", action="store_true", help="they hold the secret tokens")
    return args


def show_results(outcome: GameResult) -> None:
    rows = [("SEAT", "DECK", "PILOT", "STATUS", "TIME", "TOKENS IN/CACHED/OUT", "COST")]
    for x in outcome.results:
        used = x.usage
        tokens = f"{used.input_tokens:,}/{used.cached_tokens:,}/{used.output_tokens:,}"
        minutes = f"{x.duration_s // 60:.0f}m{x.duration_s % 60:02.0f}s"
        cost = "-" if used.cost_usd is None else f"${used.cost_usd:.2f}"
        rows.append((x.seat, x.deck, x.pilot_label, x.status, minutes, tokens, cost))
    print("\n".join(columns(rows)))
    print(f"\nLogs: {outcome.log_dir}")


def show_plans(outcome: GameResult) -> None:
    print(f"Game {outcome.game}, table {outcome.table}. Nothing was started.")
    for plan in outcome.plans:
        print()
        for key, value in plan.items():
            if isinstance(value, list) and key != "problems":
                value = " ".join(f"'{x[:60]}...'" if len(x) > 100 else x or "''" for x in value)
            elif isinstance(value, dict):
                value = " ".join(f"{k}={v}" for k, v in value.items())
            elif isinstance(value, list):
                value = "; ".join(value)
            if value not in ("", None):
                print(f"{key:20} {value}")


def main() -> int:
    parser = options()
    args = parser.parse_args()
    if not (args.game or args.draw or args.manifest):
        parser.error("name a GAME, or give --draw or --manifest")
    if args.game and args.manifest:
        parser.error("the manifest names the game, so leave out GAME")
    if args.manifest and (args.draw or args.seed is not None):
        parser.error("--draw and --seed are for a table that is not open yet")
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")  # Windows consoles cannot show every character
    try:
        roster = RosterConfig.load(args.roster) if args.roster else RosterConfig()
        outcome = asyncio.run(
            run_game(
                args.game,
                table=args.table,
                seed=args.seed,
                draw=args.draw,
                manifest=args.manifest,
                all_spec=args.all,
                seat_overrides=dict(args.seat),
                reads=dict(args.reads),
                roster=roster,
                by_deck=args.by_deck,
                notebooks=args.notebooks,
                mcp_mode=args.mcp_mode,
                host=args.host,
                wait_ms=args.wait_ms,
                log_dir=args.log_dir,
                finish=not args.no_finish,
                dry_run=args.dry_run,
                keep_workdirs=args.keep_workdirs,
            )
        )
    except (GameError, OSError, ValueError) as e:
        print(e, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Stopped.", file=sys.stderr)  # run_game has said which table it left open, if any
        return 130
    if args.dry_run:
        show_plans(outcome)
        return 0
    show_results(outcome)
    if outcome.finish_error:
        print(f"\nThe game was not saved. {outcome.finish_error}", file=sys.stderr)
    return 0 if outcome.ok else 1


if __name__ == "__main__":
    sys.exit(main())
