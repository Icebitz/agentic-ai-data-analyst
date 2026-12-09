import shutil
import subprocess

import pytest

from app.sandbox.runner import docker_command, run_python, validate_code


def test_ast_screening():
    assert validate_code("import statistics\nprint(statistics.mean([1, 2]))") == []
    assert validate_code("import os")
    assert validate_code("import subprocess")
    assert validate_code("from socket import socket")
    assert validate_code("eval('1+1')")
    assert validate_code("().__class__.__bases__[0].__subclasses__()")
    assert validate_code("def broken(:")


def test_docker_command_hardening(tmp_path):
    cmd = " ".join(docker_command("x", tmp_path, tmp_path, "img"))
    for flag in (
        "--network none",
        "--read-only",
        "--user 65534:65534",
        "--cap-drop ALL",
        "no-new-privileges:true",
        "--pids-limit 64",
        "--memory 256m",
        "--cpus 0.5",
    ):
        assert flag in cmd
    assert "--privileged" not in cmd and "docker.sock" not in cmd
    assert f"{tmp_path}:/sandbox/input:ro" in cmd


def _image_available() -> bool:
    if not shutil.which("docker"):
        return False
    r = subprocess.run(
        ["docker", "image", "inspect", "agentic-analyst-sandbox:latest"], capture_output=True, check=False
    )
    return r.returncode == 0


docker = pytest.mark.skipif(not _image_available(), reason="docker or sandbox image not available")


@pytest.mark.docker
@docker
def test_sandbox_runs_allowed_code():
    r = run_python(
        "import json\nprint(json.dumps({'ok': 1}))\nopen('/sandbox/output/r.txt', 'w').write('x')", timeout=20
    )
    assert r["status"] == "succeeded" and '"ok": 1' in r["stdout"]
    assert r["outputs"] == [{"name": "r.txt", "bytes": 1}]


@pytest.mark.docker
@docker
def test_sandbox_isolation_boundary():
    code = """import os, socket
def t(name, f):
    try:
        f(); print(name, 'ALLOWED')
    except Exception:
        print(name, 'blocked')
t('root_fs', lambda: open('/etc/x', 'w'))
t('input_dir', lambda: open('/sandbox/input/x', 'w'))
t('network', lambda: socket.create_connection(('1.1.1.1', 53), timeout=2))
t('docker_socket', lambda: open('/var/run/docker.sock'))
print('uid', os.getuid())
"""
    r = run_python(code, timeout=20, validate=False)
    assert "ALLOWED" not in r["stdout"], r["stdout"]
    assert "uid 65534" in r["stdout"]


@pytest.mark.docker
@docker
def test_sandbox_timeout_and_memory_limit():
    assert run_python("while True:\n    pass", timeout=3)["status"] == "timeout"
    mem = run_python("x = bytearray(600 * 1024 * 1024)", timeout=20)
    assert mem["status"] == "failed"
