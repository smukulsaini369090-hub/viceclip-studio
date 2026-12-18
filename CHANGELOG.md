# Changelog

All notable changes to ViceClip Studio are documented in this file.

## [2.0.0] — 2026-12-18

### Added
- **Local Video Integration (PC & Mac):**
  - Zero-Copy Reference Mode via loopback-only native Windows File Explorer (`OpenFileDialog`) and macOS Finder (`osascript`, `-128` cancel handling) pickers with `0` bytes copied and strict non-destructive original protection.
  - Resumable 8 MB chunked streaming upload (`init` / `PUT chunk` / `complete` / `DELETE`) supporting `.mp4`, `.mkv`, `.mov`, `.webm`, `.avi`, `.flv`, `.ts`, and `.m4v`.
  - OBS/ShadowPlay multi-track audio inspection & downmix (`auto_mix` normalized `amix` + limiter, or single track index), VFR → CFR lock, 10-bit HDR → 8-bit SDR `bt709`, rotation metadata normalization, and silent/no-audio fallback.
  - Content presets (`auto`, `gaming`, `podcast`, `vlog`, `tutorial`) and optional AI focus hint wired into Pass 2 Viral Brain & heuristic fallback.
- **Universal Hardware-Adaptive Engine (Windows, macOS, Linux/Docker):**
  - `backend/app/core/hardware_profile.py`: Cross-platform OS/arch/core/RAM/GPU discovery with zero-dependency OS fallbacks and parallel cached 1-frame `lavfi` FFmpeg encoder probes.
  - `backend/app/core/video_encoder.py`: Unified H.264 flag builders and runtime fallback ladder across `h264_nvenc`, `h264_videotoolbox`, `h264_qsv`, `h264_amf`, `h264_vaapi`, and `libx264` with non-blocking SSE switch notices.
  - Deterministic 4-Tier auto-tuning (`Tier S / A / B / C`) + persisted `Performance Mode` override (`Auto`, `Quality`, `Balanced`, `Eco`).
  - Apple Silicon accuracy: `faster-whisper` never receives `device="mps"`; uses `cpu int8` (or optional `mlx-whisper` when installed) while Demucs uses MPS with `PYTORCH_ENABLE_MPS_FALLBACK=1`.
  - First-class macOS packaging: `setup_macos.sh`, `start_macos.command`, `scripts/build_macos_app.sh`, and smart VRAM-aware PyTorch selection in `setup.ps1`.
- **UI Hardware & Accessibility Upgrades:**
  - Live Hardware Engine pill & specs popover in `Header.tsx`, `Performance Mode` selector in `SettingsModal.tsx`, OS-aware picker button copy in `LocalVideoPanel.tsx`, and Windows/macOS launch guidance in `OverviewLanding.tsx`.
  - Shared zero-dependency `frontend/src/hooks/useDialogFocusTrap.ts` wired across `SettingsModal`, `RetentionVaultModal`, `BatchQueueModal`, `KeyboardShortcutsModal`, `ShortPreviewModal`, `SmartCacheSidebar`, `UploadKitDrawer`, and the Manual Gemini modal.
- **Programmatic Media Output Quality Gate:**
  - `backend/tests/test_output_quality_gate.py` verifies `1080×1920`, `SAR 1:1`, `DAR 9:16`, `h264`, `yuv420p`, `bt709`, CFR, `+faststart` (`moov`-before-`mdat`), stereo `48 kHz` AAC, `-14 LUFS` loudness & `<= -0.5 dBTP` true peak, silent-video parity, monotonic/escaped/safe-margin `.ass` captions, non-black `cover.png`, Dual-Hook A/B outputs, and zero leftover `.tmp` files.
  - `backend/tests/test_hardware_adaptive.py` simulates 8 distinct Windows/macOS hardware profiles, runtime fallback ladder, macOS AppleScript picker, and API contracts.

### Fixed & Hardened
- Canonical NVML-first VRAM reporting eliminates `6143 MB` vs `6144 MB` discrepancy between `Header.tsx` popover and `SettingsModal.tsx`.
- Fixed rotated vertical video test in `backend/tests/test_chaos_hardening.py` using ISO BMFF `tkhd` 90° / -90° rotation matrix patching + upright slice check (`0` skipped tests).
- Explicit `bt709` color metadata tags stamped across all rendered MP4 encoders in `nvenc_renderer.py`.
- Allowlisted `GET/HEAD /cache/{video_id}/{filename}`, structured `errors.py` envelope, `SecretRedactingFilter`, `repr=False`, loopback-only proxy-header rejection, SQLite `WAL` + `busy_timeout=5000` + idempotent migrations + indexes, Win32 Job Object in `ViceClipLauncher.cs`, and unified `ViceClipStudio.exe` v2.0.0 versioning.
- Expanded `.github/workflows/ci.yml` to run FFmpeg-backed full CPU pytest suite, `bash -n`, Vitest, standard Next.js build, and `NEXT_EXPORT=1` static export check.
