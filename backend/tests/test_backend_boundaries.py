"""Исполняемые ограничения импортов; проверяются также локальные импорты."""

import ast
import sys
from importlib.util import resolve_name
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1] / "src" / "peakflow"
sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))
from check_python_structure import python_path  # noqa: E402


def forbidden(source: str, dependency: str) -> bool:
    """Отличить разрешённый публичный auth-доступ от внутренних зависимостей."""
    if source.startswith("peakflow.security"):
        return dependency.startswith(
            (
                "peakflow.auth",
                "peakflow.diary",
                "peakflow.operations",
                "peakflow.mail",
                "peakflow.accounts",
                "peakflow.measurements",
                "peakflow.comparison",
            )
        )
    if source.startswith("peakflow.api"):
        return dependency.startswith(
            ("peakflow.auth.problems", "peakflow.auth.repository", "peakflow.auth.security")
        )
    if source in {
        "peakflow.operations.service",
        "peakflow.operations.repository",
        "peakflow.db.queries",
    }:
        return dependency.startswith("peakflow.auth")
    if source in {
        "peakflow.auth.service",
        "peakflow.auth.password_attempts",
        "peakflow.auth.captcha_policy",
        "peakflow.auth.flow_actions",
    }:
        return dependency.startswith("peakflow.diary")
    if source.startswith("peakflow.diary") and dependency.startswith("peakflow.auth"):
        return not (
            dependency == "peakflow.auth.access" or dependency.startswith("peakflow.auth.access.")
        )
    return False


def dependencies(source: str, module: str = "peakflow.diary.service") -> list[str]:
    """Прочитать Python AST без импорта и исполнения проверяемого модуля."""
    result: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            result.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            name = "." * node.level + (node.module or "")
            name = resolve_name(name, module.rpartition(".")[0]) if node.level else name
            result.extend(name + "." + alias.name for alias in node.names)
    return result


@pytest.mark.parametrize(
    ("source", "dependency"),
    [
        ("peakflow.security.signing", "peakflow.auth.passwords"),
        ("peakflow.security.encryption", "peakflow.mail"),
        ("peakflow.api.boundary", "peakflow.auth.problems"),
        ("peakflow.auth.service", "peakflow.diary.service"),
        ("peakflow.auth.password_attempts", "peakflow.diary.service"),
        ("peakflow.auth.captcha_policy", "peakflow.diary.service"),
        ("peakflow.auth.flow_actions", "peakflow.diary.service"),
        ("peakflow.diary.service", "peakflow.auth.context"),
        ("peakflow.diary.snapshot", "peakflow.auth.security"),
    ],
)
def test_guard_detects_forbidden_direction(source: str, dependency: str) -> None:
    assert forbidden(source, dependencies(f"from {dependency} import value")[0])
    assert forbidden(source, dependencies(f"def f():\n    import {dependency}")[0])


def test_guard_allows_public_access() -> None:
    assert not forbidden("peakflow.diary.service", "peakflow.auth.access")
    assert not forbidden("peakflow.api.bootstrap", "peakflow.auth.http")
    assert not forbidden("peakflow.diary.service", "peakflow.auth.access.Access")
    assert forbidden("peakflow.diary.service", dependencies("from ..auth import passwords")[0])
    assert not forbidden("peakflow.api.boundary", "peakflow.errors")


def test_source_dependencies_respect_boundaries() -> None:
    # Только каталог собственных .py; секретные/конфигурационные файлы не читаются.
    violations: list[str] = []
    for path in ROOT.rglob("*.py"):
        if not python_path(str(path.relative_to(ROOT.parents[2]))) or path.is_symlink():
            continue
        name = "peakflow." + ".".join(path.relative_to(ROOT).with_suffix("").parts)
        violations.extend(
            f"{name} -> {dependency}"
            for dependency in dependencies(path.read_text(), name)
            if forbidden(name, dependency)
        )
    assert violations == []
