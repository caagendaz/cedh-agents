"""Replay builder for cedh-agents transcript logs. Read-only input; emits JSON.

Each table diff is relative to the previous table sent to its *observer*, not
the preceding global table. Rebuild those streams separately, respecting
omitted unchanged player blocks and absent (empty) STACK. Frames are sampled
game state at ASKED timestamps, not individual game actions. A hand not
observed at this instant can only be a last-known hand; when uncertain show
unknown cards. --public removes all private hand identities and decision
commentary, and excludes never-public reference entries.
"""

import argparse
import copy
import csv
import json
import re
from pathlib import Path

ZONES = ("board", "lands", "commanders", "graveyard", "exile")
HEADER = re.compile(r"^\[\s*(\d+(?:\.\d+)?)\]\s+(.*)$")
PLAYER = re.compile(r"^P(\d+)\s+(?:\(YOU\)\s+)?(.*)$")
TURN = re.compile(r"^TURN (\d+) - active: P(-?\d+) - (.*)$")
CARD_ID = re.compile(r"#(\d+)\b")
DECK_NAMES = {
    "blue-farm": "Blue Farm",
    "rog-thras": "Rog-Thras",
    "rog-si": "RogSi",
    "kinnan": "Kinnan",
}
# Strict allowlist by field first, redaction is defense in depth.
SENSITIVE = re.compile(
    r"(?i)(?:https?://\S+|[A-Z]:\\[^\s,;]+|(?:sk|ghp|gho|github_pat|xox[baprs])[-_][A-Za-z0-9_-]{12,}|"
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b|"
    r"\b(?:seat[_ -]?token|session[_ -]?id|api[_ -]?key|credential|password|authorization|bearer)\s*[:=]?\s*[^\s,;]+)"
)


def clean(s):
    return SENSITIVE.sub("[redacted]", s).strip()


def read(p):
    return p.read_text(encoding="utf-8-sig", errors="replace")


def cards(s):
    """Names can contain commas; bracketed status modifiers can as well."""
    out = []
    start, depth, have_id = 0, 0, False
    for i, ch in enumerate(s):
        if ch == "#" and re.match(r"\d+\b", s[i + 1 :]):
            have_id = True
        if have_id and ch in "[({":
            depth += 1
        elif have_id and ch in "])}":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0 and (have_id or s[start:i].strip() == "(hidden)"):
            out.append(s[start:i].strip())
            start, have_id = i + 1, False
    if s[start:].strip():
        out.append(s[start:].strip())
    result = []
    for i, item in enumerate(out):
        m = CARD_ID.search(item)
        if not m:
            if item.lower() in ("", "(none)", "none"):
                continue
            result.append({"name": "Unknown card", "id": f"hidden-{i}"})
            continue
        name, detail = clean(item[: m.start()]), clean(item[m.end() :])
        obj = {"name": name or "Unknown card", "id": m.group(1)}
        if detail:
            obj["detail"] = detail
        if re.search(r"\[(?:[^\]]*,)?\s*T(?:,|\])", detail):
            obj["tapped"] = True
        if "face-down" in detail.lower() or "face down" in detail.lower():
            obj = {"name": "Face-down card", "id": f"hidden-{i}"}
        result.append(obj)
    return result


def player(seat):
    return dict(
        seat=seat,
        life=None,
        handCount=None,
        library=None,
        hand=[],
        handKnown=False,
        eliminated=False,
        **{z: [] for z in ZONES},
    )


def placeholders(seat, count):
    return [
        {"name": "Unknown card", "id": f"unknown-{seat}-{i}"} for i in range(max(0, count or 0))
    ]


def stack_item(line):
    """Only read the controller, object ID and text actually printed by Forge."""
    m = re.match(r"^(s\d+)\s+\[P([0-3])\]\s+(.+)$", line)
    if not m:
        return {"id": None, "seat": None, "text": clean(line)}
    return {"id": m[1], "seat": int(m[2]), "text": clean(m[3])}


def identify_stack_card(item, known_names):
    """Exact source-name prefix only; don't mistake a targeted card for the source."""
    text = item["text"]
    for name in sorted(known_names, key=len, reverse=True):
        if not name or not text.startswith(name):
            continue
        tail = text[len(name) :]
        if not tail or tail.startswith(" - ") or re.match(r"^ \((?:copy|\d+)\)(?:$| - )", tail):
            return name
    return None


