# ViceClip Studio v2.0.0 — Universal Hardware-Adaptive Release

ViceClip Studio v2.0.0 graduates the studio to a cross-platform (Windows, macOS, and Linux/Docker) AI Shorts workstation supporting both YouTube URLs and local PC/Mac video files with automatic hardware tier tuning, broadcast-ready output QA, and accessible single-port packaging.

## Downloads & SHA-256 Checksums

| Artifact | Size | SHA-256 |
| :--- | ---: | :--- |
| `ViceClipStudio.exe` | 1,068,544 bytes (1.02 MB) | `2e266e9f7c899453e67010149a678e3f3e6bbf03e37e7a097030fcaa70a1982c` |
| `ViceClip-Studio-Portable.zip` | 991,171 bytes (0.95 MB) | `3e4b27b7d0863a964cfa9ee60dc689010dfabf245c8b01524f39129fc615f902` |

Verify on Windows PowerShell:

```powershell
Get-FileHash .\ViceClipStudio.exe -Algorithm SHA256
Get-FileHash .\ViceClip-Studio-Portable.zip -Algorithm SHA256
```

## What's New in v2.0.0

### Local Video Integration (Zero-Copy + Chunked Upload)
- **Zero-Copy Reference Mode** via loopback-only native Windows File Explorer (`OpenFileDialog`) and macOS Finder (`osascript`) pickers — `0` bytes copied, with originals protected from mutation or deletion during renders, rollbacks, cleanup, and cache removal.
- **Resumable 8 MB Chunked Upload** (`init` / `PUT chunk` / `complete` / `DELETE`) supporting `.mp4`, `.mkv`, `.mov`, `.webm`, `.avi`, `.flv`, `.ts`, and `.m4v`.
- **Creator-Grade Normalization:** OBS/ShadowPlay multi-track audio inspection & downmix (`auto_mix` normalized `amix` + limiter, or single track index), VFR → CFR lock, 10-bit HDR → 8-bit SDR `bt709` tonemapping, display-rotation matrix normalization, and silent-track fallback.
- **Content Presets & Context Hint:** `auto`, `gaming`, `podcast`, `vlog`, and `tutorial` presets plus optional focus hints fed into Viral Brain and heuristic fallback.

### Universal Hardware-Adaptive Engine (Windows, macOS, Linux/Docker)
- **Cross-Platform Profiler (`hardware_profile.py`):** Discovers OS, CPU architecture, physical/logical cores, RAM (with zero-dependency OS fallbacks), GPU vendor/VRAM, and runs parallel cached 1-frame `lavfi` FFmpeg encoder probes at startup.
- **Verified H.264 Encoder Ladder (`video_encoder.py`):** Auto-selects and falls back smoothly down `h264_nvenc` / `h264_videotoolbox` / `h264_qsv` / `h264_amf` / `h264_vaapi` → `libx264` with non-blocking SSE notices.
- **4-Tier Auto-Tuning (`Tier S / A / B / C`) + `Performance Mode`:** Persisted override (`Auto`, `Quality`, `Balanced`, `Eco`) inside Settings.
- **Apple Silicon Correctness:** `faster-whisper` never receives `device="mps"` (runs `cpu int8` or optional `mlx-whisper` when installed); Demucs uses MPS with `PYTORCH_ENABLE_MPS_FALLBACK=1`.
- **First-Class macOS Launchers:** Added `setup_macos.sh`, `start_macos.command`, and `scripts/build_macos_app.sh` alongside smart VRAM-aware PyTorch selection in `setup.ps1`.

### Broadcast Output Quality Gate & Polish
- **Programmatic Media QA (`backend/tests/test_output_quality_gate.py`):** Verifies `1080×1920`, `SAR 1:1`, `DAR 9:16`, `h264`, `yuv420p`, `bt709` color metadata, CFR, `+faststart` (`moov`-before-`mdat`), stereo `48 kHz` AAC, `-14.0 LUFS` loudness / `<= -0.5 dBTP` true peak, silent-video parity, monotonic/escaped/safe-margin `.ass` captions, non-black `cover.png`, Dual-Hook A/B outputs, and zero leftover `.tmp` files.
- **Unified VRAM Reporting:** NVML-first canonical VRAM MB reporting across `/api/status`, Header Hardware Engine popover, and Settings modal (resolves `6143` vs `6144 MB` mismatch).
- **Accessible Modal Focus Management:** Shared zero-dependency `useDialogFocusTrap` hook (initial focus, Tab/Shift+Tab cycling, `Escape` close, trigger focus restoration) wired across all 8 modals and drawers.
- **Security & Stability Hardening:** Allowlisted `GET/HEAD /cache/{video_id}/{filename}`, canonical `errors.py` envelope, `SecretRedactingFilter` + `repr=False`, loopback-only proxy-header rejection, SQLite `WAL` + `busy_timeout=5000` + idempotent migrations + indexes, Win32 Job Object launcher cleanup, and unified `2.0.0` versioning across backend, Windows launcher, and macOS bundle metadata.

## Verification Summary (Pre-Tag)
- Backend Python bytecode (`compileall`), Ruff (`E9,F63,F7,F82`), and URL parser (`13/13`): **PASS**
- Backend pytest (`backend/tests`): **73 passed, 0 failed, 0 skipped** (including HDR/BT.709 Output Quality Gate & ISO BMFF 90°/-90° rotated-video suite)
- Frontend TypeScript (`tsc --noEmit`), Vitest (**4/4 files, 9/9 tests**), standard Vercel build, and `NEXT_EXPORT=1` static build: **PASS**
- Scripts & Launcher: `bash -n` on macOS scripts, PowerShell AST parse (`setup.ps1`, `build_windows_exe.ps1`), Windows EXE build + `--version` (`v2.0.0`) + `--extract-only` (`176` files): **PASS**
- Security & Encoding: UTF-8 no-BOM check (`23/23` touched files), Semgrep (`0` findings), Gitleaks (`27` commits, `0` leaks): **PASS**

## Quickstart
- **Windows:** Download `ViceClipStudio.exe` (single self-extracting launcher, requires zero manual setup) or `ViceClip-Studio-Portable.zip`.
- **macOS (Apple Silicon / Intel):** Clone repo, run `chmod +x setup_macos.sh start_macos.command && ./setup_macos.sh`, then launch `start_macos.command`.
- **Web Frontend (Vercel):** Deploy `frontend/` directly and point to your local or cloud worker URL.

Full changelog: see `CHANGELOG.md`.
