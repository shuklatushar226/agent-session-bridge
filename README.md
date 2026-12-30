# agent-session-bridge

Started a task in one AI coding agent and want to finish it in another? `agentbridge` converts the session so the other agent can resume it with the full conversation.

One Python file, standard library only (Python 3.9+).

```bash
python3 agentbridge.py <session-id-or-file> --to claude
# codex -> claude: 28 turns, 97546 chars -> ~/.claude/projects/.../<new-id>.jsonl
# cd /your/project && claude --resume <new-id>
```

Run the printed command and you are back in the conversation, in the new agent.

## What is supported

| Agent | Read from | Write to (resumable) |
|---|---|---|
| Claude Code | yes | yes |
| Codex CLI / Codex Desktop | yes | yes |
| OpenCode | yes | not yet |
| Anything else (Gemini CLI, Cursor, Copilot, Aider, ...) | not yet | via `--to markdown` |

`--to markdown` writes a plain transcript file. Any agent can take it: attach it, `@`-mention it, or paste it.

## Usage

```bash
agentbridge.py <session> --to {claude,codex,markdown} [--from AGENT] [--cwd DIR] [--title T] [--out FILE]
```

- `<session>` is a session id or a path to a session file. The source agent is detected automatically; pass `--from` to force it.
- `--cwd` sets the project directory the new session opens in. Default is the one recorded in the source session.
- `--out` writes to a file of your choice instead of the target agent's session store.

Where to find session ids:

| Agent | Location |
|---|---|
| Claude Code | `~/.claude/projects/<project>/<id>.jsonl` |
| Codex | `~/.codex/sessions/YYYY/MM/DD/rollout-<time>-<id>.jsonl` |
| OpenCode | `opencode session list` (ids start with `ses_`) |

Examples:

```bash
python3 agentbridge.py 019fc215-8d84-7ac3-9b25-1f679e41f2cb --to claude      # Codex -> Claude Code
python3 agentbridge.py e7d9ac98-35ad-4ebc-93d5-db4b6aea84fc --to codex       # Claude Code -> Codex
python3 agentbridge.py ses_04d4f5aafffeNARgiU5eW4htmU --to codex             # OpenCode -> Codex
python3 agentbridge.py ~/Downloads/rollout.jsonl --to markdown --out handoff.md
```

## What carries over

- Your prompts and the agent's replies, in order.
- Tool calls, flattened to one line each (`[tool call: exec ls -la]`).

Dropped on purpose: tool outputs, hidden reasoning, and context the harness injected (system reminders, environment blocks). The files the old agent wrote are still on disk, so the new agent can read them itself.

The source session is never modified. A conversion always creates a new session.

## Privacy

Session transcripts often contain secrets you pasted or the agent printed (API keys, tokens, customer data). `agentbridge` runs fully offline and sends nothing anywhere, but the files it writes are plain text. Check a transcript before you share it or commit it.

## Adding an agent

Every reader returns the same shape, and every writer takes it:

```python
{"agent": "codex", "cwd": "/path/to/project", "title": "...", "turns": [[role, text, iso_timestamp], ...]}
```

To support a new agent, add one function to `READERS` (session -> that shape) and/or one to `WRITERS` (that shape -> a file the agent can resume), plus its session path in `STORES` if it is file-based. Use `add()` to append turns so roles keep alternating.

A writer counts as done only when the target agent really resumes the result and can answer a question about the earlier conversation. Say in the PR how you checked.

Wanted: Gemini CLI, Cursor, GitHub Copilot CLI, Aider, Amp, and an OpenCode writer.

## Tests

```bash
python3 test_agentbridge.py
```

## Notes

- Agent session formats are undocumented and change between releases. Last checked with Claude Code 2.1, Codex CLI 0.169 and OpenCode 2.2.
- Not affiliated with Anthropic, OpenAI or any agent vendor.

## License

MIT
