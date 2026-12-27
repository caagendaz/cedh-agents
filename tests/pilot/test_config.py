"""Pilots by name, rosters, who plays which seat, and which settings are refused."""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pilot_helpers import DECKS, ROOT, World, check, clean_environment, finish, refusal

from pilots.adapters import ADAPTERS, get_adapter
from pilots.config import (
    PilotChoice,
    RosterConfig,
    parse_spec_string,
    possible_specs,
    resolve_seat_specs,
)
from pilots.types import OPTIONS, PilotSpec

clean_environment()
world = World()
refused = refusal(ValueError)

# --- pilots by name
for text, kind, model in (
    ("claude", "claude", None),
    ("claude:opus", "claude", "opus"),
    ("agy:gemini-3-pro", "agy", "gemini-3-pro"),
    ("opencode:anthropic/claude-sonnet-5-5", "opencode", "anthropic/claude-sonnet-5-5"),
    ("ollama:qwen3:32b", "ollama", "qwen3:32b"),
    ("openrouter:deepseek/deepseek-v3.2:free", "openrouter", "deepseek/deepseek-v3.2:free"),
):
    spec = parse_spec_string(text)
    check(f"reads {text}", (spec.kind, spec.model) == (kind, model), spec)
check("refuses an unknown kind", "no pilot kind 'gpt'" in refused(parse_spec_string, "gpt:5"))
check("refuses an empty model", "names no model" in refused(parse_spec_string, "claude:"))
check("an adapter knows its kind", all(get_adapter(x).kind == x for x in ADAPTERS))
unknown = {x for a in ADAPTERS.values() for x in a.supported_options} - set(OPTIONS)
check("adapters name only options that exist", not unknown, unknown)
check("the usual label", PilotSpec("ollama", "qwen3:32b").label == "ollama:qwen3:32b")
FINISH = re.compile(r'[^,"\x00-\x1f\x7f]+')  # what finish.sh --pilots takes
for name in ('Opus, "the great"\n2', ",", '"', "\t", "Pilot é"):
    label = PilotSpec("claude", name=name).label
    check(f"finish.sh takes the label of {name!r}", FINISH.fullmatch(label), label)
slug = PilotSpec("openrouter", "../A b/c:free").notebook_slug
check("a slug is safe for files", slug == "openrouter-..-a-b-c-free", slug)
slug = PilotSpec("claude", notebook_profile="../_ephemeral/").notebook_slug
check("a slug cannot leave its folder", slug == "ephemeral", slug)

# --- rosters
example = RosterConfig.load(ROOT / "pilots.example.toml")
specs = resolve_seat_specs(DECKS, PilotChoice(example))
got = [x.kind for x in specs]
check("the example has seats", got == ["claude", "codex", "gemini-api", "openrouter"], got)
got = [x.kind for x in resolve_seat_specs(DECKS, PilotChoice(example, by_deck=True))]
check("the example has decks", got == ["claude", "anthropic", "codex", "openrouter"], got)
known = {x.stem for x in (ROOT / "league/decks").glob("*.txt")}
check("the example names every deck", set(example.decks) == known, set(example.decks) ^ known)
named = [*example.pilots.items(), *example.seats.items(), *example.decks.items()]
wrong = [
    (name, why)
    for name, spec in named
    for why in get_adapter(spec.kind).problems(spec)
    if "do not support" in why
]
check("the example asks no pilot for what it cannot do", not wrong, wrong)
data = {
    "defaults": {"wait_ms": 50000, "notebooks": "by-pilot", "timeout_s": 100},
    "pilots": {"smart": {"kind": "claude", "model": "opus", "wait_ms": 9000}},
    "decks": {"kinnan": "smart", "yuriko": {"kind": "codex", "effort": "high"}},
}
(world.top / "roster.json").write_text(json.dumps(data), "utf-8")
roster = RosterConfig.load(world.top / "roster.json")
check("a profile beats the defaults", roster.pilots["smart"].wait_ms == 9000)
check("the defaults fill the rest", roster.pilots["smart"].timeout_s == 100)
check("an inline table", roster.decks["yuriko"].effort == "high", roster.decks)
why = refused(resolve_seat_specs, DECKS, PilotChoice(roster))
check("without [seats] it uses [decks]", "Nobody plays P0 (blue-farm)" in why, why)
over = {"p0": "ollama:x:1", "P2": "smart"}
specs = resolve_seat_specs(DECKS, PilotChoice(roster, "gemini", over))
got = [x.label for x in specs]
want = ["ollama:x:1", "gemini", "claude:opus", "gemini"]
check("a seat comes before all, all before the roster", got == want, got)
check("the defaults also reach short names", specs[0].wait_ms == 50000, specs[0])
got = [x.model for x in resolve_seat_specs(DECKS, PilotChoice(roster, "smart"))]
check("a profile for all", got == ["opus"] * 4, got)
check("nobody at all", "Nobody plays P0" in refused(resolve_seat_specs, DECKS, PilotChoice()))

