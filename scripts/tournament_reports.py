"""Compile pilot-authored tournament reviews from saved, redacted final replies.

Only the tournament's accepted, finished games are used. No global game transcript, opponent
notebook, new model call or raw final reply is published.
"""

import json
import re
from statistics import mean

MAX_TEXT = 1400
CATEGORIES = {
    "reasonable-risk": "Reasonable risk / unlucky outcome",
    "information-limited": "Reasonable given available information",
    "misread": "Table or threat misread",
    "rules-or-execution": "Rules or execution mistake",
    "strategy": "Strategic mistake",
    "uncertain": "Uncertain",
}


def deck_pool(t):
    return sorted({x.pilot.split("/")[1] for x in t.entrants})


def review_prompt(t):
    decks = ", ".join(deck_pool(t))
    return (
        f" After GAME OVER and updating your notebook, write your tournament after-action review "
        f"as your final reply. This replaces the usual 200-word final reply. Rank ALL distinct "
        f"decklists in this tournament: {decks}. Read their open decklists if needed. "
        "Rank by expected competitive strength in this field with equally skilled pilots, not by "
        "who happened to win or your personal matchup. Include your own deck; one rank per "
        "distinct deck, strongest first. Use your own observations from this tournament and the lists; "
        "explicitly distinguish list-only inference from experience. "
        "Review smart plays and questionable decisions in the game just played; cite the turn "
        "and active seat where known, explain what you knew BEFORE acting, why you chose it, "
        "and outcome separately. For questionable decisions distinguish sound risks/unlucky "
        "random outcomes, incomplete information, genuine misreads, rules/execution and "
        "strategic errors. "
        "Explain a better alternative where justified, or why the original play was sound. "
        "Do not invent probabilities; state assumptions and uncertainty. Empty lists are permitted "
        "if no examples are defensible. Do not reveal secret tokens, local paths, accounts, "
        "private notes of other pilots, or unobserved hands. Return ONLY JSON with keys "
        "smart_plays (array of strings), mistakes (array of objects with category and explanation),"
        " "
        "rankings (array of objects with deck and reason, in ranked order), and interface "
        "(brief string). "
        "Allowed mistake categories: reasonable-risk, information-limited, misread, "
        "rules-or-execution, strategy, uncertain. Each explanation must be under 1400 characters; "
        "use at most 8 smart plays and 8 mistakes. Do not add extra keys."
    )


def _text(value, empty=False):
    if not isinstance(value, str) or len(value) > MAX_TEXT:
        return False
    # Malformed JSON escapes must not cause a Unicode or NUL failure while writing reports.
    if any((ord(c) < 32 and c not in "\t\n\r") or 0xD800 <= ord(c) <= 0xDFFF for c in value):
        return False
    return bool(value.strip()) or empty


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def parse_review(reply, decks):
    """Accept only the documented schema. Missing or malformed reviews never become ballots."""
    if not isinstance(reply, str) or len(reply) > 100_000:
        return None
    text = reply.strip()
    if match := re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL | re.IGNORECASE):
        text = match[1]
    try:
        data = json.loads(text, object_pairs_hook=_unique_object)
    except (ValueError, RecursionError):
        return None
    keys = {"smart_plays", "mistakes", "rankings", "interface"}
    if not isinstance(data, dict) or set(data) != keys:
        return None
    smart, mistakes, rankings = (data[k] for k in ("smart_plays", "mistakes", "rankings"))
    if not isinstance(smart, list) or len(smart) > 8 or not all(map(_text, smart)):
        return None
    if not isinstance(mistakes, list) or len(mistakes) > 8:
        return None
    for item in mistakes:
        if (
            not isinstance(item, dict)
            or set(item) != {"category", "explanation"}
            or not isinstance(item["category"], str)
            or item["category"] not in CATEGORIES
            or not _text(item["explanation"])
        ):
            return None
    if not isinstance(rankings, list) or len(rankings) != len(decks):
        return None
    for item in rankings:
        if (
            not isinstance(item, dict)
            or set(item) != {"deck", "reason"}
            or not isinstance(item["deck"], str)
            or not _text(item["reason"])
        ):
            return None
    if sorted(x["deck"] for x in rankings) != sorted(decks) or not _text(data["interface"], True):
        return None
    return data


def _plain(text):
    """Flatten model prose and escape HTML and Markdown link delimiters."""
    text = " ".join(text.split())
    return text.replace("<", "&lt;").replace(">", "&gt;").replace("[", "\\[").replace("]", "\\]")


def _game_reviews(league, game, tournament, decks):
    """Match saved metadata to the schedule, including seat, pilot ID and deck."""
    files = list(league.glob(f"[0-9]*/game-{game.name}/pilots.json"))
    if len(files) != 1 or not (files[0].parent / "result.txt").is_file():
        return {}
    try:
        data = json.loads(files[0].read_text(encoding="utf-8"))
        seats = data["seats"]
        if str(data["game"]) != game.name or not isinstance(seats, list) or len(seats) != 4:
            return {}
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return {}
    results = {}
    for i, entrant in enumerate(game.seats):
        ident, deck = tournament.entrants[entrant].pilot.split("/")
        matches = [
            s for s in seats if isinstance(s, dict) and str(s.get("seat", "")).lower() == f"p{i}"
        ]
        if len(matches) == 1:
            seat = matches[0]
            if seat.get("id") == ident and seat.get("deck") == deck and seat.get("status") == "ok":
                results[entrant] = parse_review(seat.get("final_reply"), decks)
    return results


