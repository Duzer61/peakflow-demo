"""Проверить разделение индексов по именам, не открывая содержимое файлов."""

import re
import subprocess
import sys
from pathlib import PurePosixPath

PRODUCT_DIRS = {
    "backend",
    "frontend",
    "scripts",
    "toolchain",
    "tests",
    "ops",
    ".github",
}
PRODUCT_FILES = {
    "README.md",
    "DEVELOPMENT.md",
    ".gitignore",
    ".dockerignore",
    ".env.example",
    ".python-version",
    ".node-version",
    "compose.dev.yaml",
}
WORK_FILES = {"AGENTS.md", "WORKSPACE.md"}
ENV_FILE_SUFFIX = re.compile(r"\.env(?:$|[.~])")


def allowed(name: str, workspace: bool) -> bool:
    """Проверить назначение пути и исключить секретные/производные файлы."""
    path = PurePosixPath(name)
    for part in path.parts:
        lowered = part.lower()
        if (
            (
                (lowered.startswith(".env") or ENV_FILE_SUFFIX.search(lowered))
                and part != ".env.example"
            )
            or any(word in lowered for word in ("secret", "credential"))
            or lowered.endswith((".pem", ".key", ".pyc"))
            or part in {"__pycache__", "node_modules", ".venv", ".git", ".local"}
        ):
            return False
    if workspace:
        return name in WORK_FILES or path.parts[0] in {"docs", ".agents"}
    return name in PRODUCT_FILES or path.parts[0] in PRODUCT_DIRS


def main() -> None:
    """Проверить все индексированные пути текущего репозитория."""
    directory = subprocess.check_output(
        ["git", "rev-parse", "--git-dir"], text=True
    ).strip()
    workspace = directory.endswith(".workspace.git")
    entries = subprocess.check_output(["git", "ls-files", "--stage", "-z"]).split(b"\0")
    invalid = []
    for entry in filter(None, entries):
        metadata, raw_name = entry.split(b"\t", 1)
        name = raw_name.decode()
        if metadata.startswith(b"120000") or not allowed(name, workspace):
            invalid.append(name)
    if invalid:
        print(
            "Repository partition rejected paths:\n" + "\n".join(invalid),
            file=sys.stderr,
        )
        raise SystemExit(1)
    print(f"Repository partition OK: {'workspace' if workspace else 'product'}")


if __name__ == "__main__":
    main()