# --- what could play, before the decks are drawn
found = possible_specs(PilotChoice(roster, seat_overrides={"p0": "claude"}))
got = [(where, x.kind) for where, x in found]
want = [("P0", "claude"), ("[decks] kinnan", "claude"), ("[decks] yuriko", "codex")]
check("by deck, every pilot of [decks] could play", got == want, got)
got = [where for where, _ in possible_specs(PilotChoice(roster, "claude"))]
check("but not if all seats are named", got == ["P0", "P1", "P2", "P3"], got)
check("a seat that nobody could play", "Nobody plays P0" in refused(possible_specs, PilotChoice()))
partial = RosterConfig.from_dict({"seats": {"p0": "claude"}})
why = refused(possible_specs, PilotChoice(partial))
check("also with [seats]", "Nobody plays P1" in why, why)

# --- broken rosters
for text, wrong in (
    ("no pilot kind 'smrt'", {"seats": {"p0": "smrt"}}),
    ("no pilot kind 'smrt'", {"pilots": {"a": {"kind": "smrt"}}}),
    ("no seat 'p4'", {"seats": {"p4": "claude"}}),
    ("unknown settings: modle", {"pilots": {"a": {"kind": "claude", "modle": "x"}}}),
    ("unknown settings: stated", {"pilots": {"a": {"kind": "claude", "stated": "x"}}}),
    ("needs a kind", {"pilots": {"a": {"model": "x"}}}),
    ("must be a table", {"pilots": {"a": "claude"}}),
    ("must be a table", {"seats": ["claude"]}),
    ("wait_ms must be a whole number", {"defaults": {"wait_ms": "long"}}),
    ("wait_ms must be a whole number", {"defaults": {"wait_ms": 50000.5}}),
    ("max_replies must be a whole number", {"pilots": {"a": {"kind": "x", "max_replies": 1.5}}}),
    ("timeout_s must be a whole number", {"defaults": {"timeout_s": True}}),
    ("temperature must be a number", {"defaults": {"temperature": False}}),
    ("model must be a string", {"defaults": {"model": 5}}),
    ("command must be a list", {"pilots": {"a": {"kind": "cmd", "command": "my-agent"}}}),
    ("env must be a table of strings", {"defaults": {"env": {"A": 1}}}),
    ("wait_ms must be more than 0", {"defaults": {"wait_ms": 0}}),
    ("timeout_s must be more than 0", {"defaults": {"timeout_s": -1}}),
    ("max_context_tokens must be more than 0", {"defaults": {"max_context_tokens": 0}}),
    ("max_output_tokens must be more than 0", {"defaults": {"max_output_tokens": 0}}),
    ("max_replies must be more than 0", {"defaults": {"max_replies": 0}}),
    ("max_budget_usd must be more than 0", {"defaults": {"max_budget_usd": 0}}),
    ("max_budget_usd must be more than 0", {"defaults": {"max_budget_usd": float("nan")}}),
    ("compact_threshold must be more than 0", {"defaults": {"compact_threshold": 0}}),
    ("compact_threshold must be more than 0", {"defaults": {"compact_threshold": 1.5}}),
    ("must be one of shared", {"defaults": {"notebooks": "mine"}}),
    ("unknown settings: seat", {"seat": {}}),
):
    why = refused(RosterConfig.from_dict, wrong)
    check(f"a roster is refused: {text}", text in why, why)
