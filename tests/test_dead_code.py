"""Tests for dead-code: flags, exemptions, cross-file use, output."""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from dead_code import find_dead, format_dead, main  # noqa: E402

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def run_cli(*args: str, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPTS / "dead_code.py"), *args],
        capture_output=True,
        text=True,
        cwd=cwd,
    )


def write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def dead_names(tmp_path: Path, *names: str) -> list[dict]:
    return find_dead([tmp_path], set())


def test_unused_function_flagged(tmp_path):
    write(tmp_path, "a.py", "def helper():\n    return 1\n")
    dead = dead_names(tmp_path)
    assert [(d["name"], d["kind"]) for d in dead] == [("helper", "function")]


def test_used_function_not_flagged(tmp_path):
    write(tmp_path, "a.py", "def helper():\n    return 1\n\nprint(helper())\n")
    assert dead_names(tmp_path) == []


def test_unused_class_flagged(tmp_path):
    write(tmp_path, "a.py", "class Widget:\n    pass\n")
    assert [(d["name"], d["kind"]) for d in dead_names(tmp_path)] == [
        ("Widget", "class")
    ]


def test_used_class_not_flagged(tmp_path):
    write(tmp_path, "a.py", "class Widget:\n    pass\n\nprint(Widget())\n")
    assert dead_names(tmp_path) == []


def test_unused_variable_flagged(tmp_path):
    write(tmp_path, "a.py", "TIMEOUT = 30\n")
    assert [(d["name"], d["kind"]) for d in dead_names(tmp_path)] == [
        ("TIMEOUT", "variable")
    ]


def test_used_variable_not_flagged(tmp_path):
    write(tmp_path, "a.py", "TIMEOUT = 30\nprint(TIMEOUT)\n")
    assert dead_names(tmp_path) == []


def test_unused_import_flagged(tmp_path):
    write(tmp_path, "a.py", "import os\n")
    assert [(d["name"], d["kind"]) for d in dead_names(tmp_path)] == [
        ("os", "import")
    ]


def test_used_import_not_flagged(tmp_path):
    write(tmp_path, "a.py", "import os\n\nprint(os.getcwd())\n")
    assert dead_names(tmp_path) == []


def test_from_import_flagged_and_alias_aware(tmp_path):
    write(tmp_path, "a.py", "from pathlib import Path\nfrom os import getcwd as cwd\n")
    dead = dead_names(tmp_path)
    assert [(d["name"], d["kind"]) for d in dead] == [
        ("Path", "import"),
        ("cwd", "import"),
    ]


def test_alias_import_used_via_alias(tmp_path):
    write(tmp_path, "a.py", "from os import getcwd as cwd\n\nprint(cwd())\n")
    assert dead_names(tmp_path) == []


def test_import_submodule_binds_top_name(tmp_path):
    write(tmp_path, "a.py", "import os.path\n\nprint(os.path.join('a', 'b'))\n")
    assert dead_names(tmp_path) == []


def test_underscore_names_never_flagged(tmp_path):
    write(tmp_path, "a.py", "def _helper():\n    pass\n\n_secret = 1\n\nimport _private\n")
    assert dead_names(tmp_path) == []


def test_dunder_methods_never_flagged(tmp_path):
    write(
        tmp_path,
        "a.py",
        "class Widget:\n    def __str__(self):\n        return 'w'\n\nprint(Widget())\n",
    )
    assert dead_names(tmp_path) == []


def test_decorated_function_never_flagged(tmp_path):
    write(
        tmp_path,
        "a.py",
        "import pytest\n\n@pytest.fixture\ndef client():\n    return None\n",
    )
    assert dead_names(tmp_path) == []


def test_decorated_class_never_flagged(tmp_path):
    write(
        tmp_path,
        "a.py",
        "from dataclasses import dataclass\n\n@dataclass\nclass Point:\n    x: int\n",
    )
    # dataclass is used (as a decorator); Point is exempt as decorated.
    assert dead_names(tmp_path) == []


def test_all_names_never_flagged(tmp_path):
    write(
        tmp_path,
        "a.py",
        "__all__ = ['helper']\n\ndef helper():\n    return 1\n",
    )
    assert dead_names(tmp_path) == []


def test_test_files_exempt(tmp_path):
    write(tmp_path, "test_a.py", "def unused_helper():\n    pass\n\nUNUSED = 1\n")
    write(tmp_path, "b_test.py", "def other_helper():\n    pass\n")
    assert dead_names(tmp_path) == []


def test_test_file_still_counts_as_reference(tmp_path):
    write(tmp_path, "a.py", "def helper():\n    return 1\n")
    write(tmp_path, "test_a.py", "from a import helper\n\ndef test_x():\n    assert helper() == 1\n")
    assert dead_names(tmp_path) == []


def test_main_under_guard_not_flagged(tmp_path):
    write(
        tmp_path,
        "a.py",
        "def main():\n    print('hi')\n\nif __name__ == '__main__':\n    main()\n",
    )
    assert dead_names(tmp_path) == []


def test_main_without_guard_flagged(tmp_path):
    write(tmp_path, "a.py", "def main():\n    print('hi')\n")
    assert [(d["name"], d["kind"]) for d in dead_names(tmp_path)] == [
        ("main", "function")
    ]


