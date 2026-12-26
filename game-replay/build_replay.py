"""Package a replay as an offline HTML file. Never copies source logs."""

import argparse
import json
import math
import re
from pathlib import Path

from parse_replay import clean, identify_stack_card

HERE = Path(__file__).resolve().parent

# Accept only Scryfall's static image CDN, not arbitrary URLs from input data.
IMAGE_URL = re.compile(
    r"^https://cards\.scryfall\.io/(?:small|normal|large|png)/[a-z]+/[A-Za-z0-9/_\-.]+(?:\?\d+)?$"
)


def sanitize_replay(raw):
    """Allowlist the replay schema; hiding controls is not data redaction."""
    if not isinstance(raw, dict) or raw.get("privacy") not in ("public", "private-postgame"):
        raise ValueError("Replay must specify public or private-postgame privacy")
    if not isinstance(raw.get("frames"), list) or not raw["frames"]:
        raise ValueError("Replay has no frames")
    public = raw["privacy"] == "public"

    def txt(v):
        return clean(v) if isinstance(v, str) else ""

    def num(v, default=None):
        return v if type(v) in (int, float) and math.isfinite(v) else default

    def seat(v):
        return v if type(v) is int and 0 <= v < 4 else None

    def seq(v):
        return v if isinstance(v, list) else []

    def card(c, i):
        if not isinstance(c, dict) or not txt(c.get("name")):
            return {"name": "Unknown card", "id": f"hidden-{i}"}
        name = txt(c["name"])
        detail = txt(c.get("detail"))
        if name in ("Unknown card", "Face-down card") or re.search(
            r"face[- ]down", detail, re.IGNORECASE
        ):
            return {
                "name": "Face-down card" if name != "Unknown card" else name,
                "id": f"hidden-{i}",
            }
        ans = {"name": name, "id": txt(c.get("id"))}
        if detail:
            ans["detail"] = detail
        if c.get("tapped") is True:
            ans["tapped"] = True
        return ans

    refs = raw.get("cards", {})
    if not isinstance(refs, dict):
        refs = {}
    frames, visible = [], set()
    previous = -1
    for f in raw["frames"]:
        t = num(f.get("t")) if isinstance(f, dict) else None
        if t is None or t < previous or t < 0:
            raise ValueError("Replay timestamps must be nonnegative and sorted")
        previous = t
        out = {
            "t": t,
            "turn": num(f.get("turn")),
            "active": seat(f.get("active")),
            "phase": txt(f.get("phase")),
            "sampled": f.get("sampled") is True,
            "stateTime": num(f.get("stateTime")),
            "observer": seat(f.get("observer")),
        }
        players = []
        for x in seq(f.get("players")):
            if not isinstance(x, dict) or seat(x.get("seat")) is None:
                continue
            p = {
                "seat": x["seat"],
                "life": num(x.get("life")),
                "handCount": num(x.get("handCount")),
                "library": num(x.get("library")),
                "eliminated": x.get("eliminated") is True,
            }
            for z in ("board", "lands", "commanders", "graveyard", "exile"):
                p[z] = [card(c, i) for i, c in enumerate(seq(x.get(z)))]
                visible.update(c["name"] for c in p[z])
            if public:
                p.update(hand=[], handKnown=False, handStatus="hidden (public replay)")
            else:
                p.update(
                    hand=[card(c, i) for i, c in enumerate(seq(x.get("hand")))],
                    handKnown=x.get("handKnown") is True,
                    handStatus=txt(x.get("handStatus")),
                    handObservedAt=num(x.get("handObservedAt")),
                )
            players.append(p)
        if {p["seat"] for p in players} != set(range(4)) or len(players) != 4:
            raise ValueError("Each frame needs exactly four seats")
        out["players"] = players
        out["stack"] = [txt(x) for x in seq(f.get("stack")) if isinstance(x, str)]
        out["stackItems"] = []
        for x in seq(f.get("stackItems")):
            if not isinstance(x, dict):
                continue
            item = {"id": txt(x.get("id")), "seat": seat(x.get("seat")), "text": txt(x.get("text"))}
            candidate = txt(x.get("name"))
            if candidate and identify_stack_card(item, {candidate}) == candidate:
                item["name"] = candidate
                visible.add(candidate)
            out["stackItems"].append(item)
        out["events"] = []
        for e in seq(f.get("events")):
            if not isinstance(e, dict):
                continue
            kind = e.get("kind")
            if kind not in {
                "state",
                "phase",
                "card",
                "life",
                "stack",
                "stack-add",
                "stack-resolve",
                "outcome",
                "talk",
                "loop",
                "decision",
            } or (public and kind == "decision"):
                continue
            out["events"].append(
                {"kind": kind, "seat": seat(e.get("seat")), "text": txt(e.get("text"))}
            )
        frames.append(out)
    if not public:
        visible.update(c["name"] for f in frames for p in f["players"] for c in p["hand"])
    cards = {
        n: {k: txt(ref.get(k)) for k in ("text", "type", "mana") if isinstance(ref.get(k), str)}
        for n, ref in refs.items()
        if n in visible and n not in ("Unknown card", "Face-down card") and isinstance(ref, dict)
    }
    speeches = []
    for line in seq(raw.get("speeches")):
        if not isinstance(line, dict) or line.get("kind") not in (
            ("talk",) if public else ("talk", "decision")
        ):
            continue
        if seat(line.get("seat")) is None or num(line.get("t")) is None:
            continue
        speeches.append(
            {
                "kind": line["kind"],
                "seat": line["seat"],
                "t": line["t"],
                "text": txt(line.get("text")),
            }
        )
    seats = [
        {"seat": x["seat"], "deck": txt(x.get("deck")), "model": txt(x.get("model"))}
        for x in seq(raw.get("seats"))
        if isinstance(x, dict) and seat(x.get("seat")) is not None
    ]
    return {
        "privacy": raw["privacy"],
        "gameId": txt(raw.get("gameId")),
        "seed": num(raw.get("seed")),
        "seats": seats,
        "duration": num(raw.get("duration"), previous),
        "frames": frames,
        "speeches": speeches,
        "cards": cards,
        "outcome": txt(raw.get("outcome")),
    }


