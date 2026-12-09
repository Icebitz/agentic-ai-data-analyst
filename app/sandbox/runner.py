"""Restricted Python execution in an isolated, disposable Docker container.

The container is the security boundary; AST screening is an extra, early-rejection layer.
Never run model-generated code on the host. See docs/design.md for isolation limits.
"""

from __future__ import annotations

import ast
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

from app.core.config import get_settings

ALLOWED_IMPORTS = frozenset(
    {
        "math",
        "statistics",
        "json",
        "csv",
        "datetime",
        "collections",
        "itertools",
        "functools",
        "re",
        "decimal",
        "fractions",
        "random",
        "string",
        "textwrap",
    }
)
FORBIDDEN_CALLS = frozenset(
    {
        "eval",
        "exec",
        "compile",
        "__import__",
        "globals",
        "locals",
        "vars",
        "breakpoint",
        "input",
        "memoryview",
        "setattr",
        "delattr",
    }
)
MAX_OUTPUT = 20_000


def validate_code(code: str) -> list[str]:
    """Return a list of violations (empty list = acceptable)."""
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return [f"syntax error: {e.msg} (line {e.lineno})"]
    problems = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            problems += [
                f"import of '{a.name}' is not allowed"
                for a in node.names
                if a.name.split(".")[0] not in ALLOWED_IMPORTS
            ]
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] not in ALLOWED_IMPORTS:
                problems.append(f"import from '{node.module}' is not allowed")
        elif (
            isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_CALLS
        ):
            problems.append(f"call to '{node.func.id}' is not allowed")
        elif isinstance(node, ast.Attribute) and node.attr.startswith("__") and node.attr.endswith("__"):
            problems.append(f"dunder attribute access '{node.attr}' is not allowed")
    return problems


def docker_command(name: str, input_dir: Path, output_dir: Path, image: str) -> list[str]:
    # fmt: off
    return [
        "docker", "run", "--rm", "--name", name,
        "--network", "none",                         # no external networking
        "--read-only",                               # read-only root filesystem
        "--user", "65534:65534",                     # non-root (nobody)
        "--cap-drop", "ALL",                         # drop all Linux capabilities
        "--security-opt", "no-new-privileges:true",
        "--pids-limit", "64",                        # process limit
        "--memory", "256m", "--memory-swap", "256m",
        "--cpus", "0.5",
        "--ulimit", "nofile=64:64",
        "--ulimit", "fsize=10485760:10485760",
        "--tmpfs", "/tmp:rw,noexec,nosuid,size=16m",  # noqa: S108 - tmpfs inside the container
        "-v", f"{input_dir}:/sandbox/input:ro",      # restricted input (read-only)
        "-v", f"{output_dir}:/sandbox/output:rw",    # restricted output
        "-w", "/sandbox",
        "--env", "PYTHONDONTWRITEBYTECODE=1",
        image, "python", "-I", "/sandbox/input/main.py",
    ]
    # fmt: on


def run_python(
    code: str,
    input_files: dict[str, bytes] | None = None,
    *,
    timeout: float | None = None,
    image: str | None = None,
    validate: bool = True,
) -> dict[str, Any]:
    """`validate=False` exists only so tests can probe the container boundary directly."""
    s = get_settings()
    timeout = timeout or s.sandbox_timeout_seconds
    problems = validate_code(code) if validate else []
    if problems:
        return {
            "status": "rejected",
            "violations": problems,
            "stdout": "",
            "stderr": "",
            "exit_code": None,
            "duration_ms": 0,
            "outputs": [],
        }
    if not shutil.which("docker"):
        return {
            "status": "unavailable",
            "violations": [],
            "stdout": "",
            "stderr": "docker CLI not found",
            "exit_code": None,
            "duration_ms": 0,
            "outputs": [],
        }

    name = f"sbx-{uuid.uuid4().hex[:12]}"
    with tempfile.TemporaryDirectory(prefix="sbx-") as tmp:
        input_dir, output_dir = Path(tmp, "input"), Path(tmp, "output")
        input_dir.mkdir()
        output_dir.mkdir()
        output_dir.chmod(0o777)
        (input_dir / "main.py").write_text(code)
        for fname, data in (input_files or {}).items():
            (input_dir / Path(fname).name).write_bytes(data)
        input_dir.chmod(0o755)

        started = time.perf_counter()
        status = "succeeded"
        try:
            proc = subprocess.run(
                docker_command(name, input_dir, output_dir, image or s.sandbox_image),
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
            stdout, stderr, code_ = proc.stdout, proc.stderr, proc.returncode
            if code_ != 0:
                status = "failed"
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "kill", name], capture_output=True, check=False)
            stdout, stderr, code_, status = "", f"killed after {timeout:.0f}s timeout", None, "timeout"
        outputs = [{"name": p.name, "bytes": p.stat().st_size} for p in output_dir.iterdir() if p.is_file()]
        return {
            "status": status,
            "violations": [],
            "stdout": stdout[:MAX_OUTPUT],
            "stderr": stderr[:MAX_OUTPUT],
            "exit_code": code_,
            "duration_ms": int((time.perf_counter() - started) * 1000),
            "outputs": outputs,
        }
