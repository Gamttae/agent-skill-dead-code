---
name: dead-code
description: Find Python functions, classes, variables and imports that are never referenced, using only the standard library. Works in Claude Code, Codex, and Gemini CLI as a skill, and in ChatGPT or Gemini chat as a pasted playbook. Use when a codebase has grown cruft, before a refactor, after deleting a feature, or when a linter flags an unused import and you want the whole picture.
---

# Dead code

Dead code is code nobody calls. It misleads the next reader, it
gets "fixed" in refactors that do not need it, and it hides the
real shape of the module. This skill finds it: functions, classes,
module-level variables and imports that no scanned file ever
references by name. It never deletes anything itself. You confirm
each finding, then delete it and run the tests.

## When to use it

- A codebase that has grown cruft over months of edits.
- Before a refactor, so you do not carry dead code into the new shape.
- After deleting a feature, to catch what it left behind.
- When a linter flags one unused import and you want the whole picture.

## How it works

The scanner parses each file with `ast` and collects every
definition: top-level and nested functions, classes, module-level
assignments, and imports. A definition counts as used when its
bare name appears as a variable name or an attribute name
(`obj.name`) in any scanned file. A name used in one file keeps
the definition alive in every other file.

### 1. Scan

```bash
python scripts/dead_code.py src/
python scripts/dead_code.py src/ --format json
python scripts/dead_code.py src/ --exclude vendor --exclude generated
```

Output is one line per finding, ranked public functions first,
then classes, then variables, then imports:

```text
utils.py:12: legacy_slug (function)
utils.py:4: DEFAULT_TIMEOUT (variable)
utils.py:1: json (import)
```

Exit codes: `0` no dead code, `2` findings, `1` usage error
(missing path, no arguments). `--format json` prints
`{"dead": [{"path": ..., "line": ..., "name": ..., "kind": ...}]}`.
Directories named `.git`, `__pycache__`, `.venv`, `venv` and
`node_modules` are skipped by default; `--exclude` adds more.

### 2. Confirm each finding is really dead

A finding is a suspicion, not a verdict. Before deleting, check:

1. Is it called from code outside the scanned paths -- another
   package, a script, a test run with different files?
2. Is it a public API -- imported by downstream users, or
   documented as one?
3. Is it reached by name only through a string, `getattr`, a
   template, or a plugin registry? The scanner cannot see those.
4. Is it a same-named attribute on an unrelated object? The
   scanner matches bare names, so `widget.render` keeps any
   `render` alive, even on a different class.
5. Is it configuration, not code -- a constant read by a
   deployment, a feature flag, a value a human edits?

If any answer is yes, keep it. If all five are no, it is dead.

### 3. Delete and run the tests

Delete one finding at a time, or a small group that belongs
together. Then run the project's test suite. If the tests pass
and the scan is clean, the deletion is done. If a test fails,
the name was alive after all -- restore it and note why, so
the next scan does not re-flag it (rename it, or add it to
`__all__` if it is public surface).

```bash
python scripts/dead_code.py src/   # expect exit 0, no output
python -m pytest -q                # the project's own tests
```

## What is never flagged

- Names starting with an underscore, including dunder methods.
- Any decorated function or class: `@app.route`, `@pytest.fixture`,
  `@property`, `@dataclass` and the rest are entry points the
  scanner cannot see being called.
- Names listed in `__all__`.
- `main()` when it is called under `if __name__ == "__main__":`,
  and anything defined inside that guard.
- Everything in a test file (`test_*.py`, `*_test.py`). Test files
  still count as references, so a helper used only by a test is
  alive.
- Imports inside a `TYPE_CHECKING` block or a `try` / `except
  ImportError` block.
- `__init__.py` files, which are re-export surface.

## Limitation: bare-name matching

The scanner matches names, not bindings. `from a import helper`
in one file keeps `helper` alive in another, even when the two
are unrelated. A name reached only through `getattr`, a string,
or `eval` looks dead when it is not. A method name shared by
two classes keeps both alive when only one is called. Treat
every finding as a lead and confirm it with the five checks
above. The scanner is deliberately simple: it finds candidates
fast, and you make the judgement calls.

## Rules

- Never delete on the scanner's word alone. Confirm, then delete.
- Delete in small groups and run the tests after each group.
- Do not "fix" a finding by adding a fake reference to the name.
  That hides the dead code instead of removing it.
- Scan the same paths every time, so results are comparable.
  A name that appears and disappears between runs is a sign the
  scan paths changed, not that the code did.

## Scripts

- `scripts/dead_code.py` -- stdlib-only scanner, `--format json`,
  `--exclude DIR`, exit `0`/`2`/`1`.

Runs on Python 3.9+ with no dependencies. Tests live in `tests/`
and use pytest.

## Using this skill outside Claude Code

The skill is plain Markdown plus one standalone script, so it works
anywhere:

- **Claude Code:** copy this directory to `~/.claude/skills/dead-code/`
- **Codex:** copy it to `~/.codex/skills/dead-code/`
- **Gemini CLI:** copy it to `~/.gemini/skills/dead-code/`
- **ChatGPT / Gemini chat:** paste this file into a Custom GPT's or a
  Gem's instructions (or attach it and say "follow this skill"), then
  run the script in a terminal.
