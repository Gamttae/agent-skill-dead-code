"""Find Python definitions that are never referenced.

Scans one or more files or directories and reports, per file:
top-level and nested function definitions, class definitions,
module-level assignments, and imports whose name is never
referenced anywhere in the scanned files.

Matching is by bare name only: a definition counts as used if its
name appears as a variable name or an attribute name (``obj.name``)
in any scanned file. That is a deliberately simple rule, so it has
false negatives -- a name referenced only through ``getattr``,
a string, or a same-named attribute on an unrelated object still
counts as used, and a name used only by unscanned code (a library
entry point, a plugin hook, a template) looks dead. Confirm every
finding by hand before deleting anything.

Usage:
  dead-code <path> [<path> ...] [--exclude DIR ...] [--format text|json]

Exit codes: 0 no dead code, 2 findings, 1 usage error.
"""

from __future__ import annotations

import argparse
import ast
import json
import pathlib
import sys

DEFAULT_EXCLUDE = {".git", "__pycache__", ".venv", "venv", "node_modules"}

# Definitions are reported in this order.
KIND_ORDER = {"function": 0, "class": 1, "variable": 2, "import": 3}


def is_test_file(path: pathlib.Path) -> bool:
    """test_*.py and *_test.py are exempt: their contents are tests."""
    name = path.name
    return name.startswith("test_") or name.endswith("_test.py")


def _is_main_guard(node: ast.If) -> bool:
    """True for ``if __name__ == "__main__":``."""
    test = node.test
    return (
        isinstance(test, ast.Compare)
        and len(test.ops) == 1
        and isinstance(test.ops[0], ast.Eq)
        and len(test.comparators) == 1
        and isinstance(test.left, ast.Name)
        and test.left.id == "__name__"
        and isinstance(test.comparators[0], ast.Constant)
        and test.comparators[0].value == "__main__"
    )


def _is_type_checking(test: ast.expr) -> bool:
    """True for ``if TYPE_CHECKING:`` and ``if typing.TYPE_CHECKING:``."""
    if isinstance(test, ast.Name):
        return test.id == "TYPE_CHECKING"
    return (
        isinstance(test, ast.Attribute)
        and test.attr == "TYPE_CHECKING"
    )


def _handler_catches_import_error(handler: ast.ExceptHandler) -> bool:
    """True when an except handler catches ImportError."""
    exc = handler.type
    if exc is None:
        return False
    if isinstance(exc, ast.Name):
        return exc.id == "ImportError"
    if isinstance(exc, ast.Tuple):
        return any(
            isinstance(item, ast.Name) and item.id == "ImportError"
            for item in exc.elts
        )
    return False


class _FileScan:
    """Definitions and references found in one file."""

    def __init__(self, path: pathlib.Path) -> None:
        self.path = path
        # {"name": str, "line": int, "kind": str}
        self.definitions: list[dict] = []
        self.used_names: set[str] = set()
        self.all_names: set[str] = set()

    def add_definition(self, name: str, line: int, kind: str) -> None:
        if name.startswith("_"):
            return
        self.definitions.append({"name": name, "line": line, "kind": kind})