def snapshot(lines, old, observer):
    """Apply an observer-local snapshot, returning state and exact hand."""
    section = next(
        (
            i
            for i, l in enumerate(lines)
            if l.strip() in ("--- TABLE ---", "--- TABLE (changed parts only) ---")
        ),
        None,
    )
    if section is None:
        return None
    full = lines[section].strip() == "--- TABLE ---"
    state = {
        "turn": 0,
        "active": -1,
        "phase": "pregame",
        "players": [player(s) for s in range(4)],
        "stack": [],
        "hand": [],
    }
    if not full and old:
        state = copy.deepcopy(old)
    state["stack"] = []  # nonempty stacks always printed, even in a delta.
    state["stackItems"] = []
    curr, stack_mode, exact = None, False, False
    for raw in lines[section + 1 :]:
        l = raw.strip()
        if l.startswith(("--- DECISION", "CARD TEXT", "!!", "NOTE:")) or not l:
            break
        if m := TURN.match(l):
            state.update(turn=int(m[1]), active=int(m[2]), phase=clean(m[3]))
            curr = None
        elif m := PLAYER.match(l):
            if l.startswith("P") and (len(raw) - len(raw.lstrip())) <= 4:
                n = int(m[1])
                if n not in range(4):
                    continue
                curr = player(n)
                body = m[2]
                curr["eliminated"] = body.endswith(" - OUT")
                if curr["eliminated"] and old:
                    for k in ("life", "handCount", "library"):
                        curr[k] = old["players"][n][k]
                for key, label in (("life", "life"), ("handCount", "hand"), ("library", "library")):
                    val = re.search(r"\| " + label + r" (-?\d+)", body)
                    if val:
                        curr[key] = int(val[1])
                for cmd in re.findall(r"\| command zone: ([^|]+)", body):
                    curr["commanders"].extend(cards(cmd.strip()))
                state["players"][n] = curr
                stack_mode = False
        elif l.startswith("STACK (top first):"):
            stack_mode, curr = True, None
        elif stack_mode and re.match(r"^s\d+\s", l):
            state["stack"].append(clean(re.sub(r"^s\d+\s+", "", l)))
            state["stackItems"].append(stack_item(l))
        elif l.startswith("YOUR HAND:"):
            state["hand"] = cards(l.split(":", 1)[1].strip())
            exact = True
            curr, stack_mode = None, False
        elif curr:
            for z in ("board", "lands", "graveyard", "exile"):
                if l.startswith(z + ":"):
                    curr[z] = cards(l.split(":", 1)[1].strip())
    # YOUR HAND may be omitted only when exactly unchanged since observer's
    # prior TABLE. If there is no previous observer state, it is not known.
    state["handObserved"] = exact or bool(old and old.get("handObserved"))
    return state


def event(text, seat=None, kind="state"):
    return {"seat": seat, "text": clean(text), "kind": kind}


def diff(prev, new):
    if not prev:
        return [event("Opening table snapshot", kind="phase")]
    out = []
    if (prev["turn"], prev["active"], prev["phase"]) != (new["turn"], new["active"], new["phase"]):
        out.append(
            event(
                f"Turn {new['turn']} — {new['phase']}",
                new["active"] if new["active"] >= 0 else None,
                "phase",
            )
        )
    for p, q in zip(prev["players"], new["players"]):
        s = q["seat"]
        if q["eliminated"]:
            if not p["eliminated"]:
                out.append(event("Player eliminated", s, "outcome"))
            continue
        for k, label in (("life", "Life"), ("handCount", "Hand size"), ("library", "Library")):
            if p[k] != q[k] and p[k] is not None and q[k] is not None:
                out.append(
                    event(f"{label}: {p[k]} → {q[k]}", s, "life" if k == "life" else "state")
                )
        for z, label in (
            ("board", "Battlefield"),
            ("lands", "Lands"),
            ("commanders", "Command zone"),
        ):
            a, b = {c["id"]: c for c in p[z]}, {c["id"]: c for c in q[z]}
            for c in b.values():
                if c["id"] not in a:
                    out.append(event(f"{label}: + {c['name']}", s, "card"))
            for c in a.values():
                if c["id"] not in b:
                    out.append(event(f"{label}: − {c['name']}", s, "card"))
    if new["stack"] != prev["stack"]:
        if new["stack"]:
            out.append(event("Stack: " + new["stack"][0], kind="stack"))
        elif prev["stack"]:
            out.append(event("Stack now empty", kind="stack"))
    return out


