"""What the hooks of the pilot agent know about the pilot that they run for: its first prompt."""

import json
from pathlib import Path


def first_prompt(call):
    """The first message of the pilot's transcript, as JSON text. call is what Claude Code gives the hook."""
    transcript = Path(call.get("agent_transcript_path") or call["transcript_path"])
    if "agent_id" in call and transcript.stem != f"agent-{call['agent_id']}":
        # Claude Code gives the transcript of the session that started the pilot
        folder = transcript.with_suffix("") / "subagents"
        transcript = folder / f"agent-{call['agent_id']}.jsonl"
    with transcript.open(encoding="utf-8") as lines:
        first = next(
            (entry for entry in map(json.loads, lines) if entry.get("type") == "user"), None
        )
    if first is None:
        raise ValueError(f"{transcript} has no message of a user")
    return json.dumps(first["message"]["content"])
