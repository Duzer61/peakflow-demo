"""Проверить AST отслеживаемого Python, не исполняя код и не читая секреты."""

import ast
import subprocess
from pathlib import Path, PurePosixPath

from check_repositories import allowed


class FunctionNesting(ast.NodeVisitor):
    """Собирать def/async def внутри функций, сохраняя глубину через классы.

    Обычный метод класса уровня модуля допустим. Класс внутри функции
    не обнуляет её глубину; lambda сама по себе нарушением не является.
    """

    def __init__(self) -> None:
        """Создать независимое состояние обхода одного исходника."""
        self.depth = 0
        self.violations: list[tuple[int, str]] = []

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        """Проверить именованную функцию и пройти её потомков."""
        self.visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        """Применить к async def то же правило глубины."""
        self.visit_function(node)

    def visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        """Сохранить глубину и при обходе вложенного класса или условного блока."""
        if self.depth:
            self.violations.append((node.lineno, node.name))
        self.depth += 1
        self.generic_visit(node)
        self.depth -= 1


def python_path(name: str) -> bool:
    """Исключить секретные/производные имена до любого чтения содержимого."""
    path = PurePosixPath(name)
    return (
        path.suffix == ".py"
        and path.parts[0] in {"backend", "scripts"}
        and allowed(name, workspace=False)
        and not any(
            part.lower()
            in {
                "dist",
                "build",
                ".pytest_cache",
                ".mypy_cache",
                ".ruff_cache",
                ".tox",
                ".nox",
                "htmlcov",
                ".aws",
                ".codex",
                ".workspace.git",
            }
            or any(
                marker in part.lower()
                for marker in (
                    "private_key",
                    "private-key",
                    "keyring",
                    "vault",
                    "id_rsa",
                    "id_ed25519",
                )
            )
            for part in path.parts
        )
    )


def inspect_source(path: Path) -> list[str]:
    """Разобрать разрешённый исходник без исполнения; не выводить его при ошибке."""
    if path.is_symlink() or any(parent.is_symlink() for parent in path.parents):
        return [f"{path}: symlink is not a Python source"]
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError as error:
        return [f"{path}:{error.lineno}: invalid Python syntax"]
    except (OSError, UnicodeError):
        return [f"{path}: cannot read Python source"]
    visitor = FunctionNesting()
    visitor.visit(tree)
    return [
        f"{path}:{line}: {name}: nested def/async def"
        for line, name in visitor.violations
    ]


def main() -> None:
    """Проверить рабочее содержимое Python-файлов продуктового Git-индекса."""
    names = subprocess.check_output(
        ["git", "ls-files", "-z", "--", "backend", "scripts"]
    )
    failures: list[str] = []
    count = 0
    for raw_name in filter(None, names.split(b"\0")):
        name = raw_name.decode()
        if python_path(name):
            count += 1
            failures.extend(inspect_source(Path(name)))
    if failures:
        print("\n".join(failures))
        raise SystemExit(1)
    print(f"Python structure OK: {count} tracked sources; lambda allowed")


if __name__ == "__main__":
    main()
