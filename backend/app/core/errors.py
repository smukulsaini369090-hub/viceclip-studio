"""
VICECLIP STUDIO — Unified Structured Error Contract & Safe Classifier
====================================================================
Standardizes every API and SSE error payload without ever leaking raw Python
tracebacks, API keys, worker tokens, cookies, or host filesystem internals:

    {
        "error_code": "...",
        "title": "...",
        "message": "...",
        "recovery_action": "...",
        "retryable": bool,
        "details_safe": "...",
        "detail": "..."   # backward-compatible alias of message
    }
"""

from __future__ import annotations

from typing import Any

from app.core.proc_utils import redact_secrets


class AppError(Exception):
    """Typed, user-safe application error with structured recovery guidance."""

    def __init__(
        self,
        error_code: str,
        title: str,
        message: str,
        recovery_action: str = "Try again or check the application logs.",
        *,
        retryable: bool = False,
        status_code: int = 500,
        details_safe: str = "",
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.title = title
        self.message = redact_secrets(message)[:500]
        self.recovery_action = redact_secrets(recovery_action)[:300]
        self.retryable = retryable
        self.status_code = status_code
        self.details_safe = redact_secrets(details_safe)[:300]

    def to_payload(self) -> dict[str, Any]:
        return format_error_payload(
            error_code=self.error_code,
            title=self.title,
            message=self.message,
            recovery_action=self.recovery_action,
            retryable=self.retryable,
            details_safe=self.details_safe,
        )


def format_error_payload(
    *,
    error_code: str,
    title: str,
    message: str,
    recovery_action: str = "Please try again.",
    retryable: bool = False,
    details_safe: str = "",
) -> dict[str, Any]:
    """Build the canonical structured error envelope (keeps `detail` for compatibility)."""
    safe_msg = redact_secrets(str(message or "An unexpected error occurred."))[:500]
    safe_rec = redact_secrets(str(recovery_action or ""))[:300]
    safe_det = redact_secrets(str(details_safe or ""))[:300]
    return {
        "error_code": error_code,
        "title": title,
        "message": safe_msg,
        "recovery_action": safe_rec,
        "retryable": bool(retryable),
        "details_safe": safe_det,
        "detail": safe_msg,
    }


def classify_http_status(status_code: int, raw_detail: Any) -> dict[str, Any]:
    """Wrap FastAPI HTTPException detail into the structured error contract."""
    if isinstance(raw_detail, dict) and "error_code" in raw_detail:
        payload = dict(raw_detail)
        payload.setdefault("detail", payload.get("message", "Request failed."))
        return payload

    if isinstance(raw_detail, list):
        parts: list[str] = []
        for item in raw_detail:
            if isinstance(item, dict):
                loc = ".".join(str(p) for p in item.get("loc", []) if p not in ("body",))
                msg = str(item.get("msg", "Invalid value"))
                parts.append(f"{loc}: {msg}" if loc else msg)
            else:
                parts.append(str(item))
        text = "; ".join(parts) or "Validation error."
    else:
        text = str(raw_detail or "Request failed.")

    code_map = {
        400: ("BAD_REQUEST", "Invalid Request", "Check your inputs and try again.", False),
        401: ("UNAUTHORIZED", "Authentication Required", "Provide valid credentials or cookies in Settings.", False),
        403: ("FORBIDDEN", "Access Restricted", "This action is restricted to local desktop loopback access.", False),
        404: ("NOT_FOUND", "Resource Not Found", "Reload the project or choose the file again.", False),
        409: ("CONFLICT", "Action Already In Progress", "Wait for the current operation to finish, then retry.", True),
        413: ("PAYLOAD_TOO_LARGE", "File Too Large", "Choose a smaller file or verify the declared file size.", False),
        422: ("VALIDATION_ERROR", "Invalid Input", "Review the highlighted fields and try again.", False),
        429: ("RATE_LIMITED", "Rate Limited", "Wait briefly and retry.", True),
        507: ("INSUFFICIENT_DISK_SPACE", "Low Disk Space", "Free up disk space and retry.", False),
    }
    error_code, title, recovery, retryable = code_map.get(
        status_code,
        ("INTERNAL_ERROR", "Server Error", "Retry the action or check server logs.", status_code >= 500),
    )
    return format_error_payload(
        error_code=error_code,
        title=title,
        message=text,
        recovery_action=recovery,
        retryable=retryable,
    )


def classify_exception(exc: BaseException, *, context: str = "") -> AppError:
    """Map real runtime failures into safe, actionable AppError objects."""
    if isinstance(exc, AppError):
        return exc

    name = type(exc).__name__
    low = str(exc).lower()

    if isinstance(exc, FileNotFoundError):
        if "source video" in low or "original path" in low:
            return AppError(
                "SOURCE_FILE_MISSING",
                "Source Video Not Found",
                "Source video file not found at its original path. Please restore or re-import it.",
                "Restore the original file at its location or pick it again in Local Video (PC).",
                retryable=False,
                status_code=404,
            )
        return AppError(
            "RESOURCE_MISSING",
            "Required File Missing",
            "A required file or media tool could not be found.",
            "Verify FFmpeg/FFprobe setup or re-run the analysis.",
            retryable=False,
            status_code=404,
        )

    if "database is locked" in low or "operationalerror" in name.lower():
        return AppError(
            "DATABASE_BUSY",
            "Database Busy",
            "The local project database is briefly locked by another operation.",
            "Wait a moment and retry your request.",
            retryable=True,
            status_code=503,
        )

    if "no space left" in low or "enospc" in low or "disk full" in low:
        return AppError(
            "INSUFFICIENT_DISK_SPACE",
            "Insufficient Disk Space",
            "Not enough free disk space to complete this operation.",
            "Free up space on your drive (remove old cache/exports) and retry.",
            retryable=False,
            status_code=507,
        )

    if any(k in low for k in ("sign in to confirm", "not a bot", "cookies", "login required")):
        return AppError(
            "YOUTUBE_AUTH_REQUIRED",
            "YouTube Sign-In Required",
            "YouTube requested account verification to access this video.",
            "Open Settings -> YouTube Cookies and import cookies.txt (or use Local Video mode).",
            retryable=False,
            status_code=401,
        )

    if "age" in low and ("restrict" in low or "confirm" in low):
        return AppError(
            "YOUTUBE_AGE_RESTRICTED",
            "Age-Restricted Video",
            "This YouTube video is age-restricted and requires signed-in cookies.",
            "Import your YouTube cookies in Settings or upload the video locally.",
            retryable=False,
            status_code=401,
        )

    if "private video" in low or "members-only" in low or "join this channel" in low:
        return AppError(
            "YOUTUBE_PRIVATE_OR_MEMBERS",
            "Restricted YouTube Video",
            "This video is private or restricted to channel members.",
            "Use a public YouTube URL or import a local recording.",
            retryable=False,
            status_code=403,
        )

    if "not available in your country" in low or "geo" in low and "block" in low:
        return AppError(
            "YOUTUBE_GEO_BLOCKED",
            "Region-Blocked Video",
            "This video is not available in your region.",
            "Try another video or import the file locally.",
            retryable=False,
            status_code=403,
        )

    if "live event" in low or "premieres in" in low or "is live" in low and "youtube" in context.lower():
        return AppError(
            "YOUTUBE_LIVE_STREAM",
            "Live Stream Not Supported",
            "Active live streams or upcoming premieres cannot be analyzed yet.",
            "Wait until the broadcast ends and finishes processing on YouTube.",
            retryable=True,
            status_code=400,
        )

    if "429" in low or "rate limit" in low or "quota" in low:
        is_gemini = "gemini" in low or "gemini" in context.lower()
        return AppError(
            "AI_RATE_LIMITED" if is_gemini else "RATE_LIMITED",
            "API Rate Limit Reached" if is_gemini else "Too Many Requests",
            "The external service temporarily rate-limited requests.",
            "Wait a few seconds and retry, or use Manual Gemini Web Mode.",
            retryable=True,
            status_code=429,
        )

    if "out of memory" in low or "cuda error" in low or "nvenc_err_out_of_memory" in low:
        return AppError(
            "GPU_OOM",
            "GPU Memory Pressure",
            "GPU memory was exhausted during processing.",
            "Close other GPU-heavy apps and retry (CPU fallback activates automatically where supported).",
            retryable=True,
            status_code=503,
        )

    if "timeout" in low or "timed out" in low:
        return AppError(
            "OPERATION_TIMEOUT",
            "Operation Timed Out",
            "The task exceeded its safety timeout and was stopped cleanly.",
            "Retry with a shorter clip or check system load.",
            retryable=True,
            status_code=504,
        )

    if any(k in low for k in ("moov atom", "invalid data found", "error while decoding", "ffprobe could not", "ffmpeg could not", "ffmpeg exited with code")):
        return AppError(
            "MEDIA_DECODE_ERROR",
            "Media Processing Failed",
            "FFmpeg could not read or encode this media file.",
            "Verify the file plays cleanly and is not truncated or corrupted, then retry.",
            retryable=False,
            status_code=400,
        )

    if isinstance(exc, ValueError):
        return AppError(
            "INVALID_INPUT",
            "Invalid Request",
            str(exc) or "Invalid input provided.",
            "Verify the file or parameters and try again.",
            retryable=False,
            status_code=400,
        )

    return AppError(
        "INTERNAL_ERROR",
        "Unexpected Error",
        f"{context + ' ' if context else ''}failed internally. Check server logs or try again.".strip(),
        "Retry the operation. If it repeats, inspect server logs.",
        retryable=True,
        status_code=500,
    )
