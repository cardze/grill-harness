# JSON format and commands

`GRILL` = the script command from SKILL.md. Every JSON below goes on stdin with a heredoc,
or into a UTF-8 file passed with `--file PATH` (see [platforms.md](platforms.md)).

## The first tree

Write 3 to 8 nodes about the user's topic. Each node is
`{"id": "short-id", "question": "...", "kind": "decision" or "fact", "deps": ["ids it needs first"]}`.

- `decision` = only the user can choose (goals, trade-offs, preferences).
- `fact` = can be found in the files, the code, a command or the web. You look it up; never ask the user.
- `deps` = the ids whose answers this question needs. The root questions have `[]`.
- ids: lowercase letters, digits, `-`, `_`.

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/grill.py" init <<'EOF'
{"topic": "Add login to the admin tool",
 "nodes": [
  {"id": "goal", "question": "Who will log in, and why?", "kind": "decision", "deps": []},
  {"id": "stack", "question": "What web framework does the repo use?", "kind": "fact", "deps": []},
  {"id": "method", "question": "Password, SSO or magic link?", "kind": "decision", "deps": ["goal", "stack"]}
 ]}
EOF
```

## Answers

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/grill.py" answer <<'EOF'
{"answers": [
   {"id": "goal", "answer": "Only internal staff, to protect the billing page",
    "new_nodes": [{"id": "roles", "question": "Do staff need different permission levels?", "kind": "decision", "deps": ["goal"]}]},
   {"id": "stack", "answer": "Flask", "source": "requirements.txt"}
 ],
 "drop": []}
EOF
```

- A `fact` answer needs `"source"` (file path, command or URL).
- `new_nodes` deps must be existing ids or other new ids.
- `drop` only takes ids in the current round.

## Other commands

- `GRILL status` prints the whole tree (useful if you lose track).
- `GRILL reset` deletes the saved interview. Only when the user asks to start over.

The interview is saved in `.grill/state.json` in the current folder, so it can be stopped and resumed later.
