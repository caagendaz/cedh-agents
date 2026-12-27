"""claude_compact.py print|save FILE : what Claude Code runs when it summarizes a pilot's game to shorten it.

print writes FILE to stdout, which Claude Code takes as instructions for the summary. save adds the summary that Claude
Code gives on stdin to FILE, one JSON object in a line, without the paths of this machine that come with it. Runs by
itself, outside the package."""

import json
import sys
from pathlib import Path

action, file = sys.argv[1], Path(sys.argv[2])
if action == "print":
    sys.stdout.buffer.write(file.read_bytes())
else:
    said = json.loads(sys.stdin.buffer.read())
    with file.open("a", encoding="utf-8", newline="\n") as log:
        log.write(json.dumps({"summary": said.get("compact_summary")}, ensure_ascii=False) + "\n")