def replay_names(data):
    names = set()
    for f in data["frames"]:
        for p in f.get("players", []):
            zones = ["board", "lands", "commanders", "graveyard", "exile"]
            if data.get("privacy") == "private-postgame":
                zones.append("hand")
            for zone in zones:
                names.update(c.get("name") for c in p.get(zone, []) if isinstance(c, dict))
        names.update(c.get("name") for c in f.get("stackItems", []))
    return names - {None, "", "Unknown card", "Face-down card"}


def add_art(data, bulk_file):
    """Match only replay card names against a user-supplied Scryfall bulk JSON."""
    needed = replay_names(data)
    matches = {}

    def accept(name, urls):
        if name not in needed or name in matches or not isinstance(urls, dict):
            return
        normal = urls.get("normal", "")
        if not isinstance(normal, str) or not IMAGE_URL.fullmatch(normal):
            return
        large = urls.get("large", "")
        matches[name] = {"normal": normal}
        if isinstance(large, str) and IMAGE_URL.fullmatch(large):
            matches[name]["large"] = large

    for card in json.loads(bulk_file.read_text(encoding="utf-8-sig")):
        accept(card.get("name"), card.get("image_uris"))
        for face in card.get("card_faces") or []:
            accept(face.get("name"), face.get("image_uris"))
            if face is card["card_faces"][0]:
                accept(card.get("name"), face.get("image_uris"))
    data["cardImages"] = matches
    print(f"Card art matched: {len(matches)} of {len(needed)} visible replay names")


def build(data_file: Path, output: Path, card_bulk: Path | None = None) -> None:
    data = sanitize_replay(json.loads(data_file.read_text(encoding="utf-8-sig")))
    if card_bulk:
        add_art(data, card_bulk)
    else:
        # Never carry image mappings from untrusted logs/data.
        data.pop("cardImages", None)
    html = (HERE / "viewer.html").read_text(encoding="utf-8-sig")
    # JSON escapes prevent embedded text from terminating its script tag.
    payload = json.dumps(data, ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c")
    html = re.sub(
        r'<script\b[^>]*\bsrc=["\'](?:\./)?(?:app|voice)\.js["\'][^>]*>\s*</script>',
        "",
        html,
        flags=re.IGNORECASE,
    )
    scripts = [
        "window.REPLAY_DATA=" + payload + ";",
        (HERE / "voice.js").read_text(encoding="utf-8-sig"),
        (HERE / "app.js").read_text(encoding="utf-8-sig"),
    ]
    injection = "\n".join(
        "<script>\n" + s.replace("</script", "<\\/script") + "\n</script>" for s in scripts
    )
    if "</body>" not in html.lower():
        raise ValueError("Viewer must have a closing body tag")
    html = re.sub("</body>", lambda _: injection + "\n</body>", html, count=1, flags=re.IGNORECASE)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(html, encoding="utf-8")
    print(f"Built {output.name} ({output.stat().st_size:,} bytes, {len(data['frames'])} frames)")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("data", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument(
        "--card-bulk",
        type=Path,
        help="Optional Scryfall Oracle or Default Cards bulk JSON; embeds CDN image references for visible card names only.",
    )
    args = p.parse_args()
    build(args.data, args.output, args.card_bulk)