good = {"compact_threshold": 1, "temperature": 0, "max_budget_usd": 2}
check("whole numbers are numbers", not refused(RosterConfig.from_dict, {"defaults": good}))
(world.top / "bad.toml").write_text("[seats\n", "utf-8")
check("a broken file is named", "bad.toml" in refused(RosterConfig.load, world.top / "bad.toml"))
check("only .toml and .json", "a .toml or" in refused(RosterConfig.load, world.top / "x.yaml"))


# --- what a kind of pilot cannot do
def problems(value, **defaults):
    spec = RosterConfig.from_dict({"defaults": defaults}).spec(value)
    return " ".join(x for x in get_adapter(spec.kind).problems(spec) if "do not support" in x)


for kind, option, value in (
    ("gemini", "effort", "high"),
    ("claude", "temperature", 0.5),
    ("codex", "max_replies", 800),  # also if it is the usual value
    ("agy", "base_url", "http://127.0.0.1:1"),
    ("opencode", "max_output_tokens", 5),
    ("ollama", "command", ["x"]),
    ("anthropic", "extra_args", []),
    ("openai", "env", {"A": "b"}),
):
    why = problems({"kind": kind, "model": "m", option: value})
    check(f"{kind} refuses {option}", f"{kind} pilots do not support {option}." in why, why)
for kind in ADAPTERS:
    why = problems({"kind": kind, "model": "m", "max_budget_usd": 5})
    holds = kind in ("claude", "openrouter")
    good = (not why) == holds and (holds or "max_budget_usd, because" in why)
    check(f"a budget for {kind} is {'held' if holds else 'refused'}", good, why)
why = problems("codex", max_budget_usd=5)
check("a budget from [defaults] is no false promise", "max_budget_usd" in why, why)
check("claude holds one from [defaults]", not problems("claude:opus", max_budget_usd=5))
small = {"max_context_tokens": 32_000}
spec = RosterConfig.from_dict({"defaults": small}).spec("claude:haiku")
check("a limit too small for Claude Code is ignored in [defaults]", not spec.max_context_tokens)
spec = RosterConfig.from_dict({}).spec({"kind": "claude", **small})
why = get_adapter("claude").problems(spec)
check("and refused as the pilot's own", "at least 100000" in " ".join(why), why)
waits = [PilotSpec(x).table_wait_ms for x in ("claude", "anthropic", "codex")]
check(
    "Claude's pilots ask again before the cache is gone",
    waits[0] == waits[1] < 300_000 < waits[2],
    waits,
)
why = problems("claude", temperature=0.5, max_replies=5)
check("other defaults are only for those they fit", not why, why)
check("a pilot made in code", PilotSpec("gemini", effort="high").own_options() == {"effort"})
spec = PilotSpec("gemini", effort="high")
why = " ".join(get_adapter("gemini").problems(spec))
check("is checked too", "do not support effort" in why, why)


# --- a model or an effort that a cmd pilot's command cannot take
def cmd_pilot(own=None, **defaults):
    table = {"kind": "cmd", "command": [sys.executable], **(own or {})}
    spec = RosterConfig.from_dict({"defaults": defaults}).spec(table)
    return spec, get_adapter("cmd").problems(spec)


for option in ("model", "effort"):
    spec, why = cmd_pilot(**{option: "x"})
    good = (getattr(spec, option), spec.label, why) == (None, "cmd", [])
    check(f"cmd: a {option} from [defaults] without a place is dropped", good, (spec, why))
    for where, args in (("command", [sys.executable, f"{{{option}}}"]), ("extra_args", None)):
        own = {"command": args} if args else {"extra_args": [f"--x={{{option}}}"]}
        spec, why = cmd_pilot(own, **{option: "x"})
        good = getattr(spec, option) == "x" and not why
        check(f"cmd: a {option} from [defaults] with a place in {where} is kept", good, (spec, why))
    for defaults in ({}, {option: "x"}):
        spec, why = cmd_pilot({option: "x"}, **defaults)
        good = getattr(spec, option) == "x" and len(why) == 1 and f"no {{{option}}}" in why[0]
        check(f"cmd: a pilot's own {option} without a place is refused", good, (spec, why))

world.close()
finish()