def render_reports(t, course, league):
    """Return per-pilot Markdown and separate consensus Markdown for a completed tournament."""
    if course.winner is None:
        raise ValueError("The tournament is not finished; no after-action reports were generated.")
    decks = deck_pool(t)
    entries = {i: [] for i in range(len(t.entrants))}
    for stage in [*course.rounds, *course.elimination]:
        for game in stage.games:
            if game.result is None:
                raise ValueError("A completed tournament has an unfinished game.")
            reviews = _game_reviews(league, game, t, decks)
            for entrant in game.seats:
                entries[entrant].append((stage.title, game, reviews.get(entrant)))
    reports, ballots = {}, {}
    for entrant, games in entries.items():
        pilot = t.entrants[entrant].pilot
        ident, own_deck = pilot.split("/")
        valid = [(stage, game, review) for stage, game, review in games if review is not None]
        lines = [
            f"# {t.name}: {pilot} after-action report",
            "",
            f"Pilot-authored game reviews: {len(valid)} of {len(games)} played games.",
            "Compiled after the tournament; pilot claims are not independently adjudicated.",
            "",
        ]
        for stage, game, review in games:
            result = (
                "draw" if game.winner is None else ("win" if game.winner == entrant else "loss")
            )
            lines += [f"## Game {game.name} — {_plain(stage)} ({result})", ""]
            if review is None:
                lines += ["No valid pilot review recorded.", ""]
                continue
            lines += ["**Smart plays**", ""]
            lines += [f"- {_plain(x)}" for x in review["smart_plays"]] or ["- None identified."]
            lines += ["", "**Mistakes and reasoned risks**", ""]
            lines += [
                f"- **{CATEGORIES[x['category']]}:** {_plain(x['explanation'])}"
                for x in review["mistakes"]
            ] or ["- None identified."]
            if review["interface"]:
                lines += ["", f"Interface: {_plain(review['interface'])}"]
            lines.append("")
        lines += ["## Final available deck ranking", ""]
        if valid:
            _, game, review = valid[-1]
            ballots[entrant] = (game.name, review["rankings"])
            # Scope of evidence is through the ballot's game, not any subsequent unreviewed games.
            exposed = set()
            for _, played, _ in games:
                exposed.update(
                    t.entrants[e].pilot.split("/")[1] for e in played.seats if e != entrant
                )
                if played.name == game.name:
                    break
            lines += [
                f"Ballot from game {game.name}. Uncertainty and disagreement allowed.",
                "",
            ]
            for rank, item in enumerate(review["rankings"], 1):
                deck = item["deck"]
                scope = (
                    "own deck"
                    if deck == own_deck
                    else ("faced" if deck in exposed else "not faced")
                )
                lines.append(f"{rank}. **{deck}** ({scope}) — {_plain(item['reason'])}")
        else:
            lines.append("No valid deck ranking; excluded from consensus.")
        reports[ident] = "\n".join(lines) + "\n"

    lines = [
        f"# {t.name}: aggregate decklist rankings",
        "",
        f"Valid ballots: {len(ballots)} of {len(t.entrants)} entrants.",
        "One ballot per pilot: latest valid full ranking, regardless of number of games played.",
        "Lower mean rank is better, and equal means tie. This is subjective, not a win rate.",
        "Own-deck ballots may bias results. Non-owner means can have unequal sample sizes.",
        "",
        "| Rank | Deck | Mean rank | First places | Ballots | Non-owner mean | Non-owner ballots |",
        "|---:|---|---:|---:|---:|---:|---:|",
    ]
    ranks = {d: [] for d in decks}
    reasons = {d: [] for d in decks}
    for entrant, (game, ballot) in ballots.items():
        pilot = t.entrants[entrant].pilot
        own = pilot.split("/")[1]
        for rank, item in enumerate(ballot, 1):
            deck = item["deck"]
            ranks[deck].append((rank, deck == own))
            reasons[deck].append((pilot, game, rank, item["reason"]))
    if not ballots:
        lines += ["", "No valid ballots. No consensus ranking was calculated."]
    else:
        ordered = sorted(decks, key=lambda d: (mean(r for r, _ in ranks[d]), d))
        position, previous = 0, None
        for i, deck in enumerate(ordered, 1):
            values = ranks[deck]
            average = mean(r for r, _ in values)
            if average != previous:
                position, previous = i, average
            non_owner = [r for r, own in values if not own]
            separate = f"{mean(non_owner):.2f}" if non_owner else "—"
            firsts = sum(r == 1 for r, _ in values)
            lines.append(
                f"| {position} | {deck} | {average:.2f} | {firsts} | {len(values)} | "
                f"{separate} | {len(non_owner)} |"
            )
        lines += ["", "## Reasoning by deck", ""]
        for deck in ordered:
            lines += [f"### {deck}", ""]
            lines += [
                f"- **{pilot}**, game {game}, rank {rank}: {_plain(reason)}"
                for pilot, game, rank, reason in reasons[deck]
            ]
            lines.append("")
    return reports, "\n".join(lines) + "\n"


def save_reports(t, course, league):
    reports, aggregate = render_reports(t, course, league)
    folder = league / "tournament-reports" / t.name
    folder.mkdir(parents=True, exist_ok=True)
    for ident, report in reports.items():
        (folder / f"{ident}.md").write_text(report, encoding="utf-8", newline="\n")
    (folder / "deck-rankings.md").write_text(aggregate, encoding="utf-8", newline="\n")
    return folder


def public_reports(league):
    """Regenerate from finished tournament records, never copy arbitrary files or live reviews."""
    from standings import Refused, course

    from league import read_results, read_tournament

    for definition in sorted(league.glob("tournaments/*.toml")):
        if definition.stem == "example":
            continue
        try:
            tournament = read_tournament(league, definition.stem)
            completed = course(tournament, read_results(league))
        except (Refused, OSError, ValueError):
            continue
        if completed.winner is not None:
            yield tournament.name, *render_reports(tournament, completed, league)
