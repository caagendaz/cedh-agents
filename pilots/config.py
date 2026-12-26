"""Who plays which seat, from the command line or from a roster file such as pilots.example.toml."""

import json
import tomllib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import NoneType, UnionType
from typing import get_args, get_origin, get_type_hints

from .adapters import ADAPTERS, get_adapter
from .types import MCP_MODES, NOTEBOOK_MODES, OPTIONS, PilotSpec

SEATS = ("P0", "P1", "P2", "P3")

SPEC_FIELDS = {"kind", *OPTIONS}
_HINTS = get_type_hints(PilotSpec)
POSITIVE = ("wait_ms", "timeout_s", "max_context_tokens", "max_output_tokens", "max_replies")
POSITIVE += ("max_budget_usd",)
# Defaults of the whole run. The other defaults are fields of PilotSpec.
RUN_DEFAULTS = {"mcp_mode": MCP_MODES, "notebooks": NOTEBOOK_MODES, "host": None}


def parse_spec_string(text: str) -> PilotSpec:
    """KIND or KIND:MODEL. Only the first colon counts, because model names have colons of their own."""
    kind, colon, model = text.strip().partition(":")
    if colon and not model:
        raise ValueError(f"{text!r} names no model after the colon.")
    get_adapter(kind)
    return PilotSpec(kind=kind, model=model or None)


def _table(where: str, value: object) -> Mapping:
    if isinstance(value, Mapping):
        return value
    raise ValueError(f"{where} must be a table.")


def _only_known(where: str, table: Mapping, known: Iterable[str]) -> None:
    known = set(known)
    if wrong := sorted(set(table) - known):
        names = ", ".join(sorted(known))
        raise ValueError(f"{where} has unknown settings: {', '.join(wrong)}. Known: {names}.")


def _wanted(value: object, hint: object) -> str | None:
    """What a value must be to fit this annotation of PilotSpec, or None if it fits."""
    if get_origin(hint) is UnionType:  # X | None: a file leaves a setting out, and never says None
        hint = next(x for x in get_args(hint) if x is not NoneType)
    kind = get_origin(hint) or hint
    if kind is list:
        fits = isinstance(value, list) and all(isinstance(x, str) for x in value)
        return None if fits else "a list of strings"
    if kind is dict:
        fits = isinstance(value, Mapping) and all(isinstance(x, str) for x in value.values())
        return None if fits else "a table of strings"
    # type() and not isinstance, because True is an int to Python
    if kind is int:
        return None if type(value) is int else "a whole number"
    if kind is float:
        return None if type(value) in (int, float) else "a number"
    return None if isinstance(value, kind) else "a string"


def check_values(where: str, table: Mapping) -> None:
    """Raises ValueError for a setting of the wrong type or out of range."""
    for key, value in table.items():
        want = _wanted(value, _HINTS.get(key, str))
        if not want and key in POSITIVE and not value > 0:
            want = "more than 0"
        if not want and key == "compact_threshold" and not 0 < value <= 1:
            want = "more than 0, and at most 1"
        if want:
            raise ValueError(f"{where}: {key} must be {want}.")