def test_type_checking_import_not_flagged(tmp_path):
    write(
        tmp_path,
        "a.py",
        "from typing import TYPE_CHECKING\n\nif TYPE_CHECKING:\n    from mypy import Checker\n",
    )
    assert dead_names(tmp_path) == []


def test_importerror_try_import_not_flagged(tmp_path):
    write(
        tmp_path,
        "a.py",
        "try:\n    import ujson as json\nexcept ImportError:\n    import json\n",
    )
    assert dead_names(tmp_path) == []


def test_nested_function_flagged_when_unused(tmp_path):
    write(
        tmp_path,
        "a.py",
        "def outer():\n    def inner():\n        return 1\n    return 2\n\nprint(outer())\n",
    )
    assert [(d["name"], d["kind"]) for d in dead_names(tmp_path)] == [
        ("inner", "function")
    ]


def test_nested_function_used_inside_outer(tmp_path):
    write(
        tmp_path,
        "a.py",
        "def outer():\n    def inner():\n        return 1\n    return inner()\n\nprint(outer())\n",
    )
    assert dead_names(tmp_path) == []


def test_method_called_via_attribute_not_flagged(tmp_path):
    write(
        tmp_path,
        "a.py",
        "class Widget:\n    def render(self):\n        return 'x'\n\nw = Widget()\nprint(w.render())\n",
    )
    assert dead_names(tmp_path) == []


def test_method_never_called_flagged(tmp_path):
    write(
        tmp_path,
        "a.py",
        "class Widget:\n    def render(self):\n        return 'x'\n\nprint(Widget())\n",
    )
    assert [(d["name"], d["kind"]) for d in dead_names(tmp_path)] == [
        ("render", "function")
    ]


def test_cross_file_reference_counts(tmp_path):
    write(tmp_path, "a.py", "def helper():\n    return 1\n")
    write(tmp_path, "b.py", "from a import helper\n\nprint(helper())\n")
    assert dead_names(tmp_path) == []


def test_cross_file_unreferenced_still_flagged(tmp_path):
    write(tmp_path, "a.py", "def helper():\n    return 1\n")
    write(tmp_path, "b.py", "def other():\n    return 2\n")
    assert [d["name"] for d in dead_names(tmp_path)] == ["helper", "other"]


def test_ranking_functions_then_classes_then_variables_then_imports(tmp_path):
    write(
        tmp_path,
        "a.py",
        "import os\n\nUNUSED = 1\n\nclass Widget:\n    pass\n\ndef helper():\n    pass\n",
    )
    assert [(d["name"], d["kind"]) for d in dead_names(tmp_path)] == [
        ("helper", "function"),
        ("Widget", "class"),
        ("UNUSED", "variable"),
        ("os", "import"),
    ]


def test_output_line_format(tmp_path):
    write(tmp_path, "a.py", "def helper():\n    return 1\n")
    dead = find_dead([tmp_path], set())
    assert format_dead(dead) == [f"{tmp_path}/a.py:1: helper (function)"]


def test_cli_text_exit_two_with_findings(tmp_path):
    write(tmp_path, "a.py", "def helper():\n    return 1\n")
    result = run_cli(str(tmp_path), cwd=tmp_path)
    assert result.returncode == 2
    assert f"{tmp_path}/a.py:1: helper (function)" in result.stdout


def test_cli_exit_zero_when_clean(tmp_path):
    write(tmp_path, "a.py", "def helper():\n    return 1\n\nprint(helper())\n")
    result = run_cli(str(tmp_path), cwd=tmp_path)
    assert result.returncode == 0
    assert result.stdout == ""


def test_cli_json_output(tmp_path):
    write(tmp_path, "a.py", "def helper():\n    return 1\n")
    result = run_cli(str(tmp_path), "--format", "json", cwd=tmp_path)
    assert result.returncode == 2
    data = json.loads(result.stdout)
    assert data == {
        "dead": [
            {
                "path": str(tmp_path / "a.py"),
                "line": 1,
                "name": "helper",
                "kind": "function",
            }
        ]
    }


def test_cli_missing_path_exits_one(tmp_path):
    result = run_cli(str(tmp_path / "nope.py"), cwd=tmp_path)
    assert result.returncode == 1


def test_cli_no_args_exits_one(tmp_path):
    result = run_cli(cwd=tmp_path)
    assert result.returncode == 1


def test_cli_exclude_skips_dir(tmp_path):
    write(tmp_path, "vendor/old.py", "def helper():\n    return 1\n")
    result = run_cli(str(tmp_path), "--exclude", "vendor", cwd=tmp_path)
    assert result.returncode == 0
    assert result.stdout == ""


def test_cli_default_excludes_venv(tmp_path):
    write(tmp_path, ".venv/lib.py", "def helper():\n    return 1\n")
    result = run_cli(str(tmp_path), cwd=tmp_path)
    assert result.returncode == 0


def test_syntax_error_file_skipped_not_crash(tmp_path):
    write(tmp_path, "a.py", "def broken(:\n")
    write(tmp_path, "b.py", "def helper():\n    return 1\n")
    assert main([str(tmp_path)]) == 2
