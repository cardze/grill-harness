# Platforms: Python command, Windows, skill folder

## Which Python command

Try these in order and use the first one that prints a version:

1. `python3 --version`
2. `py -3 --version`
3. `uv run python --version`

Use that command everywhere SKILL.md says `python3`.
On Windows, `python3.exe` in `WindowsApps` is a Store stub that prints nothing: treat it as missing.

## The skill folder

`${CLAUDE_SKILL_DIR}` is the folder that holds SKILL.md. Claude Code fills it in; other agents
(VS Code Copilot) may not. If it is not expanded, use the full path of that folder instead.

## Windows / PowerShell

PowerShell 5.1 has no heredoc (`<<'EOF'`), and its pipes and `Set-Content` can break non-ASCII text.
So do not pipe JSON. Instead:

1. Write the JSON to `.grill/input.json` with your file-writing tool (it writes UTF-8).
2. Run the command with `--file`:

```powershell
py -3 "C:\path\to\grill-harness\scripts\grill.py" answer --file .grill/input.json
```

`--file` works for `init`, `answer` and `confirm no`. The file may have a UTF-8 BOM.
