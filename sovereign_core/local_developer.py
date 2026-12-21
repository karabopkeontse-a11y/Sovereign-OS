"""Bounded local developer operations scoped to one workspace project.

No arbitrary command, shell, Git commit/push/remote mutation, deployment, or network operation
is exposed. The only Git write is fixed local initialization behind persisted approval; test execution
is also separately approval-gated.
"""
from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path, PurePosixPath

MAX_OUTPUT_BYTES = 12_000
MAX_PROCESS_OUTPUT_BYTES = 2_000_000
MAX_PYTHON_FILES = 250
MAX_SOURCE_BYTES = 1_000_000
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".tox", ".mypy_cache"}


def _project_root(workspace_root: Path, project_path: str) -> Path:
    base = Path(workspace_root).resolve()
    if not isinstance(project_path, str) or not project_path or len(project_path) > 240:
        raise ValueError("Choose a workspace-relative project folder.")
    if "\\" in project_path or "\x00" in project_path:
        raise ValueError("Project paths must use safe workspace-relative separators.")
    relative = PurePosixPath(project_path)
    if relative.is_absolute() or any(part in {"", ".", ".."} for part in relative.parts) and project_path != ".":
        raise ValueError("Project path must not be absolute or contain traversal segments.")
    target = base
    if project_path != ".":
        for part in relative.parts:
            target = target / part
            if target.is_symlink():
                raise ValueError("Project folders cannot cross symbolic links.")
    resolved = target.resolve()
    try:
        resolved.relative_to(base)
    except ValueError as exc:
        raise ValueError("Project path escaped the active workspace.") from exc
    if not resolved.is_dir():
        raise FileNotFoundError("The selected project folder does not exist in this workspace.")
    return resolved


def _safe_env(*, git: bool = False) -> dict[str, str]:
    keep = {
        "PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "HOME",
        "USERPROFILE", "APPDATA", "LOCALAPPDATA", "LANG", "LC_ALL",
    }
    env = {key: value for key, value in os.environ.items() if key.upper() in keep}
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if git:
        env.update({
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_OPTIONAL_LOCKS": "0",
            "GIT_PAGER": "cat",
            "GIT_EXTERNAL_DIFF": "",
        })
    return env


def _run_fixed(argv: list[str], cwd: Path, check_cancelled, timeout: int = 120, *, git: bool = False) -> dict:
    started = time.monotonic()
    with tempfile.TemporaryFile() as output:
        process = subprocess.Popen(
            argv, cwd=str(cwd), env=_safe_env(git=git),
            stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
            shell=False, close_fds=(os.name != "nt"),
        )
        try:
            while process.poll() is None:
                check_cancelled()
                output.flush()
                if output.tell() > MAX_PROCESS_OUTPUT_BYTES:
                    process.kill()
                    process.wait(timeout=5)
                    raise RuntimeError("The project check exceeded the 2 MB output safety limit.")
                if time.monotonic() - started > timeout:
                    process.kill()
                    process.wait(timeout=5)
                    raise TimeoutError("The approved project check exceeded its time limit.")
                time.sleep(0.15)
            output.seek(0, os.SEEK_END)
            size = output.tell()
            if size > MAX_PROCESS_OUTPUT_BYTES:
                raise RuntimeError("The project check exceeded the 2 MB output safety limit.")
            output.seek(max(0, size - MAX_OUTPUT_BYTES))
            raw = output.read(MAX_OUTPUT_BYTES + 1)
        except Exception:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
            raise
    return {
        "exit_code": int(process.returncode),
        "output_tail": raw.decode("utf-8", errors="replace")[-MAX_OUTPUT_BYTES:],
        "duration_seconds": round(time.monotonic() - started, 2),
        "output_truncated": size > MAX_OUTPUT_BYTES,
    }


