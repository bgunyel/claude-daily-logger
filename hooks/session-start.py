"""
SessionStart hook for claude-daily-logger.

Lightweight bootstrap. Checks if any ancestor of the current cwd is
registered in ~/.claude/memory-compiler/projects.json. If a registered
ancestor is found, exits silently (zero context pollution). If not,
injects a short instruction asking Claude to prompt the user for the
project root and daily log directory, then persist them via
scripts/registry.py.

No knowledge injection, no API calls.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from registry import find_git_toplevel, resolve_project_key


def main() -> None:
    try:
        raw = sys.stdin.read()
        hook_input = json.loads(raw) if raw else {}
    except (json.JSONDecodeError, ValueError):
        hook_input = {}

    cwd_str = hook_input.get("cwd") or os.getcwd()
    cwd = Path(cwd_str).resolve()

    if resolve_project_key(cwd) is not None:
        print(json.dumps({}))
        return

    git_top = find_git_toplevel(cwd)
    git_line = git_top if git_top else "(not in a git repository)"

    registry_script = ROOT / "scripts" / "registry.py"

    instruction = f"""## claude-daily-logger: project not yet registered

No registered project contains this working directory, so daily logging is not active here yet.

- Working directory: `{cwd}`
- Git top-level (informational only): `{git_line}`

**On the user's first turn, ask them these two questions in order:**

1. "What should be the project root for daily logging? **Default: `{cwd}`.** Accept the default unless you want this directory to share logs with a broader parent directory (for example, registering `{git_top or '<some parent>'}` instead would make every subdirectory of that parent use the same daily log)."

2. "Where should the daily logs be stored? Please provide an absolute path. There is no default — type the full path."

Once they answer both, run this Bash command to persist the mapping:

```
uv run --directory {ROOT} python {registry_script} register '<PROJECT_ROOT>' '<DAILY_LOG_DIR>'
```

After registration, `SessionEnd` and `PreCompact` hooks will silently resolve any future Claude Code session started inside `<PROJECT_ROOT>` (or any of its subdirectories) to that daily log directory. Do not ask these questions again unless the user explicitly asks to re-register.
"""

    output = {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": instruction,
        }
    }
    print(json.dumps(output))


if __name__ == "__main__":
    main()
