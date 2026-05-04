# claude-daily-logger — Design & Reference

> Comprehensive internal documentation. Read this before modifying the repo or
> before re-explaining the system to a future Claude session.

---

## 1. What this is

A minimal Claude Code companion that captures each conversation into a
per-project **daily log** file. Nothing else — no knowledge compilation, no
retrieval, no cross-session synthesis, no index. Pure logging.

- Hooks run system-wide from `~/.claude/settings.json`, so the tool activates
  for every Claude Code session regardless of where you launch it.
- Each distinct project you work in has its own daily log directory chosen by
  you on first run.
- Within a day, entries are appended to a single `YYYY-MM-DD.md` file per
  project; previous entries are never rewritten.

The tool is stored at:

```
/home/bgunyel/source/ai/claude-daily-logger/
```

Its global state (registry, dedup, log file) lives at:

```
~/.claude/memory-compiler/
```

The directory name `memory-compiler` is historical — it was kept so the state
location stays stable even if the tool name changes later.

---

## 2. Relationship to upstream

This repo was scaffolded by copying and trimming
[claude-memory-compiler](https://github.com/coleam00/claude-memory-compiler),
which is itself adapted from
[Karpathy's LLM Knowledge Base](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f).

The upstream tool does much more: it compiles daily logs into a structured
knowledge base with concept articles, connection articles, Q&A entries, a
master index, and seven lint checks. **All of that was deliberately dropped.**
Only the daily-log flush path survived, plus a new first-time registration
flow built on top of it.

The original repo is preserved untouched at:

```
/home/bgunyel/source/ai/3rd-party/claude-memory-compiler
```

Refer to it for the full knowledge-base architecture if you ever want that
layer back. Upstream's `AGENTS.md` is the authoritative spec for that system.

---

## 3. Design decisions (the Q&A that shaped this)

These were answered in conversation before implementation and are recorded
here so future sessions do not re-debate them.

| # | Decision | Rationale |
|---|----------|-----------|
| 1 | **System-wide hooks** in `~/.claude/settings.json`, not per-project. | One install, every Claude session benefits. No per-project setup step. |
| 2 | **Only `SessionEnd`, `PreCompact`, and a tiny `SessionStart` bootstrap** are enabled. | User rejected the upstream knowledge-injection `SessionStart`. The tiny bootstrap only fires when a project needs registration. |
| 3 | **Per-project daily log directories**, location chosen by user. | User explicitly does not want a central dump; different projects live in different doc trees. |
| 4 | **No default suggested log dir** in the bootstrap prompt. | User types the full absolute path every time a new project is registered. Avoids wrong guesses. |
| 5 | **Every Claude run gets logged**, regardless of cwd. | No cwd filtering or allowlists — if the project is registered, the session is logged. |
| 6 | **Project boundary = longest registered ancestor**, not git toplevel. | User's doc monorepo (`~/Documents/Technical/Projects/project-documents`) contains independent sub-projects that must have separate logs. Git toplevel would incorrectly merge them. |
| 7 | **Non-git directories are allowed** — project key can be any absolute path. | Daily logging should not require the working directory to be a git repo. |
| 8 | **Compiler repo itself is not special-cased.** | Treated like any other project. |
| 9 | **Keep upstream `compile.py`, `query.py`, `lint.py`, `AGENTS.md`, `knowledge/` in the original repo** (not here). | Future option to re-enable the KB layer without re-cloning. This repo stays pure. |
| 10 | **Daily log template uses only `## Sessions`** (no `## Memory Maintenance`). | Upstream's template had a cosmetic bug where entries landed under the wrong heading. Fixed here. |
| 11 | **`FLUSH_OK` sessions leave the daily log untouched** — the file is not even created. | Bootstrap-only sessions (where you register and close without real work) produce no trace. |
| 12 | **First flush of the day creates the file; later flushes append-only.** | Race-safe via `open("x")` for header + `open("a")` for entries. Existing content is never read or rewritten. |

---

## 4. Architecture overview

```
   Claude Code session in <cwd>
          │
          ▼
 ┌──────────────────────┐
 │   SessionStart hook  │    registry lookup only
 │  (session-start.py)  │◄────────────┐
 └──────────┬───────────┘             │
            │                         │
            │ project                 │
            │ unregistered?           │   reads
            ▼                         │
  [inject bootstrap message           │
   into conversation,                 │
   Claude asks user for               │
   project root + log dir]            │
            │                         │
            ▼                         │
    ┌───────────────┐                 │
    │ registry.py   │ ───────────────►│  ~/.claude/memory-compiler/
    │ register <r>  │                 │     projects.json
    │          <d>  │                 │
    └───────────────┘                 │
                                      │
   ... conversation continues ...     │
                                      │
   SessionEnd or PreCompact fires     │
          │                           │
          ▼                           │
 ┌──────────────────────┐             │
 │   session-end.py or  │             │
 │   pre-compact.py     │─────────────┘
 │  - extract turns     │
 │  - resolve project   │ reads
 │  - spawn flush.py    │ registry
 └──────────┬───────────┘
            │ background subprocess
            ▼
 ┌──────────────────────┐
 │       flush.py       │
 │  - Agent SDK call    │  uses Claude
 │  - append to daily   │  subscription,
 │    log (or FLUSH_OK) │  max_turns=2
 └──────────┬───────────┘
            │
            ▼
  <daily_log_dir>/YYYY-MM-DD.md
  (created on first write of day,
   appended to thereafter)
```

**Key invariants:**
- Hooks do no API calls. They are pure local I/O and spawn `flush.py` in the
  background. They exit within a second.
- `flush.py` is the only component that calls the Claude Agent SDK. It runs
  detached from the Claude Code process and cannot block the user.
- Nothing is ever written inside the project being logged. All state is
  either in `~/.claude/memory-compiler/` (global) or in the user-chosen
  `daily_log_dir` (per project).

---

## 5. Component reference

### `hooks/session-start.py`
Tiny bootstrap. Reads `cwd` from the hook input JSON, calls
`resolve_project_key(cwd)`. If the result is not `None`, emits `{}` and
exits silently. If `None`, emits
`hookSpecificOutput.additionalContext` containing an instruction for
Claude to:

1. Ask the user for a project root (default: `cwd`).
2. Ask the user for a daily log directory (no default).
3. Run `scripts/registry.py register <root> <logdir>` via the Bash tool.

Also computes `find_git_toplevel(cwd)` and includes it in the bootstrap
message as *informational only* — the user can optionally use it as the
project root if they want the whole monorepo to share one log.

**This hook never asks twice.** Once the registry contains any ancestor
of the current cwd, the hook exits silently forever.

### `hooks/session-end.py`
Fires when a Claude Code session ends. Reads the JSONL transcript path
from the hook input, extracts the last 30 conversation turns (~15k
chars) as markdown, resolves the project key, and spawns `flush.py` as
a background subprocess with three arguments: context file, session id,
daily log dir.

- Minimum turns to flush: **1** (any real session).
- Recursion guard: if `CLAUDE_INVOKED_BY` env var is set, exits
  immediately (prevents flush.py's internal Agent SDK call from
  re-triggering this hook).
- Skips silently if no registered ancestor is found for the current
  cwd — no error, no log pollution.
- Temp context file is written to `~/.claude/memory-compiler/` so it
  never touches the project directory.

### `hooks/pre-compact.py`
Same structure as `session-end.py`, but fires **before** Claude Code
auto-compacts its context window. Critical for long sessions: without
this, intermediate context is summarized and lost before SessionEnd
ever fires.

- Minimum turns to flush: **5** (avoid noise from very short
  auto-compactions).
- Guards against the known Claude Code bug where `transcript_path`
  can be empty in the hook input.

### `scripts/config.py`
Path constants only. No logic.

```
ROOT_DIR          = repo root
SCRIPTS_DIR       = ROOT_DIR/scripts
HOOKS_DIR         = ROOT_DIR/hooks
GLOBAL_STATE_DIR  = ~/.claude/memory-compiler
REGISTRY_FILE     = GLOBAL_STATE_DIR/projects.json
LAST_FLUSH_FILE   = GLOBAL_STATE_DIR/last-flush.json
FLUSH_LOG_FILE    = GLOBAL_STATE_DIR/flush.log
```

Plus `now_iso()`, `today_iso()`, `ensure_global_state_dir()` helpers.

### `scripts/registry.py`
The heart of the project-boundary logic. Both a Python module (imported
by the hooks) and a CLI (invoked by Claude to register new projects).

Public functions:

- **`resolve_project_key(cwd: Path) -> str | None`**
  Walks the registry and returns the **longest** key that is an
  ancestor of (or equal to) `cwd`. Returns `None` if no match. This is
  how subdirectories inherit their parent project's log dir while
  sibling sub-projects under the same git monorepo stay independent.

- **`get_daily_log_dir(project_key: str) -> str | None`**
  Direct registry lookup. Returns the stored log dir for an exact key.

- **`register_project(project_key, daily_log_dir)`**
  Writes an entry to `projects.json` with a `created_at` timestamp.
  Both inputs are absolute paths (resolved before storing).

- **`find_git_toplevel(cwd: Path) -> str | None`**
  Informational helper — runs `git -C <cwd> rev-parse --show-toplevel`
  for display in the bootstrap message. **Not** used by the resolver.

CLI commands:

```
registry.py resolve <cwd>         # print resolved key or "(none)"
registry.py get <project_key>     # print daily_log_dir or empty
registry.py register <key> <dir>  # persist a mapping
registry.py list                  # dump all registered projects
registry.py git-toplevel <cwd>    # print git top-level or "(none)"
```

### `scripts/flush.py`
Background worker. Spawned by both hooks. Does one Agent SDK call with
`max_turns=2` and `allowed_tools=[]`, asking Claude to extract a
structured daily log entry from the last ~30 turns.

The Agent SDK is invoked via the user's Claude subscription (no API
key needed) because the `~/.claude/.credentials.json` file is read by
the SDK automatically.

Three possible responses from the LLM:

- **`FLUSH_OK`** — nothing worth saving. Daily log file is **not
  created or touched**. The session leaves no trace. Used for
  bootstrap-only sessions and trivial exchanges.
- **`FLUSH_ERROR: ...`** — the Agent SDK call failed. Error text is
  appended to today's daily log under a `Flush Error` heading so you
  can see it.
- **Anything else** — the structured entry is appended under a
  `Session` heading.

Additional behaviors:
- Deduplication window: 60 seconds, keyed by `session_id`. If the same
  session fires both `PreCompact` and `SessionEnd` within a minute, the
  second flush is skipped.
- Temp context file is deleted after reading.
- All observability goes to `~/.claude/memory-compiler/flush.log` —
  stdout/stderr are sent to DEVNULL because the background subprocess
  is fully detached.

### `pyproject.toml`
Two runtime dependencies: `claude-agent-sdk>=0.1.29` and
`tzdata>=2024.1`. Python 3.12+, managed by `uv`.

### `.gitignore`
Excludes `.venv`, `__pycache__`, `uv.lock`, macOS noise.

---

## 6. Registry semantics (hierarchy resolution)

The registry `~/.claude/memory-compiler/projects.json` looks like:

```json
{
  "/home/bgunyel/Documents/.../project-documents/clause-and-effect": {
    "daily_log_dir": "/home/bgunyel/Documents/.../clause-and-effect/daily",
    "created_at": "2026-04-13T16:45:22+03:00"
  },
  "/home/bgunyel/Documents/.../project-documents/micelio-data": {
    "daily_log_dir": "/home/bgunyel/Documents/.../micelio-data/daily",
    "created_at": "2026-04-13T16:50:11+03:00"
  }
}
```

The **resolver** does not care about git at all. It only compares path
prefixes. For a given `cwd`, it scans all keys and returns the longest
one that is an ancestor of (or equal to) cwd. If none match, it
returns `None`, which triggers the bootstrap the next time
`SessionStart` fires in that dir.

### Resolution examples

Registry state: `clause-and-effect` and `micelio-data` (as above), plus
`~/source/ai/claude-daily-logger`.

| cwd at session start | Resolved key |
|---|---|
| `~/source/ai/claude-daily-logger` | `~/source/ai/claude-daily-logger` |
| `~/source/ai/claude-daily-logger/hooks` | `~/source/ai/claude-daily-logger` (ancestor) |
| `~/Documents/.../project-documents/clause-and-effect` | `…/clause-and-effect` |
| `~/Documents/.../project-documents/clause-and-effect/drafts` | `…/clause-and-effect` (ancestor) |
| `~/Documents/.../project-documents/micelio-data` | `…/micelio-data` |
| `~/Documents/.../project-documents/new-project` | `None` → bootstrap fires |
| `~/Documents/.../project-documents` (monorepo root) | `None` → bootstrap fires |
| `/tmp/scratch` | `None` → bootstrap fires |

### Why this design beats git toplevel

If the resolver used git toplevel, all of `clause-and-effect`,
`micelio-data`, etc. would resolve to `~/Documents/.../project-documents`
because that's the single git repo wrapping them. Every sub-project's
session would share one daily log. That is exactly the failure mode
this design avoids.

---

## 7. First-time registration flow

1. You launch Claude Code in a directory whose cwd has no registered
   ancestor.
2. `SessionStart` hook fires, calls `resolve_project_key(cwd)`, gets
   `None`, and injects the bootstrap message into the conversation as
   `additionalContext`.
3. Claude sees the bootstrap message. On your first turn, Claude asks
   two questions:
   - **"What should be the project root for daily logging?"**
     Default: `cwd`. You can accept the default (most common case) or
     override with any parent path — for example, the git top-level if
     you want a monorepo-wide log instead of per-subfolder logs.
   - **"Where should the daily logs be stored?"**
     You must type an absolute path. No default is suggested.
4. You answer. Claude runs:
   ```
   uv run --directory /home/bgunyel/source/ai/claude-daily-logger \
     python scripts/registry.py register '<PROJECT_ROOT>' '<DAILY_LOG_DIR>'
   ```
5. `projects.json` is updated. You continue your session normally.
6. When the session ends (or auto-compacts), `SessionEnd` / `PreCompact`
   resolves the now-registered project and flushes today's entry to the
   daily log dir.
7. On the next Claude session in the same project (or any subfolder),
   `SessionStart` exits silently — no bootstrap, no context pollution.

### If you close Claude right after registering

No daily log file is created. `flush.py` sends the conversation to the
Agent SDK, which (because the conversation is essentially just "here's
a path, please register it") returns `FLUSH_OK`, and the daily log
path is left untouched. Decision #11 above.

---

## 8. Installation & configuration

### Dependencies

```bash
cd /home/bgunyel/source/ai/claude-daily-logger
uv sync
```

This creates `.venv` and installs `claude-agent-sdk` + `tzdata`.

### Hooks registration

The hooks must be registered in `~/.claude/settings.json`. The merge
has already been done, but for reference, the required entries are:

```json
{
  "hooks": {
    "SessionStart": [
      {"matcher": "", "hooks": [{"type": "command",
       "command": "uv run --directory /home/bgunyel/source/ai/claude-daily-logger python hooks/session-start.py",
       "timeout": 5}]}
    ],
    "SessionEnd": [
      {"matcher": "", "hooks": [{"type": "command",
       "command": "uv run --directory /home/bgunyel/source/ai/claude-daily-logger python hooks/session-end.py",
       "timeout": 10}]}
    ],
    "PreCompact": [
      {"matcher": "", "hooks": [{"type": "command",
       "command": "uv run --directory /home/bgunyel/source/ai/claude-daily-logger python hooks/pre-compact.py",
       "timeout": 10}]}
    ]
  }
}
```

The `uv run --directory <absolute-path>` form is critical — it lets
`uv` find the correct venv regardless of where Claude Code is launched.
The hook Python scripts themselves resolve their own paths via
`Path(__file__)`, so they are cwd-independent.

A timestamped backup of the previous `settings.json` is preserved at
`~/.claude/settings.json.bak-<timestamp>` in case you need to revert.

---

## 9. Operational commands

```bash
cd /home/bgunyel/source/ai/claude-daily-logger

# Show all registered projects
uv run python scripts/registry.py list

# Check what key a given cwd resolves to
uv run python scripts/registry.py resolve /path/to/dir

# Look up a specific project's log dir
uv run python scripts/registry.py get /home/bgunyel/source/ai/claude-daily-logger

# Manually register a new project (equivalent to what the bootstrap does)
uv run python scripts/registry.py register /path/to/project /path/to/daily/logs

# Re-register to overwrite an existing entry (same key, new log dir)
uv run python scripts/registry.py register /path/to/project /path/to/new/logs
```

### Inspecting runtime state

```bash
# Watch the flush log live while working
tail -f ~/.claude/memory-compiler/flush.log

# Inspect the registry as raw JSON
cat ~/.claude/memory-compiler/projects.json

# See recent flush dedup state
cat ~/.claude/memory-compiler/last-flush.json
```

---

## 10. File and directory map

```
/home/bgunyel/source/ai/claude-daily-logger/     (repo — all code)
├── .gitignore
├── pyproject.toml
├── DESIGN.md                                    (this file)
├── uv.lock                                      (gitignored)
├── .venv/                                       (gitignored)
├── hooks/
│   ├── session-start.py                         (bootstrap)
│   ├── session-end.py                           (capture on session end)
│   └── pre-compact.py                           (capture before compaction)
└── scripts/
    ├── config.py                                (path constants)
    ├── registry.py                              (resolver + CLI)
    └── flush.py                                 (background Agent SDK worker)

~/.claude/memory-compiler/                       (global state)
├── projects.json                                (the registry)
├── last-flush.json                              (60s dedup state)
├── flush.log                                    (hook + flush observability)
└── session-flush-<id>-<timestamp>.md            (temp context files, auto-deleted)

<user-chosen-daily-log-dir-per-project>/
└── YYYY-MM-DD.md                                (append-only daily entries)
```

### Daily log file format

```markdown
# Daily Log: 2026-04-13

## Sessions

### Session (15:37)

**Context:** Brief one-liner about the session.

**Key Exchanges:**
- ...

**Decisions Made:**
- ...

**Lessons Learned:**
- ...

**Action Items:**
- ...

### Session (18:22)

... next flush ...
```

---

## 11. Edge cases and known behaviors

### The `## Sessions` heading is the only section heading

Unlike upstream, this repo's daily log template does not include a
`## Memory Maintenance` heading. Appended entries sit cleanly under
`## Sessions`. This is a deliberate cosmetic fix, not a bug.

### Concurrent first-of-day writes

If two Claude sessions on the same project flush at the exact same
moment on a fresh day, both see `log_path.exists() == False`. The
header is written in `"x"` mode (exclusive create) with
`FileExistsError` caught silently, so the header is written at most
once. Append-mode writes are then atomic for small payloads on POSIX.

### Recursion prevention

`flush.py` calls the Claude Agent SDK, which internally spawns a
Claude Code process. That subprocess would normally trigger
`SessionEnd` again — infinite recursion. Prevented by:

1. `flush.py` sets `os.environ["CLAUDE_INVOKED_BY"] = "memory_flush"`
   **before any imports that could indirectly trigger the SDK.**
2. Both hooks check this env var at module top and `sys.exit(0)`
   immediately if present.

### Bootstrap-only sessions

If you register a project and then close Claude without any real work,
the Agent SDK flush will return `FLUSH_OK` because the conversation is
trivial. In that case, no daily log file is created, and nothing is
appended to any existing file. The flush is fully skipped.

This is enforced by an explicit hint in the `flush.py` prompt:
*"Skip setup/registration flows for claude-daily-logger itself — that
is not worth saving on its own."*

### Recently-touched projects

If a project has already been registered, but you want to reuse the
same Claude session to re-register it (e.g., change the log dir),
there is no interactive re-prompt. You must run
`registry.py register <same-key> <new-dir>` manually. The bootstrap
hook only fires when resolution returns `None`.

### Non-git directories

Completely supported. `/tmp/scratch`, `~/notes`, any random path — if
you register it, it gets logged. The resolver only looks at the
registry, not at git.

### The compiler repo itself

No special handling. If you launch Claude inside
`/home/bgunyel/source/ai/claude-daily-logger`, `SessionStart` fires the
bootstrap like for any other project. This is intentional (decision
#8).

---

## 12. Troubleshooting

### "I registered a project but no daily log is being written"

1. Check `~/.claude/memory-compiler/flush.log` — every hook invocation
   and every flush logs a line there.
2. Look for `SKIP:` lines. Common causes:
   - `no registered ancestor for cwd X` → the registry key you
     registered is not actually an ancestor of your cwd. Re-run
     `registry.py resolve <cwd>` to see what it resolves to.
   - `empty context` → the conversation had no extractable text
     content (pure tool use). Normal for very short sessions.
3. If the hook ran but flush.py did not, look for "Spawned flush.py"
   lines. If absent, the subprocess launch failed — check the error
   immediately above.

### "The bootstrap keeps asking even after I registered"

Cause: you registered under a different path (e.g., relative vs.
absolute, symlinked vs. real path). The resolver calls `.resolve()` on
all paths, so symlinks and relative references are normalized.

Check with:

```bash
uv run python scripts/registry.py resolve <your-cwd>
uv run python scripts/registry.py list
```

If the resolve output is `(none)` but the list shows the project, the
path you registered does not actually contain your cwd. Re-register
with the correct prefix.

### "The hook is timing out"

The hooks should run in well under a second — they do no API calls,
only local file I/O. If a hook is timing out (5s for session-start,
10s for session-end/pre-compact), check:

- Is `uv sync` complete? First-time `uv run` can take 10s+ while
  downloading packages.
- Is `~/.claude/memory-compiler/` writable?
- Is the flush subprocess stuck? `ps aux | grep flush.py`.

### "I want to disable logging temporarily"

Two options:

1. Comment out or remove the `hooks` section of
   `~/.claude/settings.json`. Re-enable later.
2. Simpler: rename the global state dir —
   `mv ~/.claude/memory-compiler ~/.claude/memory-compiler.disabled`.
   The hooks will recreate an empty dir on next run, and with no
   registry entries, every session will either bootstrap (if you
   engage with the prompt) or get skipped silently (if you ignore it).

---

## 13. What was deliberately NOT included

These are the features from upstream `claude-memory-compiler` that
were left out. They are documented here so future work does not
rediscover them accidentally.

- **Knowledge base layer** — `knowledge/`, `concepts/`, `connections/`,
  `qa/`, `index.md`, `log.md`. Entire article compilation pipeline.
- **`compile.py`** — daily-log → knowledge-article compiler.
- **`query.py`** — index-guided retrieval over the knowledge base.
- **`lint.py`** — seven health checks on the KB.
- **Knowledge-injection SessionStart hook** — the upstream one reads
  `index.md` and injects the entire knowledge base into every session.
- **End-of-day auto-compilation trigger** — `maybe_trigger_compilation()`
  removed from `flush.py` along with `COMPILE_AFTER_HOUR`.
- **`AGENTS.md` compiler schema** — the upstream's "compiler
  specification" that tells the LLM how to produce articles. Not
  relevant without a compiler.
- **`reports/` directory** — for lint reports.
- **`state.json`** — upstream tracks SHA-256 hashes of daily logs and
  cumulative API cost. Not used here.

If any of these are wanted later, the original repo at
`/home/bgunyel/source/ai/3rd-party/claude-memory-compiler` is the
reference. Re-copying those pieces would be straightforward.

---

## 14. Provenance

- **Scaffolded**: 2026-04-13
- **Based on**: claude-memory-compiler (github.com/coleam00), which
  adapts Karpathy's LLM Knowledge Base architecture.
- **Stripped to**: daily-log-only flow with per-project registry and
  hierarchy-aware resolution.
- **Runtime**: Claude Code hooks + Claude Agent SDK (uses user's
  Claude subscription, no separate API credits).