def execute_local_developer_tool(tool_name: str, arguments: dict, workspace_root: Path, check_cancelled) -> dict:
    project = _project_root(workspace_root, arguments["project_path"])
    project_relative = arguments["project_path"]
    if tool_name == "developer.git.init":
        git = shutil.which("git")
        if not git:
            raise FileNotFoundError("Git is not installed or is not available on PATH.")
        git_metadata = project / ".git"
        if git_metadata.exists() or git_metadata.is_symlink():
            raise ValueError("The selected project already contains Git metadata.")
        result = _run_fixed(
            [git, "-C", str(project), "init"], project, check_cancelled,
            timeout=20, git=True,
        )
        initialized = result["exit_code"] == 0 and git_metadata.is_dir() and not git_metadata.is_symlink()
        return {
            "tool": tool_name, "status": "initialized" if initialized else "failed",
            "project_path": project_relative, "exit_code": result["exit_code"],
            "git_metadata_created": initialized, "network_access": False,
            "output_tail": result["output_tail"], "duration_seconds": result["duration_seconds"],
        }

    if tool_name == "developer.git.status":
        git = shutil.which("git")
        if not git:
            raise FileNotFoundError("Git is not installed or is not available on PATH.")
        git_metadata = project / ".git"
        if git_metadata.is_symlink() or not git_metadata.is_dir():
            raise ValueError("Git status requires a normal in-workspace .git directory; linked worktrees are not supported.")
        result = _run_fixed(
            [git, "-C", str(project), "-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false", "status", "--short", "--branch", "--untracked-files=normal"],
            project, check_cancelled, timeout=20, git=True,
        )
        return {
            "tool": tool_name, "status": "ok" if result["exit_code"] == 0 else "failed",
            "project_path": project_relative, "git_status": result["output_tail"],
            "exit_code": result["exit_code"], "duration_seconds": result["duration_seconds"],
            "read_only": True, "network_access": False,
        }

    if tool_name == "developer.python.syntax_check":
        files = []
        for current, dirs, names in os.walk(project, followlinks=False):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not (Path(current) / d).is_symlink())
            for name in sorted(names):
                if name.endswith(".py"):
                    path = Path(current) / name
                    if path.is_symlink():
                        continue
                    files.append(path)
                    if len(files) > MAX_PYTHON_FILES:
                        raise ValueError("Python syntax checks are limited to 250 source files per run.")
        errors = []
        if not files:
            errors.append({"path": project_relative, "error": "No Python source files were found in this project."})
        for path in files:
            check_cancelled()
            if path.stat().st_size > MAX_SOURCE_BYTES:
                errors.append({"path": path.relative_to(project).as_posix(), "error": "source file exceeds 1 MB"})
                continue
            try:
                ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
            except (OSError, UnicodeError, SyntaxError) as exc:
                errors.append({
                    "path": path.relative_to(project).as_posix(),
                    "error": f"{type(exc).__name__}: {str(exc)[:240]}",
                })
        return {
            "tool": tool_name, "status": "passed" if not errors else "failed",
            "project_path": project_relative, "files_checked": len(files),
            "error_count": len(errors), "errors": errors[:50],
            "read_only": True, "code_executed": False,
        }

    if tool_name == "developer.python.tests":
        tests = project / "tests"
        if not tests.is_dir() or tests.is_symlink():
            raise ValueError("The project must contain a real tests folder for unittest discovery.")
        result = _run_fixed(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test*.py", "-v"],
            project, check_cancelled, timeout=180,
        )
        summary = re.search(r"\\bRan\\s+(\\d+)\\s+tests?\\b", result["output_tail"])
        tests_discovered = int(summary.group(1)) if summary else 0
        test_run_passed = result["exit_code"] == 0 and tests_discovered > 0
        return {
            "tool": tool_name, "status": "passed" if test_run_passed else "failed",
            "project_path": project_relative, "interpreter": Path(sys.executable).name,
            "tests_discovered": tests_discovered,
            "reason": "" if tests_discovered else "No unittest tests were discovered; a zero-test run is not a successful check.",
            **result, "project_code_executed": True,
            "network_isolation": "not_guaranteed",
            "scope": "approved Python unittest discovery in the selected workspace project",
        }

    if tool_name == "developer.node.tests":
        node = shutil.which("node")
        if not node:
            raise FileNotFoundError("Node.js is not installed or is not available on PATH.")
        result = _run_fixed([node, "--test"], project, check_cancelled, timeout=180)
        summary = re.search(r"(?:ℹ\\s+|#\\s*)tests\\s+(\\d+)", result["output_tail"])
        tests_discovered = int(summary.group(1)) if summary else 0
        test_run_passed = result["exit_code"] == 0 and tests_discovered > 0
        return {
            "tool": tool_name, "status": "passed" if test_run_passed else "failed",
            "project_path": project_relative, "tests_discovered": tests_discovered,
            "reason": "" if tests_discovered else "Node did not report any discovered tests; a zero-test run is not a successful check.",
            **result, "project_code_executed": True,
            "network_isolation": "not_guaranteed",
            "scope": "approved Node built-in test runner in the selected workspace project",
        }

    if tool_name == "developer.node.syntax_check":
        node = shutil.which("node")
        if not node:
            raise FileNotFoundError("Node.js is not installed or is not available on PATH.")
        relative = arguments["path"]
        target = project
        for part in PurePosixPath(relative).parts:
            target = target / part
            if target.is_symlink():
                raise ValueError("Node source paths cannot cross symbolic links.")
        target = target.resolve()
        try:
            target.relative_to(project)
        except ValueError as exc:
            raise ValueError("Node source file escaped the selected project.") from exc
        if not target.is_file() or target.suffix.casefold() not in {".js", ".mjs", ".cjs"}:
            raise ValueError("Select one existing .js, .mjs or .cjs source file.")
        if target.stat().st_size > MAX_SOURCE_BYTES:
            raise ValueError("Node syntax checks are limited to source files up to 1 MB.")
        result = _run_fixed([node, "--check", str(target)], project, check_cancelled, timeout=20)
        return {
            "tool": tool_name, "status": "passed" if result["exit_code"] == 0 else "failed",
            "project_path": project_relative, "path": relative,
            **result, "read_only": True, "code_executed": False,
        }

    raise ValueError("This local developer operation is not registered.")


def developer_tool_health() -> dict:
    git, node = shutil.which("git"), shutil.which("node")
    return {
        "available": True,
        "tools": {
            "git": {"available": bool(git), "executable": git},
            "python": {"available": bool(sys.executable), "executable": sys.executable},
            "node": {"available": bool(node), "executable": node},
        },
        "execution_policy": "fixed allowlisted operations; Python tests require persisted human approval",
    }
