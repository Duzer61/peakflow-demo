"""Проверка guard через CLI в отдельном синтетическом Git-индексе."""

import subprocess
import sys
from pathlib import Path

import pytest

GUARD = Path(__file__).parents[2] / "scripts/check_python_structure.py"


def run_guard(root: Path, files: dict[str, str]) -> subprocess.CompletedProcess[str]:
    subprocess.run(["git", "init", "--quiet", str(root)], check=True)
    for name, source in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source)
        subprocess.run(["git", "-C", str(root), "add", "--", name], check=True)
    return subprocess.run(
        [sys.executable, str(GUARD)], cwd=root, text=True, capture_output=True, check=False
    )


@pytest.mark.parametrize(
    ("source", "line", "name"),
    [
        ("def outer():\n    def inner(): pass\n", 2, "inner"),
        ("async def outer():\n    async def inner(): pass\n", 2, "inner"),
        ("def outer():\n    class Hidden:\n        def method(self): pass\n", 3, "method"),
        ("class Top:\n    def method(self):\n        def hidden(): pass\n", 3, "hidden"),
    ],
)
def test_guard_rejects_named_function_inside_function(
    tmp_path: Path, source: str, line: int, name: str
) -> None:
    result = run_guard(tmp_path, {"backend/src/example.py": source})
    assert result.returncode == 1
    assert f"backend/src/example.py:{line}: {name}" in result.stdout
    assert source not in result.stdout + result.stderr


@pytest.mark.parametrize(
    "source",
    [
        "def top(): pass\n",
        "class Top:\n    async def method(self): pass\n",
        "def top():\n    return lambda item: item\n",
        "if __name__ == '__main__':\n    @decorator\n    def top(): pass\n",
        'EXAMPLE = "def outer():\\n    def inner(): pass"\n',
        "type Value = int\ndef top(value: Value): pass\n",
    ],
)
def test_guard_allows_module_methods_lambdas_and_code_strings(tmp_path: Path, source: str) -> None:
    assert run_guard(tmp_path, {"scripts/example.py": source}).returncode == 0


def test_guard_filters_scope_and_sensitive_derived_paths_before_reading(tmp_path: Path) -> None:
    # Невалидный Python обнаружил бы случайное чтение исключённых путей.
    skipped = (
        "backend/.env.py",
        "backend/.env.backup/example.py",
        "backend/secrets/store.py",
        "scripts/credentials.py",
        "backend/.venv/lib/generated.py",
        "backend/__pycache__/generated.py",
        "backend/dist/generated.py",
        "backend/.pytest_cache/generated.py",
        "scripts/.aws/store.py",
        "backend/private_key/store.py",
        "frontend/example.py",
        ".agents/example.py",
    )
    files = dict.fromkeys(skipped, "not valid Python!")
    files["backend/tests/example.py"] = "def top(): pass\n"
    assert run_guard(tmp_path, files).returncode == 0


def test_guard_reports_syntax_error_without_source(tmp_path: Path) -> None:
    result = run_guard(tmp_path, {"backend/broken.py": "private-marker ???"})
    assert result.returncode == 1
    assert "backend/broken.py:1" in result.stdout
    assert "private-marker" not in result.stdout + result.stderr


def test_guard_does_not_open_symlink_target(tmp_path: Path) -> None:
    run_guard(tmp_path, {})
    target = tmp_path / "synthetic.txt"
    target.write_text("private-marker ???")
    path = tmp_path / "backend/link.py"
    path.parent.mkdir()
    path.symlink_to(target)
    subprocess.run(["git", "-C", str(tmp_path), "add", "backend/link.py"], check=True)
    result = subprocess.run(
        [sys.executable, str(GUARD)], cwd=tmp_path, text=True, capture_output=True, check=False
    )
    assert result.returncode == 1
    assert "symlink" in result.stdout
    assert "private-marker" not in result.stdout + result.stderr
