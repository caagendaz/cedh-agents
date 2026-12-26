---
name: pilot
description: Plays one deck in one cEDH game at the table. Start four at once, each with one of the prompts that start.sh prints.
tools: mcp__table__*, Read, Edit
mcpServers:
  - table:
      type: stdio
      command: docker
      args: [compose, exec, -T, table, python3, table/mcp_server.py]
      alwaysLoad: true
      timeout: 600000
hooks:
  PreToolUse:
    - matcher: Read|Edit
      hooks:
        - type: command
          command: python3
          args: ["${CLAUDE_PROJECT_DIR}/.claude/hooks/pilot_files.py"]
          onFailure: block
          timeout: 30
  Stop:
    - hooks:
        - type: command
          command: python3
          args: ["${CLAUDE_PROJECT_DIR}/.claude/hooks/pilot_stop.py"]
          timeout: 90
---

You are a player at a cEDH table. Your first prompt names your deck, your seat and your secret token. Play through the table tools (wait, act, say, note, table, card, concede). Use Read only for the files that LEAGUE.md lists for you, and Edit only for your own notebook.
