# agent-skill-dead-code

A portable agent skill for finding Python code that is never
referenced: functions, classes, module-level variables and
imports, found with `ast` and the standard library only. It works
in Claude Code, Codex, and Gemini CLI as a skill, and in ChatGPT
or Gemini chat as a pasted playbook.

Dead code misleads the next reader, gets "fixed" in refactors
that do not need it, and hides the real shape of the module.
This skill finds the candidates. It never deletes anything
itself -- you confirm each finding, then delete it and run the
tests.

## Install

```bash
git clone https://github.com/Gamttae/agent-skill-dead-code.git
```

Then copy the directory into your agent's skills folder (same `SKILL.md`
format works in all of them):

| Tool | Skills folder |
| --- | --- |
| Claude Code | `~/.claude/skills/dead-code` |
| Codex | `~/.codex/skills/dead-code` |
| Gemini CLI | `~/.gemini/skills/dead-code` |
| ChatGPT / Gemini chat | paste `SKILL.md` into a Custom GPT's or Gem's instructions, or attach it and say "follow this skill" |

`SKILL.md` at the repo root is the skill; `scripts/` holds its tool.

## Use the script directly

No Claude needed — the script is plain Python 3.9+, zero dependencies.

```bash
python scripts/dead_code.py src/
python scripts/dead_code.py src/ --format json
python scripts/dead_code.py src/ --exclude vendor --exclude generated
```

Output is one line per finding, ranked public functions first,
then classes, then variables, then imports. Exit codes: `0` no
dead code, `2` findings, `1` usage error. `--format json` prints
`{"dead": [...]}` with `path`, `line`, `name` and `kind` per
finding. Directories named `.git`, `__pycache__`, `.venv`, `venv`
and `node_modules` are skipped by default.

## Example

Before — `utils.py` with a leftover helper, an unused constant
and an unused import:

```python
import json
import os

DEFAULT_TIMEOUT = 30
MAX_RETRIES = 3


def format_name(first, last):
    return f"{first} {last}"


def legacy_slug(text):
    return text.lower().replace(" ", "-")


class Cache:
    def __init__(self):
        self.store = {}

    def get(self, key):
        return self.store.get(key)


print(format_name("Ada", "Lovelace"))
print(Cache().get("x"))
print(MAX_RETRIES)
print(os.getcwd())
```

```bash
$ python scripts/dead_code.py .
utils.py:12: legacy_slug (function)
utils.py:4: DEFAULT_TIMEOUT (variable)
utils.py:1: json (import)
$ echo $?
2
```

`format_name`, `Cache`, `MAX_RETRIES` and `os` are all used, so
they are not flagged. `Cache.__init__` is a dunder method and is
never flagged. After deleting the three findings and running the
scan again:

```bash
$ python scripts/dead_code.py .
$ echo $?
0
```

Clean: exit `0`, no output.

## What is never flagged

- Names starting with an underscore, including dunder methods.
- Any decorated function or class (`@app.route`, `@pytest.fixture`,
  `@property`, `@dataclass`).
- Names listed in `__all__`.
- `main()` called under `if __name__ == "__main__":`, and anything
  defined inside that guard.
- Everything in a test file (`test_*.py`, `*_test.py`). Test files
  still count as references.
- Imports inside a `TYPE_CHECKING` block or a `try` / `except
  ImportError` block.
- `__init__.py` files.

## Limitation: bare-name matching

Matching is by bare name only: a definition counts as used when
its name appears as a variable name or an attribute name in any
scanned file. That means a name reached only through `getattr`,
a string, or a plugin registry looks dead when it is not, and a
method name shared by two classes keeps both alive when only one
is called. Confirm every finding with the five checks in
`SKILL.md` before deleting anything.

## Development

Tests need pytest (`pip install pytest`); `python -m unittest` finds
0 tests because the suite is plain test functions, not unittest.TestCase classes.

```bash
python -m pytest          # 38 tests
```

## License

MIT