def roster(folder):
    raw = json.loads(read(folder / "pilots.json")) if (folder / "pilots.json").exists() else {}
    ss = []
    for x in raw.get("seats", []):
        try:
            n = int(str(x.get("seat", "")).lstrip("P"))
        except ValueError:
            continue
        deck = str(x.get("deck", "Unknown"))
        # Values chosen explicitly; no raw pilot configuration or extra fields.
        ss.append(
            {
                "seat": n,
                "deck": DECK_NAMES.get(deck, clean(deck)),
                "model": clean(str(x.get("model", "Unknown"))),
            }
        )
    ss.sort(key=lambda x: x["seat"])
    return ss


def resolve_seed(folder, gid):
    path = folder.parent.parent / "pilot_results.csv"
    if path.exists():
        with path.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                if str(row.get("game")) == gid:
                    try:
                        return int(row["seed"])
                    except (ValueError, KeyError):
                        pass
    return None


def blocks(s):
    stamp, content = None, []
    for l in s.splitlines():
        m = HEADER.match(l)
        if m:
            if stamp:
                yield stamp[0], stamp[1], content
            stamp, content = (float(m[1]), m[2]), []
        elif stamp:
            content.append(l)
    if stamp:
        yield stamp[0], stamp[1], content


def engine_index(folder):
    """Verified public engine lines, sequential but not timestamped."""
    index = {}
    if not (folder / "game.log").exists():
        return index
    allowed = {
        "STACK_ADD": "stack-add",
        "STACK_RESOLVE": "stack-resolve",
        "MULLIGAN": "state",
        "ZONE_CHANGE": "card",
        "COMBAT": "card",
        "DAMAGE": "life",
        "LIFE": "life",
    }
    for i, l in enumerate(read(folder / "game.log").splitlines()):
        kind, sep, msg = l.partition(": ")
        if not sep:
            continue
        if kind == "LAND" and " played " in msg:
            k = "card"
        else:
            k = allowed.get(kind)
        if k:
            index.setdefault(msg, []).append((i, k))
    return index


def engine_notes(lines, index, observer, cursors, seen, names):
    """Match only verbatim public lines in SINCE blocks to game.log.
    The timestamp is when a pilot saw the log, not when the action occurred.
    The source squashes duplicates; do not extrapolate their exact timing.
    """
    events = []
    mode = False
    for raw in lines:
        l = raw.strip()
        if l == "SINCE YOUR LAST DECISION:":
            mode = True
            continue
        if mode and l.startswith(("---", "NOTE:", "CARD TEXT", "!!")):
            break
        if not mode:
            continue
        m = re.match(r"^(.*)  \(x(\d+) in this stretch\)$", l)
        msg, num = (m[1], int(m[2])) if m else (l, 1)
        matches = [(i, k) for i, k in index.get(msg, []) if i > cursors.get(observer, -1)]
        if not matches:
            continue
        count = 0
        for i, k in matches[:num]:
            # Per-seat cursor handles overlapping observation streams; global
            # de-duplication prevents four repeated descriptions of one action.
            if i in seen:
                continue
            seen.add(i)
            count += 1
        cursors[observer] = matches[min(num, len(matches)) - 1][0]
        if count:
            actor = next((seat for name, seat in names.items() if msg.startswith(name + " ")), None)
            events.append(event(msg + (f" (x{count} observed)" if count > 1 else ""), actor, k))
    return events


