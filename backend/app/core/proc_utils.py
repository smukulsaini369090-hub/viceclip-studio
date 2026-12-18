"""
ViceClip Studio — Safe Subprocess Execution, Secret Redaction & Disk Utilities
===============================================================================
Centralized utilities guaranteeing:
  - Hidden console windows on Windows (`CREATE_NO_WINDOW`)
  - UTF-8 (`errors="replace"`) text decoding so Hindi/emoji/Unicode filenames never crash
  - Cross-OS process-group / tree termination (`taskkill /T /F` on Windows, `killpg` on POSIX)
  - Pipe stream closing on timeout/abort to prevent Windows handle leaks
  - Secret redaction filter scrubbing API keys, tokens, cookies, and Bearer headers
  - Atomic file writes & disk-space pre-flight guards
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("viceclip.proc_utils")

WIN_CREATE_NO_WINDOW: int = 0x08000000 if sys.platform == "win32" else 0
WIN_BELOW_NORMAL_PRIORITY_CLASS: int = 0x00004000 if sys.platform == "win32" else 0

_ACTIVE_LOCK = threading.Lock()
_ACTIVE_PROCS: set[subprocess.Popen[Any]] = set()

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"AIza[0-9A-Za-z_\-]{20,}"), "AIza***REDACTED***"),
    (re.compile(r"AQ\.[0-9A-Za-z_\-\.]{20,}"), "AQ.***REDACTED***"),
    (re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s,;\"']+"), r"\1***REDACTED***"),
    (re.compile(r"(?i)(x-worker-token\s*[:=]\s*)[^\s,;\"']+"), r"\1***REDACTED***"),
    (re.compile(r"(?i)((?:^|[\s?&;,])(?:token|key|api_key|sig|signature)=)[^&\s\"']+"), r"\1***REDACTED***"),
    (re.compile(r"(?i)((?:gemini_api_key|worker_access_token)\s*[:=]\s*['\"]?)[^'\"\s,;]+"), r"\1***REDACTED***"),
    (re.compile(r"(?i)(cookie\s*:\s*)[^\r\n]+"), r"\1***REDACTED***"),
)


def redact_secrets(text: str) -> str:
    """Scrub known API key, bearer token, query token, and cookie patterns from text."""
    if not text:
        return ""
    out = str(text)
    for pat, repl in _SECRET_PATTERNS:
        out = pat.sub(repl, out)
    # Also redact live env secrets if loaded
    for env_key in ("GEMINI_API_KEY", "WORKER_ACCESS_TOKEN"):
        val = os.environ.get(env_key, "").strip()
        if len(val) >= 8 and val in out:
            out = out.replace(val, f"{val[:4]}...REDACTED")
    return out


class SecretRedactingFilter(logging.Filter):
    """Logging filter that scrubs secrets from log messages and formatted args."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            scrubbed = redact_secrets(rendered)
            if scrubbed != rendered:
                record.msg = scrubbed
                record.args = ()
        except Exception:
            pass
        return True


def install_secret_redaction_filter() -> None:
    """Attach SecretRedactingFilter idempotently to the root logger and its handlers."""
    root = logging.getLogger()
    if not any(isinstance(f, SecretRedactingFilter) for f in root.filters):
        root.addFilter(SecretRedactingFilter())
    for handler in root.handlers:
        if not any(isinstance(f, SecretRedactingFilter) for f in handler.filters):
            handler.addFilter(SecretRedactingFilter())


def require_free_disk_space(target_path: str | Path, min_bytes: int, label: str = "operation") -> int:
    """
    Verify target filesystem has at least `min_bytes` available.
    Returns available free bytes; raises AppError(507) if insufficient.
    """
    p = Path(target_path).resolve()
    probe = p if p.exists() else p.parent
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        usage = shutil.disk_usage(str(probe))
    except OSError:
        return min_bytes
    if usage.free < min_bytes:
        from app.core.errors import AppError

        req_mb = max(1, round(min_bytes / (1024 * 1024)))
        free_mb = max(0, round(usage.free / (1024 * 1024)))
        raise AppError(
            "INSUFFICIENT_DISK_SPACE",
            "Low Disk Space",
            f"Not enough disk space for {label}: need {req_mb} MB, only {free_mb} MB free.",
            "Free up space (delete old exports or Smart Cache items) and try again.",
            retryable=False,
            status_code=507,
            details_safe=f"required_mb={req_mb},free_mb={free_mb}",
        )
    return usage.free


