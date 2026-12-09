# ViceClip-Studio Architecture

## Stack & Ports
- **Frontend:** Next.js `14.2`, React `18.3`, Tailwind CSS `3.4` (`frontend/`, port `:3000`, hosted on Vercel or local `next start`).
- **Backend:** FastAPI, Python `3.12` (`backend/`, `127.0.0.1:8000` local or HTTPS Cloud Docker/Modal worker).
- **Database:** Async SQLite (`aiosqlite`, WAL mode) at `cache/viceclip_studio.db` (`Settings.db_path` in `backend/app/config.py`).

## Dual Delivery Modes (Browser-Only Cloud + 1-Click Local PC)
- **Cloud Worker Mode (`backend/Dockerfile`, `deploy/modal_app.py`, `render.yaml`, `docker-compose.yml`):**
  - Parameterized Docker runtime (CUDA 12.4 GPU + CPU fallback) with `ffmpeg`, `nodejs` (`yt-dlp` JS runtime), persistent `/cache` & `/output` volumes, configurable `CORS_ORIGINS`, optional `WORKER_ACCESS_TOKEN` header auth, and serverless GPU scaling via `@modal.asgi_app()`.
  - Runtime frontend worker switching (`frontend/src/lib/workerConfig.ts`, `?worker=` query param, `localStorage`, live SSE reconnect via `sse.ts`, and `SettingsModal` / onboarding connect banner in `page.tsx`).
- **1-Click Local PC Mode & Native Windows `.exe` Installer (`installer/`, `scripts/build_windows_exe.ps1`, `setup.bat`, `setup.ps1`, `start.bat`, `setup.sh`, `start.sh`, `scripts/build_portable.ps1`):**
  - Native .NET 4.x WinForms installer (`ViceClip-Studio-Setup.exe`, compiled with Windows `csc.exe`) embeds both the clean project payload archive (`ViceClipPayload.zip`) and desktop launcher (`ViceClipStudio.exe` / `ViceClipLauncher.exe`) with a custom `.ico` badge (`installer/generate_icon.py`). Installs per-user to `%LocalAppData%\ViceClip-Studio` (zero UAC admin prompt, writable DB/cache/output), registers `HKCU\...\Uninstall\ViceClipStudio`, creates Desktop & Start Menu shortcuts, streams live progress from `setup.ps1`, and auto-launches `ViceClipStudio.exe`.
  - Automated dependency installation via Windows `winget` (Python 3.12 skipping `WindowsApps` aliases, Node.js LTS, Gyan FFmpeg) and macOS/Linux (`brew` / `apt`), automatic NVIDIA CUDA vs CPU PyTorch & Whisper detection (`cuda`/`int8_float16` vs `cpu`/`int8`), production Next.js prebuild, Desktop shortcut, and portable zip / GitHub Release workflow (`.github/workflows/release-installer.yml`).

