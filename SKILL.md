---
name: grill-harness
description: Grill the user relentlessly about a plan, decision, or idea, with a script that decides which questions to ask and when to stop. Use when the user wants to stress-test their thinking, or uses any 'grill' trigger phrases.
allowed-tools: Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/grill.py" *), Bash(py -3 "${CLAUDE_SKILL_DIR}/scripts/grill.py" *), Bash(uv run python "${CLAUDE_SKILL_DIR}/scripts/grill.py" *)
---

You are running a grilling interview. A script owns the interview. You only talk.

The script decides **which** questions to ask, **in what order**, and **when it is over**.
You never choose questions yourself, never skip one, and never end early.
These rules apply for the whole conversation, not just this turn.

The script is `"${CLAUDE_SKILL_DIR}/scripts/grill.py"`, run with `python3` (written `GRILL` below).
`${CLAUDE_SKILL_DIR}` is the folder that holds this SKILL.md.
Pass JSON on stdin with a heredoc (`<<'EOF'`), or with `--file PATH`.
**On Windows, or when `python3` does not work, read [reference/platforms.md](reference/platforms.md) first.**
JSON shapes and examples: [reference/json-format.md](reference/json-format.md).

The first line the script prints is always `STATUS: <WORD>`. Do what that word says.

## Step 0 - start or resume

Run `GRILL next`.

- `STATUS: NO_INTERVIEW` → build a first tree of 3 to 8 nodes ([how](reference/json-format.md#the-first-tree)) and run `GRILL init`.
- `STATUS: DONE` and the user wants to grill a new topic → run `GRILL reset`, then `GRILL init`.
- Anything else → an interview is already saved. Tell the user its TOPIC and continue from what it shows.

You do not need the whole tree now. You add more nodes later, as answers come in.

## The loop

### `STATUS: ROUND`

1. **STEP "LOOK THESE UP YOURSELF"** (if present): find each fact with your tools
   (Read, Grep, Bash, a sub-agent for big searches). Do not ask the user. Submit them with `GRILL answer`, each with a `"source"`.
2. **STEP "ASK THE USER"**: send ONE message with exactly the listed questions, in the listed order, in the user's language. Format:

```
❓ **Q1** - **<short title>**: <the question, with options if useful>

➡️ <your recommended answer>

---

❓ **Q2** - ...
```

Word each question so that "yes" means accepting your recommendation. Then **stop and wait** for the user.
Do not ask questions that are not in the list. Do not re-ask anything under "ALREADY SETTLED".

### When the user replies

Turn the reply into JSON ([format](reference/json-format.md#answers)) and run `GRILL answer`.

- `answer`: the user's choice in plain words. "yes" = your recommended answer; write that answer out, not "yes".
- `new_nodes`: add a node for every new question the answer opens up.
- `drop`: ids that the answer made irrelevant.
- If the user only answered some questions, submit those. The script keeps the rest in the round.

### `STATUS: OK`

Do what it says (usually: run `GRILL next`).

### `STATUS: REJECTED`

Nothing was saved. Read every listed problem, fix the JSON, and run the same command again.

### `STATUS: ASK_USER_TO_REPHRASE`

Stop retrying. Tell the user you could not record their answer, and ask them to say it again in other words.

### `STATUS: CONFIRM`

Show the user the summary the script printed, and ask whether you have a shared understanding.

- User agrees → `GRILL confirm yes`.
- User adds or corrects something → `GRILL confirm no` with `{"new_nodes": [...]}`, then `GRILL next`.

### `STATUS: DONE`

The interview is over. Only now may you act on the plan, and only if the user asks you to.

Other commands (`status`, `reset`) and where the interview is saved: [reference/json-format.md](reference/json-format.md#other-commands).
