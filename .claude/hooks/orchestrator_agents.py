#!/usr/bin/env python3
"""Hook of the game-orchestrator agent: it starts pilots and no other agent. It holds every seat's token.

The `Agent(pilot)` in its tools does not see to this: Claude Code ignores the parentheses in a subagent. Claude Code runs
this before each Agent call, with the call as JSON on stdin. Exit code 2 refuses the call."""

import json
import sys

call = json.load(sys.stdin)
if call["tool_input"].get("subagent_type") != "pilot":
    print('You may start only pilots: give subagent_type "pilot".', file=sys.stderr)
    sys.exit(2)