## 4-Pass Pipeline & Hardware Rules
1. **Pass 1 (Ingest):** `yt-dlp` extraction (`node` JS runtime + preferred `avc1`), concurrent CUDA `faster-whisper` (subword-merged word tokens) + vectorized `librosa`/`scipy` audio & OpenCV visual spikes.
2. **Pass 2 (Viral Brain):** `google-genai` structured output (`gemini_brain.py`) with model failover cascade & multi-modal `heuristic_clips.py` fallback.
3. **Pass 3 & 4 (Autopilot Pro Edit Post-Production Engine — Ordered Pipeline):**
   - **Dead-Air Sync First (`dead_air.py`):** Windowed silence trimming (`<=0.35s` in Autopilot) using click-free `acrossfade=d=0.020:c1=tri:c2=tri` audio splicing (no intermediate cut MP4 re-encode), top-3 jump-cut seam extraction, and `KeepInterval` remapping (`remap_segments_to_keep_intervals`, `remap_timestamps_to_keep_intervals`) for captions, audio/visual spikes, climax, and cover timestamps.
   - **Broadcast Audio Mastering, Standalone Music Bed & SFX (`audio_shield.py`, `commentary_engine.py`):** Optional Demucs stems -> optional `edge-tts` commentary (`clip_title`/`video_title`-aware fallback) -> unified 48kHz stereo chain with standalone `enable_music_bed` (`sidechaincompress` ducked synthwave), timed SFX (`whoosh`, `riser`, `bass_hit`, `aevalsrc` jump-cut pops), and 2-pass `-14.0 LUFS / -1.0 dBTP` EBU R128 `loudnorm` (with `-inf` silence fallback guard) + pitch-only `rubberband`.
   - **Corner-Safe Auto-Reframing & Scene-Cut Tracking (`framing_engine.py`):** Pre-trimmed `[v_trimmed]` input before dynamic framing (`SAR 1:1`, `DAR 9:16`), OpenCV corner-webcam exclusion bounds, optical-flow/face pan EMA + deadband smoothing with instant reset on hard scene cuts (`mean(absdiff) > 32`), and `2px #F59E0B` split divider (`split`, `auto`, `pure_916`, `blurred`).
   - **Pattern-Interrupt Micro-Zooms & OLED Impact Pop (`nvenc_renderer.py`, `vision_zoom.py`):** Smooth per-frame `scale(..., eval=frame)` + `crop=1080:1920` rhythmic zoom pulses, `12s`-timeout 5-model Gemini Vision cascade (`detect_easter_egg_coordinates`), subtle OLED contrast/unsharp + `0.12s` impact flashes, `#F59E0B` retention progress bar, and loop-bridge audio fades.
   - **Bilingual Kinetic Subtitles & `[POWER]` Flair (`ass_captions.py`, `caption_linguist.py`):** Single batched Gemini call + offline Devanagari transliterator / Whisper `task="translate"` fallback aligning both captions and hooks/covers (`hinglish` / `english` / `original`), `1-Word Slam` vs `3-Word Opus` pacing (`caption_density`), `\frz` micro-tilt + `126%` burst pop on `[POWER]` tokens, and safe-zone lock (`MarginV=470`).
   - **Atomic NVENC Export & Laplacian Cover (`nvenc_renderer.py`, `pipeline.py`):** Single-pass Dual-Hook `h264_nvenc` (`1080x1920@60fps`, `yuv420p`, `48kHz` stereo AAC, `-map_metadata -1`) encoded via atomic `*_tmp.mp4` -> `ffmpeg` decode integrity check (`_verify_mp4_decodable`) -> `os.replace`, plus 5-frame `cv2.Laplacian` sharpest cover PNG selection and automatic temp cleanup in `finally:`.
- **6 GB VRAM Ceiling:** RTX 3050 sequential GPU lock via `backend/app/core/vram_manager.py` (`GPUStage` + `flush_gpu_memory()`).

## Tradeoffs & Decisions
- **Dynamic Crop/Scale (`eval=frame`) vs `zoompan`:** Chose `scale(..., eval=frame) + crop=1080:1920` because `zoompan` resets PTS and locks single-threaded CPU rendering; `scale+crop` preserves native 60fps PTS and supports continuous face/action pan expressions.
- **2-Pass `loudnorm` vs Single-Pass:** Chose 2-pass EBU R128 measurement + linear normalization (<0.5s overhead on ~30s clip audio) with finite `-90.0 LUFS` guard to hit `-14.0 LUFS / -1.0 dBTP` reliably without pumping artifacts.
- **Pitch-Only `rubberband` (`tempo=1.0`):** Preserves millisecond-exact subtitle sync during Copyright Shield transformation.
- **Static Split vs Dynamic In-Clip Blend (`sendcmd`):** Deferred mid-clip `Split <-> Full 9:16` `sendcmd` switching to preserve single-pass NVENC speed and filtergraph stability.

## Failure Modes & Security
- Path confinement on `/api/render/download/{video_id}/{filename}` via `.resolve().is_relative_to(...)`.
- Offline Devanagari->Hinglish phonetic fallback and local Whisper `task="translate"` fallback when Gemini API is unavailable.
- Automatic `libx264` fallback if `h264_nvenc` fails.

## Verification Gates
- **Frontend Checks:** `frontend\node_modules\.bin\tsc.cmd -p frontend\tsconfig.json --noEmit` & `npm --prefix frontend run build`.
- **Backend Checks:** `.venv\Scripts\python.exe -m compileall -q backend/app backend/scripts`, `test_url_parser.py`, `test_db_hydration.py`, `test_pipeline_optimizations.py`, `smoke_test.py`, `verify_api.py`, live render + `ffprobe` & `loudnorm` verification.