class _Visitor(ast.NodeVisitor):
    """Walk one module, collecting definitions and references.

    Tracks whether the current position is inside a TYPE_CHECKING
    block, an ImportError try/except, a __main__ guard, or a
    class body, because each changes what counts as a finding.
    """

    def __init__(self, scan: _FileScan) -> None:
        self.scan = scan
        self.in_type_checking = False
        self.in_importerror_try = False
        self.in_main_guard = False
        self.class_depth = 0
        self.function_depth = 0

    # -- context helpers -------------------------------------------------

    def _in_exempt_block(self) -> bool:
        return (
            self.in_type_checking
            or self.in_importerror_try
            or self.in_main_guard
        )

    # -- references ------------------------------------------------------

    def visit_Name(self, node: ast.Name) -> None:
        # Only a load counts as a reference. An assignment target
        # (`x = 1`) is a Name node too, but defining a name is not
        # using it -- otherwise no variable would ever be dead.
        if isinstance(node.ctx, ast.Load):
            self.scan.used_names.add(node.id)
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        # obj.method counts as a reference to the bare name "method",
        # so methods called on an instance are not flagged as dead.
        # An attribute store (`obj.method = f`) is not a reference.
        if isinstance(node.ctx, ast.Load):
            self.scan.used_names.add(node.attr)
        self.generic_visit(node)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        # `x += 1` reads x as well as writing it.
        if isinstance(node.target, ast.Name):
            self.scan.used_names.add(node.target.id)
        self.generic_visit(node)

    # -- definitions -----------------------------------------------------

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._function(node)
        self.function_depth += 1
        self.generic_visit(node)
        self.function_depth -= 1

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._function(node)
        self.function_depth += 1
        self.generic_visit(node)
        self.function_depth -= 1

    def _function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        # Any decorator exempts the function: @app.route, @pytest.fixture,
        # @property, @dataclass and friends are entry points the scanner
        # cannot see being called.
        if node.decorator_list:
            return
        if self._in_exempt_block():
            return
        self.scan.add_definition(node.name, node.lineno, "function")

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        if not node.decorator_list and not self._in_exempt_block():
            self.scan.add_definition(node.name, node.lineno, "class")
        self.class_depth += 1
        self.generic_visit(node)
        self.class_depth -= 1

    def visit_Assign(self, node: ast.Assign) -> None:
        # Only module-level assignments count as variables. A name
        # assigned inside a function or a class body is a local.
        if (
            self.class_depth == 0
            and self.function_depth == 0
            and not self._in_exempt_block()
        ):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    self.scan.add_definition(target.id, target.lineno, "variable")
                elif isinstance(target, ast.Tuple):
                    for elt in target.elts:
                        if isinstance(elt, ast.Name):
                            self.scan.add_definition(
                                elt.id, elt.lineno, "variable"
                            )
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if (
            self.class_depth == 0
            and self.function_depth == 0
            and isinstance(node.target, ast.Name)
            and not self._in_exempt_block()
        ):
            self.scan.add_definition(node.target.id, node.target.lineno, "variable")
        self.generic_visit(node)

    # -- imports ---------------------------------------------------------

    def visit_Import(self, node: ast.Import) -> None:
        if not self._in_exempt_block():
            for alias in node.names:
                # `import a.b` binds the name `a`; `import a as b` binds `b`.
                bound = alias.asname or alias.name.split(".")[0]
                self.scan.add_definition(bound, node.lineno, "import")
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module == "__future__":
            # A future import is a compiler directive, never a name
            # the code references; flagging it would be pure noise.
            self.generic_visit(node)
            return
        if node.names and node.names[0].name == "*":
            # `from m import *` binds unknown names; nothing to flag.
            self.generic_visit(node)
            return
        if not self._in_exempt_block():
            for alias in node.names:
                bound = alias.asname or alias.name
                self.scan.add_definition(bound, node.lineno, "import")
        self.generic_visit(node)

    # -- guarded blocks --------------------------------------------------

    def visit_If(self, node: ast.If) -> None:
        if _is_main_guard(node):
            # main() called under the guard counts as used, and
            # anything else defined under it is script-only code.
            for stmt in ast.walk(node):
                if (
                    isinstance(stmt, ast.Call)
                    and isinstance(stmt.func, ast.Name)
                    and stmt.func.id == "main"
                ):
                    self.scan.used_names.add("main")
            was = self.in_main_guard
            self.in_main_guard = True
            self.generic_visit(node)
            self.in_main_guard = was
            return
        if _is_type_checking(node.test):
            was = self.in_type_checking
            self.in_type_checking = True
            self.generic_visit(node)
            self.in_type_checking = was
            return
        self.generic_visit(node)

    def visit_Try(self, node: ast.Try) -> None:
        catches = any(
            _handler_catches_import_error(h) for h in node.handlers
        )
        if catches:
            was = self.in_importerror_try
            self.in_importerror_try = True
            self.generic_visit(node)
            self.in_importerror_try = was
            return
        self.generic_visit(node)


