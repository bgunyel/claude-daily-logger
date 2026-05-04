# claude-daily-logger

> Per-project daily logs of every [Claude Code](https://docs.claude.com/en/docs/claude-code) session you run, written automatically. No knowledge base, no retrieval, no cross-session synthesis. Pure logging.

Each project you work in gets its own daily log directory containing one
`YYYY-MM-DD.md` file per day. Whenever a Claude Code session ends — or
its context auto-compacts — the conversation is summarized into a
structured entry and appended to today's file.

The tool is entirely local. It runs on Claude Code hooks, dispatches a
small background flush job, and uses your existing Claude subscription
through the Claude Agent SDK (no separate API key required).

---

## Table of contents

1. [What you get](#what-you-get)
2. [How it works](#how-it-works)
3. [Relationship to upstream](#relationship-to-upstream)
4. [Requirements](#requirements)
5. [Installation](#installation)
6. [First-time use: registering a project](#first-time-use-registering-a-project)
7. [Daily log format](#daily-log-format)
8. [Registry semantics](#registry-semantics)
9. [Operational commands](#operational-commands)
10. [Configuration](#configuration)
11. [File and directory map](#file-and-directory-map)
12. [Troubleshooting](#troubleshooting)
13. [Disabling logging](#disabling-logging)
14. [What this tool intentionally does *not* do](#what-this-tool-intentionally-does-not-do)
15. [Provenance and design docs](#provenance-and-design-docs)

---

## What you get

For each project you register, a daily Markdown file like:

```markdown
# Daily Log: 2026-05-04

## Sessions

### Session (15:37)

**Context:** Refactoring the SessionEnd hook to use the correct payload field.

**Key Exchanges:**
- Discovered the hook input uses `reason`, not `source`.
- Confirmed by inspecting raw hook payloads in flush.log.

**Decisions Made:**
- Patch the field name and ship; no need for a deprecation shim.

**Lessons Learned:**
- Claude Code's hook field names changed; always verify against current docs.

**Action Items:**
- Backfill the same fix in pre-compact.py if it ever uses `source`.

### Session (18:22)

... next flush ...
```

Bullet points: append-only, one file per day per project, untouched by
later sessions.

---

## How it works

```
   Claude Code session in <cwd>
          │
          ▼
 ┌──────────────────────┐
 │   SessionStart hook  │   registry lookup only — no API calls
 │  (session-start.py)  │
 └──────────┬───────────┘
            │ project unregistered?
            ▼
   inject a one-time bootstrap message;
   Claude asks the user for project root
   + log dir, then writes both to the registry
            │
            ▼
   ... conversation continues normally ...
            │
            ▼
 ┌──────────────────────────────────┐
 │   SessionEnd or PreCompact hook  │   extract recent transcript turns,
 │   (session-end.py /              │   resolve daily_log_dir from registry,
 │    pre-compact.py)               │   spawn flush.py in the background
 └──────────────┬───────────────────┘
                │
                ▼
 ┌──────────────────────┐
 │       flush.py       │   one Claude Agent SDK call, max_turns=2,
 │  (background, async) │   no tools — produces a structured entry
 └──────────┬───────────┘   or returns FLUSH_OK to skip silently
            │
            ▼
   <daily_log_dir>/YYYY-MM-DD.md
   (created on first write of day, appended thereafter)
```

**Key invariants:**

- Hooks do **no** network I/O. They read transcript JSONL, look up the
  registry, and spawn a detached subprocess. They exit in well under a
  second.
- Only `flush.py` calls the Claude Agent SDK, and it is fully detached
  from your Claude Code session — it cannot block your prompt.
- Nothing is ever written *inside* the project being logged. Global
  state lives in `~/.claude/memory-compiler/`; per-project log files
  live wherever you chose at registration time.
- A bootstrap-only session (where you only register the project and
  close) leaves no trace — the daily log file is not even created.

For the full architecture, design rationale, and edge-case behavior, see
[`DESIGN.md`](DESIGN.md).

---

## Relationship to upstream

This repo was scaffolded by copying and trimming
[`claude-memory-compiler`](https://github.com/coleam00/claude-memory-compiler),
which is itself adapted from
[Karpathy's LLM Knowledge Base](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f).

The upstream tool does much more: it compiles daily logs into a
structured knowledge base with concept articles, connection articles,
Q&A entries, a master index, and seven lint checks. **All of that was
deliberately dropped.** Only the daily-log flush path survived, plus a
new first-time registration flow built on top of it.

Refer to the upstream repo for the full knowledge-base architecture if
you ever want that layer back. Upstream's `AGENTS.md` is the
authoritative spec for that system. See also
[§ 13 of `DESIGN.md`](DESIGN.md) for the full list of upstream features
that were intentionally excluded here.

---

## Requirements

- **Python ≥ 3.12**
- **[`uv`](https://github.com/astral-sh/uv)** (used by the hooks to
  invoke the venv regardless of cwd)
- **Claude Code** installed and configured with a Claude subscription
  (the Agent SDK reads `~/.claude/.credentials.json`).
- Linux or macOS. (Windows is untested; the subprocess-detach path
  includes a `CREATE_NO_WINDOW` flag but the rest has not been validated
  on Windows.)

---

## Installation

### 1. Clone and install dependencies

```bash
git clone https://github.com/bgunyel/claude-daily-logger.git
cd claude-daily-logger
uv sync
```

This creates `.venv/` and installs `claude-agent-sdk` and `tzdata`.

### 2. Register the hooks in `~/.claude/settings.json`

Add the following to your global Claude Code settings file. If a
`hooks` section already exists, merge these entries into it.

```json
{
  "hooks": {
    "SessionStart": [
      {
        "matcher": "",
        "hooks": [
          {
            "type": "command",
            "command": "uv run --directory /ABSOLUTE/PATH/TO/claude-daily-logger python hooks/session-start.py",
            "timeout": 5
          }
        ]
      }
    ],
    "SessionEnd": [
      {
        "matcher": "",
        "hooks": [
          {
            "type": "command",
            "command": "uv run --directory /ABSOLUTE/PATH/TO/claude-daily-logger python hooks/session-end.py",
            "timeout": 10
          }
        ]
      }
    ],
    "PreCompact": [
      {
        "matcher": "",
        "hooks": [
          {
            "type": "command",
            "command": "uv run --directory /ABSOLUTE/PATH/TO/claude-daily-logger python hooks/pre-compact.py",
            "timeout": 10
          }
        ]
      }
    ]
  }
}
```

Replace `/ABSOLUTE/PATH/TO/claude-daily-logger` with the actual path to
your clone. The `--directory` flag is what lets `uv` find the venv no
matter where you launch Claude Code from.

> Tip: keep a backup of your existing settings file first
> (`cp ~/.claude/settings.json ~/.claude/settings.json.bak-$(date +%s)`).

### 3. (Optional) Verify installation

```bash
cd /ABSOLUTE/PATH/TO/claude-daily-logger
uv run python scripts/registry.py list
# (no projects registered)
```

You're done. The first time you launch `claude` in a new project, the
bootstrap will trigger.

---

## First-time use: registering a project

When you launch Claude Code in a directory that has no registered
ancestor, the `SessionStart` hook injects a short bootstrap instruction
into the conversation. On your **first user turn**, Claude will ask
two questions:

1. **"What should be the project root for daily logging?"**
   - Default suggestion: the current working directory.
   - You can override with any parent path. For example, if you want a
     whole git monorepo to share one log, point at the monorepo root.
2. **"Where should the daily logs be stored?"**
   - You must type an absolute path. There is no default.
   - The path will be created if it does not exist.

Claude then runs the equivalent of:

```bash
uv run --directory /PATH/TO/claude-daily-logger \
  python scripts/registry.py register '<PROJECT_ROOT>' '<DAILY_LOG_DIR>'
```

After that, every Claude Code session you launch inside `<PROJECT_ROOT>`
(or any subdirectory of it) writes to `<DAILY_LOG_DIR>/YYYY-MM-DD.md`.
The bootstrap will not fire again for that project.

### If you close Claude right after registering

No daily log file is created. The Agent SDK summarizer recognizes the
session as a registration-only flow and returns `FLUSH_OK`, leaving
your log directory untouched.

---

## Daily log format

```markdown
# Daily Log: YYYY-MM-DD

## Sessions

### Session (HH:MM)

**Context:** ...
**Key Exchanges:** ...
**Decisions Made:** ...
**Lessons Learned:** ...
**Action Items:** ...

### Session (HH:MM)

...
```

- Header is written once, on the first flush of the day, in `"x"`
  (exclusive create) mode — concurrent first-of-day flushes will not
  duplicate it.
- Subsequent flushes append a new `### Session (HH:MM)` block. Existing
  content is never read or rewritten.
- If the Agent SDK call fails, the error is appended under a
  `### Flush Error (HH:MM)` block instead, so failures surface in the
  log itself.

---

## Registry semantics

The registry lives at `~/.claude/memory-compiler/projects.json`:

```json
{
  "/home/me/projects/web-app": {
    "daily_log_dir": "/home/me/projects/web-app/daily",
    "created_at": "2026-04-13T16:45:22+03:00"
  },
  "/home/me/projects/data-pipeline": {
    "daily_log_dir": "/home/me/projects/data-pipeline/daily",
    "created_at": "2026-04-13T16:50:11+03:00"
  }
}
```

**Resolution rule:** for a given cwd, the resolver returns the
**longest registered key that is an ancestor of (or equal to) the
cwd**. If none match, it returns `None` and the bootstrap fires.

This means subdirectories inherit a parent project's log dir, but
sibling sub-projects under the same git monorepo can each be their own
boundary. Git toplevel is **not** used for resolution — it is shown
informationally during the bootstrap, but the registry is the single
source of truth.

### Resolution examples

Given the registry above, plus a third project at
`~/code/claude-daily-logger`:

| cwd                                       | Resolves to                  |
|-------------------------------------------|------------------------------|
| `~/code/claude-daily-logger`              | `~/code/claude-daily-logger` |
| `~/code/claude-daily-logger/hooks`        | `~/code/claude-daily-logger` |
| `~/projects/web-app`                      | `…/web-app`                  |
| `~/projects/web-app/drafts`               | `…/web-app`                  |
| `~/projects/data-pipeline`                | `…/data-pipeline`            |
| `~/projects/new-thing`                    | `None` → bootstrap fires     |
| `~/projects` (the monorepo root)          | `None` → bootstrap fires     |
| `/tmp/scratch`                            | `None` → bootstrap fires     |

Non-git directories are fully supported — anything you register works.

---

## Operational commands

All commands run from the repo root (so `uv` finds the venv):

```bash
cd /PATH/TO/claude-daily-logger

# Show all registered projects
uv run python scripts/registry.py list

# Check what key a given cwd resolves to
uv run python scripts/registry.py resolve /path/to/dir

# Look up a specific project's log dir
uv run python scripts/registry.py get /path/to/project

# Manually register (or re-register to overwrite) a project
uv run python scripts/registry.py register /path/to/project /path/to/daily/logs

# See git toplevel for a cwd (used informationally by the bootstrap)
uv run python scripts/registry.py git-toplevel /path/to/dir
```

### Watching the log live

```bash
tail -f ~/.claude/memory-compiler/flush.log
```

Every hook invocation, every spawned flush, and every Agent SDK result
gets a line here. This is the first place to look if a daily log isn't
appearing.

---

## Configuration

There is no config file — by design. The handful of tunables live as
constants at the top of each script:

| Constant             | File                                             | Default | Purpose                                                             |
|----------------------|--------------------------------------------------|---------|---------------------------------------------------------------------|
| `MAX_TURNS`          | `hooks/session-end.py`, `hooks/pre-compact.py`   | 30      | Recent turns to extract from the transcript before flushing.        |
| `MAX_CONTEXT_CHARS`  | same                                             | 15000   | Hard cap on context size sent to the summarizer.                    |
| `MIN_TURNS_TO_FLUSH` | `hooks/session-end.py`                           | 1       | Minimum turn count before SessionEnd will flush.                    |
| `MIN_TURNS_TO_FLUSH` | `hooks/pre-compact.py`                           | 5       | Higher minimum for PreCompact (avoid noise from short compactions). |
| Dedup window         | `scripts/flush.py`                               | 60s     | Skip a flush if the same session_id flushed within the last minute. |

Paths are centralized in [`scripts/config.py`](scripts/config.py):
`GLOBAL_STATE_DIR`, `REGISTRY_FILE`, `LAST_FLUSH_FILE`, `FLUSH_LOG_FILE`.

---

## File and directory map

```
claude-daily-logger/                     (this repo)
├── README.md                             (this file)
├── DESIGN.md                             (full internal design doc)
├── pyproject.toml
├── .gitignore
├── hooks/
│   ├── session-start.py                  (bootstrap injector)
│   ├── session-end.py                    (capture on session end)
│   └── pre-compact.py                    (capture before compaction)
└── scripts/
    ├── config.py                         (path constants)
    ├── registry.py                       (resolver + CLI)
    └── flush.py                          (background Agent SDK worker)

~/.claude/memory-compiler/                (global state — created on first run)
├── projects.json                         (the registry)
├── last-flush.json                       (60s dedup state)
├── flush.log                             (hook + flush observability)
└── session-flush-<id>-<timestamp>.md     (temp context files, auto-deleted)

<your-chosen-daily-log-dir>/              (per project)
└── YYYY-MM-DD.md                         (append-only daily entries)
```

> The state directory is named `memory-compiler/` for historical
> reasons — this tool was scaffolded from the
> [`claude-memory-compiler`](https://github.com/coleam00/claude-memory-compiler)
> project. The path is kept stable so existing setups don't break.

---

## Troubleshooting

### "I registered a project but no daily log is being written"

1. Tail the flush log:
   ```bash
   tail -50 ~/.claude/memory-compiler/flush.log
   ```
2. Look for `SKIP:` lines:
   - **`no registered ancestor for cwd <X>`** — the registered key is
     not actually an ancestor of your cwd. Run
     `uv run python scripts/registry.py resolve <cwd>` to confirm.
     Re-register with the correct prefix if needed.
   - **`empty context`** — the session had no extractable text (e.g.,
     pure tool use). Normal for trivial sessions.
   - **`only N turns (min M)`** — the session was shorter than the
     minimum threshold for that hook.
3. If no `SessionEnd fired` line appears, the hook is not running —
   verify your `~/.claude/settings.json` paths are absolute and
   correct.

### "The bootstrap keeps re-asking even after I registered"

Most likely cause: you registered a path that doesn't actually contain
your cwd (relative path, symlink, typo). All paths are normalized via
`Path.resolve()`, so symlinks should be fine, but typos won't be.

```bash
uv run python scripts/registry.py resolve <your-cwd>
uv run python scripts/registry.py list
```

If `resolve` returns `(none)` but `list` shows the project, the
registered key is not an ancestor of your cwd. Re-register with the
correct prefix.

### "The hook is timing out"

Hooks should run in well under a second. If they're slow:

- First-time `uv run` can take 10s+ while resolving and downloading
  packages. Run `uv sync` once interactively to warm the cache.
- Check that `~/.claude/memory-compiler/` is writable.
- Check for stuck flush subprocesses: `ps aux | grep flush.py`.

### "I'm seeing a `Flush Error` block in my daily log"

That means the Agent SDK call failed. The error type and message are
included in the block. Common causes:

- Network issue or transient API blip — retry on the next session.
- Auth — confirm `~/.claude/.credentials.json` exists and is current.
- SDK version drift — `uv sync` and confirm `claude-agent-sdk` is
  installed.

---

## Disabling logging

Two options:

1. **Per-session disable** — comment out or remove the `hooks` section
   in `~/.claude/settings.json`. Re-add to re-enable.
2. **Global mute** — rename the state directory:
   ```bash
   mv ~/.claude/memory-compiler ~/.claude/memory-compiler.disabled
   ```
   The hooks will recreate an empty dir on next run. With no registry
   entries, every session either bootstraps (if you engage with the
   prompt) or is silently skipped.

---

## What this tool intentionally does *not* do

This repo was scaffolded from
[`claude-memory-compiler`](https://github.com/coleam00/claude-memory-compiler),
which itself is adapted from
[Karpathy's LLM Knowledge Base](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f).
The upstream tool builds a structured knowledge base on top of daily
logs. **All of that has been deliberately removed.** Specifically, this
tool does *not* include:

- A knowledge-article compiler (`compile.py`).
- Knowledge-base retrieval (`query.py`).
- Health/lint checks (`lint.py`).
- Session-start knowledge injection.
- End-of-day auto-compilation triggers.
- Daily-log SHA tracking and cumulative cost reporting.

If you want any of that layer back, the upstream repo is the
reference. See [`DESIGN.md` § 13](DESIGN.md) for the full list.

---

## Provenance and design docs

- **Scaffolded:** 2026-04-13
- **Based on:** [`claude-memory-compiler`](https://github.com/coleam00/claude-memory-compiler)
  by [@coleam00](https://github.com/coleam00), itself adapted from
  Karpathy's LLM Knowledge Base architecture.
- **Stripped to:** daily-log-only flow + per-project registry +
  hierarchy-aware resolution.
- **Runtime:** Claude Code hooks + Claude Agent SDK (uses your existing
  Claude subscription; no separate API credits).

For the full design rationale — every decision and why it was made —
see [`DESIGN.md`](DESIGN.md).