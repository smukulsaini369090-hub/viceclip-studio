"""
ViceClip Studio — Safe Subprocess Execution & Orphan Process Cleanup
====================================================================
Centralized subprocess runner for FFmpeg, FFprobe, Ollama/edge-tts workers,
and diagnostic CLI calls. Guarantees:
  - Hidden console windows on Windows (`CREATE_NO_WINDOW`)
  - Non-blocking `stdin=subprocess.DEVNULL` when no stdin payload is provided
  - Deterministic process-tree termination on timeout or task cancellation
    so `ffmpeg.exe` orphans never remain alive locking GPU/disk handles
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import sys
import threading
from typing import Any

logger = logging.getLogger("viceclip.proc_utils")

WIN_CREATE_NO_WINDOW: int = 0x08000000 if sys.platform == "win32" else 0

_ACTIVE_LOCK = threading.Lock()
_ACTIVE_PROCS: set[subprocess.Popen[Any]] = set()


def kill_process_tree(proc: subprocess.Popen[Any]) -> None:
    """Terminate a running process and any child processes it spawned."""
    if proc.poll() is not None:
        return

    if sys.platform == "win32":
        taskkill_bin = shutil.which("taskkill") or "taskkill"
        try:
            subprocess.run(
                [taskkill_bin, "/PID", str(proc.pid), "/T", "/F"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
                shell=False,
                creationflags=WIN_CREATE_NO_WINDOW,
            )
        except (OSError, subprocess.SubprocessError):
            pass

    if proc.poll() is None:
        try:
            proc.kill()
        except OSError:
            pass
    try:
        proc.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        pass


def active_subprocess_count() -> int:
    """Return the count of tracked subprocesses currently still alive."""
    with _ACTIVE_LOCK:
        stale = {p for p in _ACTIVE_PROCS if p.poll() is not None}
        _ACTIVE_PROCS.difference_update(stale)
        return len(_ACTIVE_PROCS)


def cleanup_active_subprocesses() -> int:
    """Kill all currently tracked alive subprocesses (best-effort shutdown helper)."""
    with _ACTIVE_LOCK:
        targets = list(_ACTIVE_PROCS)
    killed = 0
    for proc in targets:
        if proc.poll() is None:
            kill_process_tree(proc)
            killed += 1
    with _ACTIVE_LOCK:
        _ACTIVE_PROCS.difference_update({p for p in targets if p.poll() is not None})
    return killed


def run_subprocess_safe(
    cmd: list[str],
    *,
    timeout: int | None = 60,
    check: bool = False,
    text: bool = True,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
    input_data: str | bytes | None = None,
) -> subprocess.CompletedProcess[Any]:
    """
    Execute a command synchronously with zero console flash and guaranteed
    process-tree cleanup on timeout, cancellation, or unexpected failure.
    """
    stdin_mode = subprocess.PIPE if input_data is not None else subprocess.DEVNULL
    proc = subprocess.Popen(
        cmd,
        stdin=stdin_mode,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=text,
        cwd=cwd,
        env=env,
        shell=False,
        creationflags=WIN_CREATE_NO_WINDOW,
    )
    with _ACTIVE_LOCK:
        _ACTIVE_PROCS.add(proc)

    try:
        stdout, stderr = proc.communicate(input=input_data, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        logger.warning("Subprocess timed out after %ss, killing tree: %s", timeout, cmd[0] if cmd else "")
        kill_process_tree(proc)
        try:
            rem_out, rem_err = proc.communicate(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            rem_out, rem_err = exc.stdout, exc.stderr
        raise subprocess.TimeoutExpired(
            cmd=cmd,
            timeout=timeout if timeout is not None else 0,
            output=rem_out,
            stderr=rem_err,
        ) from exc
    except BaseException:
        kill_process_tree(proc)
        raise
    finally:
        if proc.poll() is None:
            kill_process_tree(proc)
        with _ACTIVE_LOCK:
            _ACTIVE_PROCS.discard(proc)

    result = subprocess.CompletedProcess(
        args=cmd,
        returncode=proc.returncode if proc.returncode is not None else -1,
        stdout=stdout,
        stderr=stderr,
    )
    if check and result.returncode != 0:
        raise subprocess.CalledProcessError(
            returncode=result.returncode,
            cmd=cmd,
            output=result.stdout,
            stderr=result.stderr,
        )
    return result