@dataclass
class RosterConfig:
    """Named pilots, and who plays each seat or each deck."""

    defaults: dict = field(default_factory=dict)
    pilots: dict[str, PilotSpec] = field(default_factory=dict)
    seats: dict[str, PilotSpec] = field(default_factory=dict)
    decks: dict[str, PilotSpec] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> "RosterConfig":
        path = Path(path)
        readers = {".toml": tomllib.loads, ".json": json.loads}
        if path.suffix.lower() not in readers:
            raise ValueError(f"{path}: a roster is a .toml or a .json file.")
        try:
            return cls.from_dict(readers[path.suffix.lower()](path.read_text("utf-8-sig")))
        except ValueError as e:  # also what both readers raise
            raise ValueError(f"{path}: {e}") from e

    @classmethod
    def from_dict(cls, data: Mapping) -> "RosterConfig":
        data = _table("The roster", data)
        _only_known("The roster", data, ("defaults", "pilots", "seats", "decks"))
        for section, table in data.items():
            _table(f"[{section}]", table)
        roster = cls(defaults=dict(data.get("defaults", {})))
        _only_known("[defaults]", roster.defaults, RUN_DEFAULTS.keys() | set(OPTIONS))
        check_values("[defaults]", roster.defaults)
        for key, allowed in RUN_DEFAULTS.items():
            if allowed and roster.defaults.get(key, allowed[0]) not in allowed:
                raise ValueError(f"[defaults]: {key} must be one of {', '.join(allowed)}.")
        for name, table in data.get("pilots", {}).items():
            roster.pilots[name] = roster._from_table(f"[pilots.{name}]", table)
        for seat, value in data.get("seats", {}).items():
            roster.seats[seat_name(seat)] = roster.spec(value, f"[seats] {seat}")
        for deck, value in data.get("decks", {}).items():
            roster.decks[deck] = roster.spec(value, f"[decks] {deck}")
        return roster

    def _with_defaults(self, own: Mapping) -> PilotSpec:
        shared = {k: v for k, v in self.defaults.items() if k in SPEC_FIELDS}
        spec = PilotSpec(**{**shared, **own}, stated=frozenset(own) - {"kind"})
        # A default that does not fit is ignored. The pilot's own setting stays, to be refused.
        unfit = get_adapter(spec.kind).unplaced(spec) - spec.stated
        return replace(spec, **dict.fromkeys(unfit))

    def _from_table(self, where: str, table: object) -> PilotSpec:
        table = _table(where, table)
        _only_known(where, table, SPEC_FIELDS)
        check_values(where, table)
        if "kind" not in table:
            raise ValueError(f"{where} needs a kind: {', '.join(ADAPTERS)}.")
        get_adapter(table["kind"])
        return self._with_defaults(table)

    def spec(self, value: "str | Mapping | PilotSpec", where: str = "The pilot") -> PilotSpec:
        """The pilot behind the name of a profile, a KIND:MODEL string or a table."""
        if isinstance(value, PilotSpec):
            return value
        if not isinstance(value, str):
            return self._from_table(where, value)
        if value in self.pilots:
            return self.pilots[value]
        try:
            short = parse_spec_string(value)
        except ValueError as e:
            profiles = f" Profiles: {', '.join(self.pilots)}." if self.pilots else ""
            raise ValueError(f"{where}: {e}{profiles}") from e
        return self._with_defaults({"kind": short.kind, "model": short.model})


def seat_name(text: str) -> str:
    if text.upper() not in SEATS:
        raise ValueError(f"There is no seat {text!r}. The seats are p0 to p3.")
    return text.upper()


@dataclass
class PilotChoice:
    """Who was asked to play. A seat's own setting comes first, then the one for all, then the roster."""

    roster: RosterConfig = field(default_factory=RosterConfig)
    all_spec: str | PilotSpec | None = None
    seat_overrides: Mapping[str, str | PilotSpec] | None = None
    by_deck: bool = False  # the roster's [decks], not its [seats]. Also if it has no [seats]

    def __post_init__(self):
        own = self.seat_overrides or {}
        self.seat_overrides = {seat_name(k): v for k, v in own.items()}
        self.by_deck = self.by_deck or not self.roster.seats

    def before_the_roster(self, seat: str) -> PilotSpec | None:
        """The pilot that the caller named for this seat, if any."""
        value = self.seat_overrides.get(seat, self.all_spec)
        return None if value is None else self.roster.spec(value, seat)

    @staticmethod
    def nobody(who: str) -> ValueError:
        return ValueError(f"Nobody plays {who}. Name a pilot for it, or for all.")


def resolve_seat_specs(decks: Sequence[str], choice: PilotChoice) -> list[PilotSpec]:
    """The pilot of each seat, for the decks of P0 to P3 in that order."""
    specs = []
    for seat, deck in zip(SEATS, decks, strict=True):
        spec = choice.before_the_roster(seat)
        if spec is None:
            usual = choice.roster.decks if choice.by_deck else choice.roster.seats
            spec = usual.get(deck if choice.by_deck else seat)
        if spec is None:
            raise choice.nobody(f"{seat} ({deck})")
        specs.append(replace(spec, extra_args=list(spec.extra_args), env=dict(spec.env)))
    return specs


def possible_specs(choice: PilotChoice) -> list[tuple[str, PilotSpec]]:
    """Every pilot that could get a seat before the decks are drawn, each with where it was named.

    Raises ValueError for a seat that nobody could play, so that no game is drawn for it."""
    found, left_to_the_draw = [], []
    for seat in SEATS:
        spec = choice.before_the_roster(seat)
        if spec is None and choice.by_deck:
            left_to_the_draw.append(seat)
            continue
        spec = spec or choice.roster.seats.get(seat)
        if spec is None:
            raise choice.nobody(seat)
        found.append((seat, spec))
    if left_to_the_draw:
        if not choice.roster.decks:
            raise choice.nobody(left_to_the_draw[0])
        found += [(f"[decks] {deck}", spec) for deck, spec in choice.roster.decks.items()]
    return found
