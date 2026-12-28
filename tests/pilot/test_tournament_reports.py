"""Synthetic tournament reviews; no models, table, account or personal logs."""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from schedule import Entrant, Tournament
from standings import Course, Game, Stage
from tournament_reports import deck_pool, parse_review, render_reports, review_prompt, save_reports


def ballot(decks):
    return {
        "smart_plays": ["Turn 2: held interaction with an open mana and a known threat."],
        "mistakes": [
            {
                "category": "reasonable-risk",
                "explanation": "A needed card was discarded at random; the alternative was worse.",
            },
            {"category": "misread", "explanation": "Ignored an opponent's visible mana."},
        ],
        "rankings": [{"deck": x, "reason": f"Strength of {x} in this field."} for x in decks],
        "interface": "",
    }


def write_game(league, game, t, ballots):
    folder = league / "20261225-0000-abcd" / f"game-{game.name}"
    folder.mkdir(parents=True)
    seats = []
    for i, entrant in enumerate(game.seats):
        ident, deck = t.entrants[entrant].pilot.split("/")
        seats.append(
            {
                "seat": f"P{i + 1}",
                "id": ident,
                "deck": deck,
                "status": "ok",
                "final_reply": json.dumps(ballots[i]) if ballots[i] else "not a review",
            }
        )
    (folder / "result.txt").write_text("finished")
    (folder / "pilots.json").write_text(json.dumps({"game": game.name, "seats": seats}))
    return folder


def main():
    t = Tournament(
        "example-test",
        42,
        2,
        0,
        [
            Entrant("pilot-01/blue-farm", "test"),
            Entrant("pilot-02/kinnan", "test"),
            Entrant("pilot-03/kinnan", "test"),
            Entrant("pilot-04/rog-si", "test"),
        ],
    )
    decks = deck_pool(t)
    assert decks == ["blue-farm", "kinnan", "rog-si"]
    assert all(deck in review_prompt(t) for deck in decks)
    a, b = ballot(decks), ballot(list(reversed(decks)))
    assert parse_review(json.dumps(a), decks) == a
    assert parse_review("```json\n" + json.dumps(a) + "\n```", decks) == a
    assert parse_review(json.dumps(ballot(["blue-farm", "blue-farm", "rog-si"])), decks) is None
    invalid = a | {"mistakes": [{"category": [], "explanation": "x"}]}
    assert parse_review(json.dumps(invalid), decks) is None
    assert parse_review(json.dumps(a | {"interface": "x" * 1401}), decks) is None
    assert parse_review("legacy final reply", decks) is None
    assert parse_review(json.dumps(a | {"interface": "\\u0000"}), decks) is not None
    assert parse_review(json.dumps(a | {"interface": "\u0000"}), decks) is None
    assert parse_review(json.dumps(a | {"smart_plays": ["\ud800"]}), decks) is None
    ambiguous = json.dumps(a)[:-1] + ', "interface": "duplicate"}'
    assert parse_review(ambiguous, decks) is None
    with tempfile.TemporaryDirectory() as tmp:
        league = Path(tmp)
        game1, game2 = Game("0", [0, 1, 2, 3], 0), Game("1", [0, 1, 2, 3], 3)
        write_game(league, game1, t, [a, a, None, None])
        write_game(league, game2, t, [b, a, None, None])
        # Aborted/non-scheduled games cannot affect the result.
        write_game(league, Game("9", [0, 1, 2, 3], 0), t, [a, a, a, a])
        stages = [Stage("Round 1", [game1]), Stage("Round 2", [game2])]
        complete = Course(stages, winner=0)
        try:
            render_reports(t, Course(stages), league)
        except ValueError:
            pass
        else:
            raise AssertionError("Incomplete tournament emitted reports")
        reports, consensus = render_reports(t, complete, league)
        assert len(reports) == 4
        assert "2 of 2" in reports["pilot-01"]
        assert "Reasonable risk / unlucky outcome" in reports["pilot-01"]
        assert "Table or threat misread" in reports["pilot-01"]
        assert "Ballot from game 1" in reports["pilot-01"]
        assert "0 of 2" in reports["pilot-03"]
        assert "excluded from consensus" in reports["pilot-03"]
        assert "Valid ballots: 2 of 4" in consensus
        assert "| 1 | blue-farm | 2.00 | 1 | 2 | 1.00 | 1 |" in consensus
        assert "| 1 | kinnan | 2.00 | 0 | 2 | 2.00 | 1 |" in consensus
        assert "game 9" not in consensus
        folder = save_reports(t, complete, league)
        assert (folder / "deck-rankings.md").read_text(encoding="utf-8") == consensus
        assert len(list(folder.glob("*.md"))) == 5
        # Refuse a mismatched identity, instead of attributing another pilot's review.
        file = league / "20261225-0000-abcd/game-1/pilots.json"
        data = json.loads(file.read_text())
        data["seats"][0]["id"] = "pilot-99"
        file.write_text(json.dumps(data))
        reports, consensus = render_reports(t, complete, league)
        assert "Ballot from game 0" in reports["pilot-01"]
        assert "No valid pilot review recorded" in reports["pilot-01"]
        assert "game 1, rank 1" not in consensus.split("### rog-si")[1]
    print("PASS")


if __name__ == "__main__":
    main()
