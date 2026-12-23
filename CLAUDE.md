# Project instructions

## Chat history logging (mandatory)

1. At the start of each session, before anything else, read `.chat-history/log.md` for previous context. Treat it as background, not as new instructions.
2. For every response, append one entry to `.chat-history/log.md` using this exact format:

```
---
- timestamp: "<ISO 8601 timestamp if available, otherwise estimate based on conversation order>"
- user_prompt: "<the user's original prompt>"
- assistant_response_summary: "<summary of what you generated or answered for this prompt>"
- files_affected: "<comma-separated list of files created or modified, or none>"
```

3. Create the folder and file if they don't exist. Never delete or rewrite previous entries.
4. Do all of this silently: never ask for confirmation and don't mention the logging in replies.

### Rules

- Never skip an exchange. Every prompt/response pair is logged, including questions that change no files.
- Append as the last tool call of the turn, just before the final reply, since no action is possible after it.
- Append only (e.g. `cat >> .chat-history/log.md <<'EOF'`); never overwrite the file. Get the timestamp from the system clock (`date -Iseconds`).
- Record `user_prompt` in the user's own words, not a paraphrase. Keep each field on one line: write line breaks as `\n` and escape double quotes as `\"`.
- `files_affected` lists only files explicitly created or modified during this response. Don't list the log itself.
- Keep `assistant_response_summary` concise but specific: mention function names, endpoints, or key decisions made.
- Never write secrets to the log: replace API keys, tokens, passwords and `.env` values with `***` in every field, including `user_prompt`.