def build(folder, public=True):
    gid = re.sub(r"^game-", "", folder.name)
    seats = roster(folder)
    if not seats:
        seats = [{"seat": s, "deck": "Unknown", "model": "Unknown"} for s in range(4)]
    observers = {}
    observed_hands = {}
    frames = []
    speeches = []
    references = {}
    public_names = set()
    public_engine = engine_index(folder)
    engine_cursors = {}
    engine_seen = set()
    deck_names = {}
    result = read(folder / "result.txt") if (folder / "result.txt").exists() else ""
    outcome = (result.splitlines() or ["Game result unavailable"])[0]
    duration = 0.0

    def add(f):
        f["t"] = round(f["t"], 1)
        if frames and frames[-1]["t"] == f["t"]:
            previous = frames.pop()
            f["events"] = previous["events"] + f["events"]
        frames.append(f)

    def annotate(t, ev):
        if not frames:
            return
        f = copy.deepcopy(frames[-1])
        f.update(t=t, events=[ev], sampled=False)
        add(f)

    def remember_card_text(lines):
        mode = False
        for raw in lines:
            l = raw.strip()
            if l.startswith("CARD TEXT (first time seen):"):
                mode = True
                continue
            if mode and (not l or l.startswith(("---", "!!", "NOTE:"))):
                mode = False
            if mode and " | " in l:
                fields = l.split(" | ", 2)
                if len(fields) < 3:
                    continue
                name = re.sub(r"\s+(?:\{[^{}]+\})+$", "", fields[0])
                name = clean(name)
                refs = {"text": clean(fields[2].replace("\\n", "\n")), "type": clean(fields[1])}
                mana = fields[0][len(name) :].strip()
                if mana:
                    refs["mana"] = clean(mana)
                references.setdefault(name, refs)

    def fingerprint(p):
        return json.dumps(
            [p["handCount"], p["library"], p["eliminated"]] + [p[z] for z in ZONES],
            ensure_ascii=False,
            sort_keys=True,
        )

    for t, header, lines in blocks(read(folder / "transcript.log")):
        duration = max(duration, t)
        if m := re.match(r"^P(\d+) ASKED \(([^)]*)\)$", header):
            observer = int(m[1])
            deck_names[m[2]] = observer
            if observer not in range(4):
                continue
            remember_card_text(lines)
            state = snapshot(lines, observers.get(observer), observer)
            if state is None:
                continue
            observers[observer] = copy.deepcopy(state)
            # Never infer identity purely from hand count. Hold identities only
            # when visible state is consistent, with explicit last-observed tag.
            for p in state["players"]:
                s = p["seat"]
                count = p["handCount"]
                if p["eliminated"]:
                    observed_hands.pop(s, None)
                    p["handStatus"] = "eliminated"
                    continue
                fingerprint_now = fingerprint(p)
                rec = observed_hands.get(s)
                if rec and fingerprint_now != rec["fingerprint"]:
                    observed_hands.pop(s, None)
                    rec = None
                if s == observer and state["handObserved"] and len(state["hand"]) == count:
                    rec = {
                        "items": copy.deepcopy(state["hand"]),
                        "t": t,
                        "fingerprint": fingerprint_now,
                    }
                    observed_hands[s] = rec
                # During mulligans hidden hands can be replaced with identical
                # counts, so only the current hand observer is authoritative.
                current = s == observer and rec is not None
                if public or not rec or (state["turn"] == 0 and not current):
                    p["hand"] = placeholders(s, count)
                    p["handKnown"] = False
                    p["handStatus"] = "hidden (public replay)" if public else "unobserved/changed"
                else:
                    p["hand"] = copy.deepcopy(rec["items"])
                    p["handKnown"] = True
                    p["handStatus"] = (
                        "observed" if current else "last observed; identities may have changed"
                    )
                    p["handObservedAt"] = rec["t"]
                for z in ZONES:
                    for c in p[z]:
                        if c["name"] not in ("Unknown card", "Face-down card"):
                            public_names.add(c["name"])
            f = {k: state[k] for k in ("turn", "active", "phase", "players", "stack", "stackItems")}
            f.update(t=t, observer=observer, sampled=True, stateTime=t)
            f["events"] = engine_notes(
                lines, public_engine, observer, engine_cursors, engine_seen, deck_names
            )
            f["events"] += diff(frames[-1] if frames else None, f)
            add(f)
        elif m := re.match(r"^P(\d+) REASON: (.+)", header):
            # Explicit transcript speech, not raw pilot tool-call traces.
            if not public:
                s, text = int(m[1]), clean(m[2])
                if text:
                    speeches.append({"t": t, "seat": s, "text": text, "kind": "decision"})
                    annotate(t, event(text, s, "decision"))
        elif m := re.match(r'^TALK P(\d+)\s+[^:]+: "(.*)"$', header):
            s, text = int(m[1]), clean(m[2])
            speeches.append({"t": t, "seat": s, "text": text, "kind": "talk"})
            annotate(t, event(text, s, "talk"))
        elif header.startswith("TALK "):
            msg = header[5:]
            # Conversation/vote status is public. No underlying commands.
            s = re.match(r"^P(\d+)\b", msg)
            annotate(t, event(msg, int(s[1]) if s else None, "talk"))
        elif m := re.match(
            r"^LOOP P(\d+) proposed until p(\d+)\.library:(\d+) max (\d+):.*?\|\s*(.*)$", header
        ):
            s, target, goal, limit, response = m.groups()
            annotate(
                t,
                event(
                    f"Proposed repeat until P{target}'s library is {goal} cards (max {limit}); {response}",
                    int(s),
                    "loop",
                ),
            )
        elif m := re.match(
            r"^LOOP by P(\d+) ended after (\d+) complete repetitions: (.*)$", header
        ):
            s, n, why = m.groups()
            why = re.sub(r"\s*\(\d+ ms\)$", "", why)
            annotate(t, event(f"Shortcut completed {n} repetitions: {why}", int(s), "loop"))
        elif header.startswith("GAME OVER"):
            outcome = clean(header.removeprefix("GAME OVER").strip())
            if frames:
                f = copy.deepcopy(frames[-1])
                f.update(t=t, phase="Game over", sampled=False)
                f["events"] = [event(outcome, kind="outcome")]
                for l in lines:
                    if m := re.match(r"^OUTCOME P(\d+) .*: (win|loss|draw)$", l, re.IGNORECASE):
                        n = int(m[1])
                        if n in range(4):
                            p = f["players"][n]
                            if m[2].lower() == "loss":
                                p["eliminated"] = True
                                p["hand"] = []
                                p["handKnown"] = False
                                p["handStatus"] = "eliminated"
                                for z in ZONES:
                                    p[z] = []
                            f["events"].append(event(m[2].capitalize(), n, "outcome"))
                for l in lines:
                    if re.match(r"^.+ has (lost|won) ", l):
                        f["events"].append(event(l, kind="outcome"))
                add(f)
    # In public export, only card references independently visible on public
    # battlefield/command/graveyard/exile or observed stack; never a private
    # hand-only card from CARD TEXT. Public mode deliberately does not expose
    # private table view of library top or "visible to you" hand cards.
    # Resolve optional artwork/inspection to names the line identifies
    # unambiguously. Trigger descriptions stay text-only, even if they mention
    # a different card. The text remains independently inspectable.
    known_names = set(references) | public_names
    for f in frames:
        for item in f.get("stackItems", []):
            name = identify_stack_card(item, known_names)
            if name:
                item["name"] = name
                public_names.add(name)
    if public:
        references = {k: v for k, v in references.items() if k in public_names}
    return {
        "gameId": gid,
        "seed": resolve_seed(folder, gid),
        "seats": seats,
        "duration": duration,
        "frames": frames,
        "speeches": speeches,
        "cards": references,
        "outcome": clean(outcome),
        "privacy": "public" if public else "private-postgame",
        "caveats": [
            "Replayed table frames are timestamped decision-point observations, not an animation of every engine action.",
            "Between samples, state is held at the most recent observation. Public engine events matched verbatim to transcript summaries are shown when first observed; their underlying exact timestamp is unavailable.",
            "Stack order is top-first from a recorded observer snapshot. Cast/trigger/resolve activity is shown separately at first observation, including objects absent from snapshots; it does not imply the object remains on the stack.",
            "Battlefield, land, zone, hand-size and library changes are differences between samples, not proof of an individual action or its precise timing.",
            "Hand identities are only present in private replay; nonobserver hands may be last-observed when public state is consistent, not guaranteed current. Unknown placeholders indicate no reliable observation.",
            "Final elimination states are updated from explicit result lines; life values may be last observed.",
            "Decision speech uses explicit logged REASON entries only; other actions have no invented voice lines.",
        ],
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("game_dir", type=Path)
    p.add_argument("--output", type=Path, default=Path("replay-data.json"))
    privacy = p.add_mutually_exclusive_group()
    privacy.add_argument(
        "--public",
        action="store_true",
        help="Default: exclude private hands, reasons and hand-only references.",
    )
    privacy.add_argument(
        "--private",
        action="store_true",
        help="Private local analysis only: include recorded hand identities and decision notes.",
    )
    a = p.parse_args()
    result = build(a.game_dir, not a.private)
    if not result["frames"]:
        raise SystemExit("No table snapshots found; nothing written")
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(
        json.dumps(result, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    print(
        f"{len(result['frames'])} frames; {sum(bool(f.get('sampled')) for f in result['frames'])} sampled; {len(result['speeches'])} utterances; {len(result['cards'])} card references; duration {result['duration']:.1f}s; {result['outcome']}"
    )


if __name__ == "__main__":
    main()