def atomic_write_bytes(target_path: str | Path, data: bytes, *, posix_mode: int | None = None) -> Path:
    """Write bytes atomically via temp file + fsync + os.replace."""
    target = Path(target_path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        if posix_mode is not None and sys.platform != "win32":
            os.chmod(str(tmp_path), posix_mode)
        os.replace(str(tmp_path), str(target))
        if posix_mode is not None and sys.platform != "win32":
            os.chmod(str(target), posix_mode)
        return target
    except BaseException:
        safe_unlink_retry(tmp_path)
        raise


def atomic_write_text(
    target_path: str | Path,
    text: str,
    *,
    encoding: str = "utf-8",
    posix_mode: int | None = None,
) -> Path:
    """Write UTF-8 (no BOM) text atomically."""
    return atomic_write_bytes(target_path, text.encode(encoding), posix_mode=posix_mode)


def safe_unlink_retry(path: str | Path, *, attempts: int = 4, delay_sec: float = 0.08) -> bool:
    """Delete a file with bounded retry for Windows WinError 32 handle release."""
    p = Path(path)
    for idx in range(max(1, attempts)):
        try:
            if not p.exists():
                return True
            p.unlink(missing_ok=True)
            return True
        except PermissionError:
            if idx + 1 >= attempts:
                logger.warning("Could not unlink locked temp file after %d tries: %s", attempts, p.name)
                return False
            time.sleep(delay_sec * (idx + 1))
        except OSError as exc:
            logger.debug("Unlink skipped for %s: %s", p.name, exc)
            return False
    return False


def _close_proc_pipes(proc: subprocess.Popen[Any]) -> None:
    for stream in (proc.stdin, proc.stdout, proc.stderr):
        if stream is not None:
            try:
                stream.close()
            except OSError:
                pass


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
                encoding="utf-8",
                errors="replace",
                timeout=5,
                check=False,
                shell=False,
                creationflags=WIN_CREATE_NO_WINDOW,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            logger.debug("taskkill fallback for PID %s: %s", proc.pid, exc)
    else:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except (OSError, ProcessLookupError) as exc:
            logger.debug("killpg fallback for PID %s: %s", proc.pid, exc)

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
            _close_proc_pipes(proc)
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
    low_priority: bool = False,
) -> subprocess.CompletedProcess[Any]:
    """
    Execute a command synchronously with zero console flash, UTF-8 safe decoding,
    optional polite background priority, guaranteed process-tree cleanup, and pipe
    closure on timeout or cancellation.
    """
    stdin_mode = subprocess.PIPE if input_data is not None else subprocess.DEVNULL
    creation_flags = WIN_CREATE_NO_WINDOW | (WIN_BELOW_NORMAL_PRIORITY_CLASS if low_priority else 0)
    popen_kwargs: dict[str, Any] = {
        "stdin": stdin_mode,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": text,
        "cwd": cwd,
        "env": env,
        "shell": False,
        "creationflags": creation_flags,
    }
    if text:
        popen_kwargs["encoding"] = "utf-8"
        popen_kwargs["errors"] = "replace"
    if sys.platform != "win32":
        popen_kwargs["start_new_session"] = True

    proc = subprocess.Popen(cmd, **popen_kwargs)
    if low_priority and sys.platform != "win32" and hasattr(os, "setpriority") and hasattr(os, "PRIO_PROCESS"):
        try:
            os.setpriority(os.PRIO_PROCESS, proc.pid, 5)
        except (OSError, PermissionError):
            pass
    with _ACTIVE_LOCK:
        _ACTIVE_PROCS.add(proc)

    try:
        stdout, stderr = proc.communicate(input=input_data, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        logger.warning(
            "Subprocess timed out after %ss, killing tree: %s",
            timeout,
            Path(cmd[0]).name if cmd else "",
        )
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
        _close_proc_pipes(proc)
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