def scan_file(path: pathlib.Path) -> _FileScan | None:
    """Parse one file; None when it cannot be parsed."""
    try:
        source = path.read_text(encoding="utf-8", errors="ignore")
    except OSError as exc:
        print(f"dead-code: cannot read {path}: {exc}", file=sys.stderr)
        return None
    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError as exc:
        print(f"dead-code: skipping {path}: {exc}", file=sys.stderr)
        return None
    scan = _FileScan(path)
    _Visitor(scan).visit(tree)
    # Names listed in __all__ are the module's public surface.
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Assign)
            and any(
                isinstance(t, ast.Name) and t.id == "__all__"
                for t in node.targets
            )
            and isinstance(node.value, (ast.List, ast.Tuple))
        ):
            for elt in node.value.elts:
                if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                    scan.used_names.add(elt.value)
    return scan


def collect_files(paths: list[pathlib.Path], exclude: set[str]) -> list[pathlib.Path]:
    """Expand files and directories into sorted .py files.

    Directories are walked recursively; any directory whose name is
    in `exclude` is skipped. __init__.py files are skipped: they
    are re-export surface, not code with its own dead definitions.
    """
    found: list[pathlib.Path] = []
    for path in paths:
        if path.is_file():
            if path.suffix == ".py":
                found.append(path)
        elif path.is_dir():
            for item in sorted(path.rglob("*.py")):
                if item.name == "__init__.py":
                    continue
                if any(part in exclude for part in item.parts):
                    continue
                found.append(item)
        else:
            print(f"dead-code: no such file or directory: {path}", file=sys.stderr)
            return []
    return sorted(set(found))


def find_dead(paths: list[pathlib.Path], exclude: set[str]) -> list[dict]:
    """Scan paths and return dead definitions, ranked by kind."""
    files = collect_files(paths, exclude)
    scans = [s for p in files if (s := scan_file(p)) is not None]
    used: set[str] = set()
    for scan in scans:
        used |= scan.used_names
    dead: list[dict] = []
    for scan in scans:
        if is_test_file(scan.path):
            # Test files still count as references, but nothing in
            # them is ever reported as dead.
            continue
        for definition in scan.definitions:
            if definition["name"] not in used:
                dead.append(
                    {
                        "path": str(scan.path),
                        "line": definition["line"],
                        "name": definition["name"],
                        "kind": definition["kind"],
                    }
                )
    dead.sort(key=lambda d: (KIND_ORDER[d["kind"]], d["path"], d["line"]))
    return dead


def format_dead(dead: list[dict]) -> list[str]:
    return [f"{d['path']}:{d['line']}: {d['name']} ({d['kind']})" for d in dead]


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # noqa: D102
        self.print_usage(sys.stderr)
        print(f"{self.prog}: error: {message}", file=sys.stderr)
        raise SystemExit(1)


def main(argv: list[str] | None = None) -> int:
    parser = _Parser(
        prog="dead-code",
        description="Find Python definitions that are never referenced.",
    )
    parser.add_argument("paths", nargs="+", help="file or directory to scan")
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="DIR",
        help="directory name to skip (repeatable; default: "
        + ", ".join(sorted(DEFAULT_EXCLUDE))
        + ")",
    )
    parser.add_argument(
        "--format", choices=["text", "json"], default="text",
        help="output format (default: text)",
    )
    args = parser.parse_args(argv)

    targets = [pathlib.Path(p) for p in args.paths]
    missing = [p for p in targets if not p.exists()]
    if missing:
        for p in missing:
            print(f"dead-code: no such file or directory: {p}", file=sys.stderr)
        return 1
    exclude = set(DEFAULT_EXCLUDE) | set(args.exclude)

    dead = find_dead(targets, exclude)
    if args.format == "json":
        print(json.dumps({"dead": dead}, indent=2))
    else:
        for line in format_dead(dead):
            print(line)
    return 2 if dead else 0


if __name__ == "__main__":
    raise SystemExit(main())
