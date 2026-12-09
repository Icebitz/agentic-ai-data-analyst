from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

_TMP = Path(tempfile.mkdtemp(prefix="analyst-test-"))
os.environ.update(
    {
        "DATA_DIR": str(_TMP),
        "LLM_MODE": "mock",
        "EXECUTION_MODE": "local",
        "APP_ENV": "test",
        "AUTH_SECRET": "test-secret",
        "ANTHROPIC_API_KEY": "",
    }
)
os.environ.pop("ANTHROPIC_API_KEY")

ROOT = Path(__file__).resolve().parents[1]


def pytest_sessionstart(session):
    subprocess.run(
        [sys.executable, "-m", "scripts.prepare_data", "--engine", "arrow"],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_TMP, ignore_errors=True)


@pytest.fixture(scope="session")
def data_dir() -> Path:
    return _TMP


@pytest.fixture(scope="session")
def manifest(data_dir):
    import json

    return json.loads((data_dir / "manifest.json").read_text())


@pytest.fixture
def analyst():
    from app.security.policies import Principal

    return Principal("ana.analyst", "analyst")


@pytest.fixture
def viewer():
    from app.security.policies import Principal

    return Principal("victor.viewer", "viewer")


@pytest.fixture
def admin():
    from app.security.policies import Principal

    return Principal("alice.admin", "admin")
