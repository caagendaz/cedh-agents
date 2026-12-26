"""Any other agent, started with a command from the roster."""

from ..types import PilotSpec, SeatContext
from .base import CLI_OPTIONS, Adapter, CliAdapter, Launch, write_json, write_mcp_json


class CmdAdapter(CliAdapter):
    """Puts the paths of the pilot's files into the command. If it names no prompt file, the prompt goes to stdin."""

    kind = "cmd"
    supported_options = CLI_OPTIONS | {"effort"}

    def executable(self, spec: PilotSpec) -> list[str]:
        if not spec.command:
            raise ValueError(
                "A cmd pilot needs a command in the roster, with places for its files."
            )
        return super().executable(spec)

    def unplaced(self, spec: PilotSpec) -> set[str]:
        template = [*(spec.command or []), *spec.extra_args]
        return {
            x
            for x in ("model", "effort")
            if getattr(spec, x) and not any(f"{{{x}}}" in argument for argument in template)
        }

    def problems(self, spec: PilotSpec) -> list[str]:
        if not spec.command:
            return Adapter.problems(self, spec) + ["a cmd pilot needs a command"]
        # A model or an effort without a place would be dropped, and pilots.json would still name it.
        unused = [
            f"it has the {x} setting, but its command has no {{{x}}} to take it"
            for x in sorted(self.unplaced(spec), reverse=True)  # model first
        ]
        return super().problems(spec) + unused

    def launch(self, ctx: SeatContext) -> Launch:
        template = self.executable(ctx.spec) + ctx.spec.extra_args
        seat, spec = ctx.assignment, ctx.spec
        config = write_mcp_json(ctx, ctx.workdir / "mcp.json", type="stdio")
        about = {
            "seat": seat.seat,
            "index": seat.index,
            "id": seat.pilot,
            "deck": seat.deck,
            "name": seat.deck_name,
        }
        about |= {"game": seat.game, "table": seat.table, "seats": seat.seats_summary}
        about |= {"primers": seat.primers, "pilot": spec.label, "model": spec.model}
        prompts = {
            "prompt_file": ctx.user_prompt,
            "system_prompt_file": ctx.system_prompt,
            "combined_prompt_file": ctx.combined_prompt,
        }
        places = {
            "workdir": str(ctx.workdir),
            "mcp_config": str(config),
            "seat_json": str(write_json(ctx.workdir / "seat.json", about)),
            "seat": seat.seat,
            "deck": seat.deck,
            "model": spec.model or "",
            "effort": spec.effort or "",
        }
        for place, text in prompts.items():
            file = ctx.workdir / f"{place.removesuffix('_file')}.txt"
            file.write_text(text + "\n", encoding="utf-8", newline="\n")
            places[place] = str(file)
        named = any(f"{{{place}}}" in x for place in prompts for x in template)
        command = []
        for argument in template:
            for place, value in places.items():
                argument = argument.replace(f"{{{place}}}", value)
            command.append(argument)
        return Launch(command, {}, "" if named else ctx.combined_prompt)
