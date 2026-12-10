"""Tests for safe subprocess execution and zero orphan child process guarantees."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest
from app.core.proc_utils import (
    active_subprocess_count,
    cleanup_active_subprocesses,
    run_subprocess_safe,
)


def _pid_alive(pid: int) -> bool:
    """Cross-platform check whether a process PID is currently alive."""
    if sys.platform == "win32":
        res = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return str(pid) in res.stdout
    try:
        import os

        os.kill(pid, 0)
        return True
    except OSError:
        return False


def test_run_subprocess_safe_success_and_stdin_payload() -> None:
    """Safe runner captures output cleanly and delivers stdin payload without deadlocking."""
    res = run_subprocess_safe(
        [sys.executable, "-c", "import sys; data = sys.stdin.read().strip(); print(f'OK:{data}')"],
        input_data="viceclip-v2\n",
        timeout=10,
        check=True,
    )
    assert res.returncode == 0
    assert res.stdout.strip() == "OK:viceclip-v2"
    assert active_subprocess_count() == 0


def test_run_subprocess_safe_kills_process_tree_on_timeout(tmp_path: Path) -> None:
    """Timeout kills parent AND spawned child processes so zero orphan workers linger."""
    pid_file = tmp_path / "grandchild.pid"
    parent_script = (
        "import pathlib, subprocess, sys, time\n"
        f"pfile = pathlib.Path(r'{pid_file!s}')\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "pfile.write_text(str(child.pid), encoding='utf-8')\n"
        "time.sleep(60)\n"
    )

    with pytest.raises(subprocess.TimeoutExpired):
        run_subprocess_safe([sys.executable, "-c", parent_script], timeout=1)

    assert active_subprocess_count() == 0
    # Wait briefly for Windows process exit teardown if pid file was written before kill.
    if pid_file.is_file():
        grandchild_pid = int(pid_file.read_text(encoding="utf-8").strip())
        deadline = time.monotonic() + 3.0
        while _pid_alive(grandchild_pid) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert not _pid_alive(grandchild_pid), f"Grandchild PID {grandchild_pid} leaked as orphan!"

    assert cleanup_active_subprocesses() == 0
