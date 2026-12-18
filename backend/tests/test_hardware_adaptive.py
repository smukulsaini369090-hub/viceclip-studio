"""
CPU-only, CI-safe test suite verifying ViceClip Studio's cross-platform
hardware-adaptive engine across 8 distinct Windows / macOS machine profiles,
encoder flag correctness, runtime fallback ladder, AppleScript Finder picker,
performance mode overrides, and API schema contracts.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from app.core.hardware_profile import (
    compute_hardware_profile,
    get_picker_label_for_os,
)
from app.core.video_encoder import (
    build_encoder_args,
    build_encoder_filter_suffix,
    build_encoder_ladder,
    build_vaapi_pre_input_args,
)
from app.services.local_extractor import (
    _build_macos_finder_command,
    _open_macos_file_dialog_sync,
)


# ═══════════════════════════════════════════════════════════════════════════════
# 1. EIGHT REAL-WORLD HARDWARE PROFILES MATRIX
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.parametrize(
    ("name", "raw", "exp_tier", "exp_enc", "exp_w_dev", "exp_w_models", "exp_shield"),
    [
        (
            "Windows RTX 4080 16GB",
            {
                "os_name": "windows",
                "platform_raw": "win32",
                "arch": "amd64",
                "physical_cores": 12,
                "logical_cores": 24,
                "ram_total_gb": 32.0,
                "ram_available_gb": 22.0,
                "gpu_vendor": "nvidia",
                "gpu_name": "NVIDIA GeForce RTX 4080",
                "vram_total_mb": 16384,
                "vram_free_mb": 14800,
                "cuda_available": True,
                "mps_available": False,
                "mlx_whisper_available": False,
                "apple_silicon": False,
                "verified_encoders": ["h264_nvenc", "libx264"],
            },
            "tier_s",
            "h264_nvenc",
            "cuda",
            {"large-v3-turbo", "medium"},
            "demucs_cuda",
        ),
        (
            "Windows RTX 3050 6GB",
            {
                "os_name": "windows",
                "platform_raw": "win32",
                "arch": "amd64",
                "physical_cores": 6,
                "logical_cores": 12,
                "ram_total_gb": 16.0,
                "ram_available_gb": 9.5,
                "gpu_vendor": "nvidia",
                "gpu_name": "NVIDIA GeForce RTX 3050 6GB Laptop GPU",
                "vram_total_mb": 6144,
                "vram_free_mb": 5400,
                "cuda_available": True,
                "mps_available": False,
                "mlx_whisper_available": False,
                "apple_silicon": False,
                "verified_encoders": ["h264_nvenc", "libx264"],
            },
            "tier_a",
            "h264_nvenc",
            "cuda",
            {"medium"},
            "demucs_cuda",
        ),
        (
            "Windows GTX 1650 / RTX 3050 4GB",
            {
                "os_name": "windows",
                "platform_raw": "win32",
                "arch": "amd64",
                "physical_cores": 4,
                "logical_cores": 8,
                "ram_total_gb": 16.0,
                "ram_available_gb": 8.0,
                "gpu_vendor": "nvidia",
                "gpu_name": "NVIDIA GeForce GTX 1650",
                "vram_total_mb": 4096,
                "vram_free_mb": 3400,
                "cuda_available": True,
                "mps_available": False,
                "mlx_whisper_available": False,
                "apple_silicon": False,
                "verified_encoders": ["h264_nvenc", "libx264"],
            },
            "tier_b",
            "h264_nvenc",
            "cuda",
            {"small"},
            "lightweight_ffmpeg",
        ),
        (
            "Windows AMD Radeon RX 550 2GB / iGPU",
            {
                "os_name": "windows",
                "platform_raw": "win32",
                "arch": "amd64",
                "physical_cores": 6,
                "logical_cores": 12,
                "ram_total_gb": 16.0,
                "ram_available_gb": 9.0,
                "gpu_vendor": "amd",
                "gpu_name": "AMD Radeon RX 550",
                "vram_total_mb": 2048,
                "vram_free_mb": 1600,
                "cuda_available": False,
                "mps_available": False,
                "mlx_whisper_available": False,
                "apple_silicon": False,
                "verified_encoders": ["h264_amf", "libx264"],
            },
            "tier_b",
            "h264_amf",
            "cpu",
            {"small"},
            "lightweight_ffmpeg",
        ),
        (
            "Windows Intel Iris Xe Laptop",
            {
                "os_name": "windows",
                "platform_raw": "win32",
                "arch": "amd64",
                "physical_cores": 4,
                "logical_cores": 8,
                "ram_total_gb": 16.0,
                "ram_available_gb": 10.0,
                "gpu_vendor": "intel",
                "gpu_name": "Intel(R) Iris(R) Xe Graphics",
                "vram_total_mb": 0,
                "vram_free_mb": 0,
                "cuda_available": False,
                "mps_available": False,
                "mlx_whisper_available": False,
                "apple_silicon": False,
                "verified_encoders": ["h264_qsv", "libx264"],
            },
            "tier_b",
            "h264_qsv",
            "cpu",
            {"small"},
            "lightweight_ffmpeg",
        ),
        (
            "Apple MacBook M3 Pro 18GB",
            {
                "os_name": "macos",
                "platform_raw": "darwin",
                "arch": "arm64",
                "physical_cores": 11,
                "logical_cores": 11,
                "ram_total_gb": 18.0,
                "ram_available_gb": 11.0,
                "gpu_vendor": "apple",
                "gpu_name": "Apple M3 Pro",
                "vram_total_mb": 0,
                "vram_free_mb": 0,
                "cuda_available": False,
                "mps_available": True,
                "mlx_whisper_available": False,
                "apple_silicon": True,
                "verified_encoders": ["h264_videotoolbox", "libx264"],
            },
            "tier_s",
            "h264_videotoolbox",
            "cpu",  # NEVER 'mps' for faster-whisper!
            {"medium"},
            "demucs_mps",
        ),
        (
            "Apple MacBook Air M1 8GB",
            {
                "os_name": "macos",
                "platform_raw": "darwin",
                "arch": "arm64",
                "physical_cores": 8,
                "logical_cores": 8,
                "ram_total_gb": 8.0,
                "ram_available_gb": 4.2,
                "gpu_vendor": "apple",
                "gpu_name": "Apple M1",
                "vram_total_mb": 0,
                "vram_free_mb": 0,
                "cuda_available": False,
                "mps_available": True,
                "mlx_whisper_available": False,
                "apple_silicon": True,
                "verified_encoders": ["h264_videotoolbox", "libx264"],
            },
            "tier_a",
            "h264_videotoolbox",
            "cpu",  # NEVER 'mps' for faster-whisper!
            {"small"},
            "lightweight_ffmpeg",
        ),
        (
            "Low-spec 8GB RAM Dual-Core CPU-Only",
            {
                "os_name": "windows",
                "platform_raw": "win32",
                "arch": "amd64",
                "physical_cores": 2,
                "logical_cores": 4,
                "ram_total_gb": 8.0,
                "ram_available_gb": 3.5,
                "gpu_vendor": "cpu",
                "gpu_name": "CPU Only",
                "vram_total_mb": 0,
                "vram_free_mb": 0,
                "cuda_available": False,
                "mps_available": False,
                "mlx_whisper_available": False,
                "apple_silicon": False,
                "verified_encoders": ["libx264"],
            },
            "tier_c",
            "libx264",
            "cpu",
            {"base", "small"},
            "lightweight_ffmpeg",
        ),
    ],
)
def test_eight_hardware_profiles_matrix(
    name: str,
    raw: dict,
    exp_tier: str,
    exp_enc: str,
    exp_w_dev: str,
    exp_w_models: set[str],
    exp_shield: str,
) -> None:
    profile = compute_hardware_profile(raw, performance_mode="auto")

    assert profile.tier == exp_tier, f"{name}: got {profile.tier}"
    assert profile.primary_encoder == exp_enc
    assert profile.verified_encoders[-1] == "libx264"
    assert profile.whisper_device == exp_w_dev
    assert profile.whisper_device != "mps"  # Hard invariant for faster-whisper
    assert profile.whisper_model_size in exp_w_models
    assert profile.audio_shield_mode == exp_shield
    if profile.whisper_device == "cpu":
        assert profile.whisper_compute_type == "int8"
    if raw["os_name"] == "macos":
        assert "Finder" in profile.picker_label
    else:
        assert "File Explorer" in profile.picker_label
    if exp_tier == "tier_c":
        assert profile.safe_cpu_threads < raw["logical_cores"]
        assert profile.smart_30fps_cap is True


def test_apple_silicon_mlx_whisper_selected_when_installed() -> None:
    raw = {
        "os_name": "macos",
        "platform_raw": "darwin",
        "arch": "arm64",
        "physical_cores": 10,
        "logical_cores": 10,
        "ram_total_gb": 16.0,
        "ram_available_gb": 10.0,
        "gpu_vendor": "apple",
        "gpu_name": "Apple M3",
        "cuda_available": False,
        "mps_available": True,
        "mlx_whisper_available": True,
        "apple_silicon": True,
        "verified_encoders": ["h264_videotoolbox", "libx264"],
    }
    p = compute_hardware_profile(raw, performance_mode="auto")
    assert p.tier == "tier_s"
    assert p.whisper_backend == "mlx-whisper"
    assert p.whisper_device != "mps"


# ═══════════════════════════════════════════════════════════════════════════════
# 2. PERFORMANCE MODE OVERRIDES
# ═══════════════════════════════════════════════════════════════════════════════


def test_performance_mode_overrides_respect_safety_ceilings() -> None:
    rtx3050 = {
        "os_name": "windows",
        "platform_raw": "win32",
        "arch": "amd64",
        "physical_cores": 6,
        "logical_cores": 12,
        "ram_total_gb": 16.0,
        "ram_available_gb": 10.0,
        "gpu_vendor": "nvidia",
        "gpu_name": "NVIDIA GeForce RTX 3050 6GB Laptop GPU",
        "vram_total_mb": 6144,
        "vram_free_mb": 5200,
        "cuda_available": True,
        "verified_encoders": ["h264_nvenc", "libx264"],
    }
    auto_p = compute_hardware_profile(rtx3050, performance_mode="auto")
    qual_p = compute_hardware_profile(rtx3050, performance_mode="quality")
    bal_p = compute_hardware_profile(rtx3050, performance_mode="balanced")
    eco_p = compute_hardware_profile(rtx3050, performance_mode="eco")

    assert auto_p.whisper_model_size == "medium"
    assert qual_p.whisper_beam_size >= auto_p.whisper_beam_size
    assert bal_p.performance_mode == "balanced"
    assert eco_p.audio_shield_mode == "lightweight_ffmpeg"
    assert eco_p.smart_30fps_cap is True
    assert eco_p.safe_cpu_threads <= auto_p.safe_cpu_threads
    assert eco_p.max_fps == 30

    # Apple M1 8GB in quality mode must still never pass device="mps" to faster-whisper
    m1 = {
        "os_name": "macos",
        "platform_raw": "darwin",
        "arch": "arm64",
        "physical_cores": 8,
        "logical_cores": 8,
        "ram_total_gb": 8.0,
        "gpu_vendor": "apple",
        "gpu_name": "Apple M1",
        "mps_available": True,
        "apple_silicon": True,
        "verified_encoders": ["h264_videotoolbox", "libx264"],
    }
    m1_q = compute_hardware_profile(m1, performance_mode="quality")
    assert m1_q.whisper_device == "cpu"
    assert m1_q.whisper_model_size == "medium"


# ═══════════════════════════════════════════════════════════════════════════════
# 3. ENCODER FLAGS & RUNTIME FALLBACK LADDER
# ═══════════════════════════════════════════════════════════════════════════════


def test_per_encoder_flag_builders() -> None:
    vt = build_encoder_args("h264_videotoolbox", 60, performance_mode="auto")
    assert "-c:v" in vt and "h264_videotoolbox" in vt
    assert "-crf" not in vt and "-cq" not in vt
    assert "-allow_sw" in vt and "-realtime" in vt
    assert "-b:v" in vt and "-maxrate" in vt and "-bufsize" in vt

    qsv = build_encoder_args("h264_qsv", 60, performance_mode="auto")
    assert "h264_qsv" in qsv and "nv12" in qsv
    assert "-global_quality" in qsv
    assert "-look_ahead" not in qsv
    assert build_encoder_filter_suffix("h264_qsv") == "format=nv12"

    amf = build_encoder_args("h264_amf", 60, performance_mode="eco")
    assert "h264_amf" in amf and "speed" in amf and "cqp" in amf

    vaapi = build_encoder_args("h264_vaapi", 30)
    assert "h264_vaapi" in vaapi
    assert build_vaapi_pre_input_args("h264_vaapi", "/dev/dri/renderD128") == [
        "-vaapi_device",
        "/dev/dri/renderD128",
    ]
    assert build_encoder_filter_suffix("h264_vaapi") == "format=nv12,hwupload"

    x264 = build_encoder_args("libx264", 30, safe_cpu_threads=3)
    assert "libx264" in x264 and "veryfast" in x264
    assert "-threads" in x264 and "3" in x264

    assert build_encoder_ladder("h264_qsv", ["h264_qsv", "h264_amf", "libx264"]) == [
        "h264_qsv",
        "h264_amf",
        "libx264",
    ]
    assert build_encoder_ladder("h264_videotoolbox", []) == ["h264_videotoolbox", "libx264"]


@pytest.mark.parametrize(
    "failing_encoder",
    ["h264_nvenc", "h264_qsv", "h264_amf", "h264_videotoolbox"],
)
def test_runtime_encoder_fallback_to_libx264_produces_valid_1080x1920_mp4(
    failing_encoder: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core import nvenc_renderer

    vid = tmp_path / "in.mp4"
    aud = tmp_path / "in.m4a"
    ass = tmp_path / "sub.ass"
    out_mp4 = tmp_path / "out.mp4"

    ffmpeg_bin = shutil.which("ffmpeg")
    ffprobe_bin = shutil.which("ffprobe")
    if ffmpeg_bin and ffprobe_bin:
        # Generate tiny real synthetic input so fallback produces a genuine decodable 1080x1920 MP4
        subprocess.run(
            [
                ffmpeg_bin, "-y", "-loglevel", "error",
                "-f", "lavfi", "-i", "color=c=navy:s=640x360:d=0.6:r=30",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                str(vid),
            ],
            check=True,
        )
        subprocess.run(
            [
                ffmpeg_bin, "-y", "-loglevel", "error",
                "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                "-t", "0.6", "-c:a", "aac",
                str(aud),
            ],
            check=True,
        )
        ass.write_text(
            "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n"
            "[V4+ Styles]\nFormat: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding\n"
            "Style: Default,Arial,48,&H00FFFFFF,&H0000FFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,2,0,2,40,40,120,1\n"
            "[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n"
            "Dialogue: 0,0:00:00.00,0:00:00.50,Default,,0,0,0,,Test\n",
            encoding="utf-8",
        )
        monkeypatch.setattr(
            "app.config.ViceClipSettings.verified_encoders",
            property(lambda self: [failing_encoder, "libx264"]),
        )
        real_run = nvenc_renderer._run_cmd
        attempts: list[str] = []

        def fake_fail_hw(cmd: list[str], timeout: int = 300):
            # Track encode attempts only (skip internal 0.5s ffprobe/ffmpeg verify pass)
            if "-c:v" in cmd:
                if failing_encoder in cmd:
                    attempts.append(failing_encoder)
                    return subprocess.CompletedProcess(
                        args=cmd,
                        returncode=1,
                        stdout="",
                        stderr=f"{failing_encoder} device initialization failed",
                    )
                if "libx264" in cmd:
                    attempts.append("libx264")
            return real_run(cmd, timeout=timeout)

        monkeypatch.setattr(nvenc_renderer, "_run_cmd", fake_fail_hw)
        out_path, enc_used = nvenc_renderer.render_short_sync(
            input_video_path=str(vid),
            input_audio_path=str(aud),
            ass_subtitles_path=str(ass),
            output_mp4_path=str(out_mp4),
            framing_filter_str="[v_trimmed]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1[framed_v]",
            relative_start_sec=0.0,
            clip_duration_sec=0.5,
            encoder_name=failing_encoder,
            target_fps=30,
            enable_retention_bar=False,
        )
        assert enc_used == "libx264"
        assert attempts == [failing_encoder, "libx264"]
        assert Path(out_path).is_file()

        probe = subprocess.run(
            [ffprobe_bin, "-v", "error", "-print_format", "json", "-show_streams", out_path],
            capture_output=True,
            text=True,
            check=True,
        )
        streams = json.loads(probe.stdout)["streams"]
        v_stream = next(s for s in streams if s["codec_type"] == "video")
        assert int(v_stream["width"]) == 1080
        assert int(v_stream["height"]) == 1920
    else:
        for p in (vid, aud, ass):
            p.write_bytes(b"stub")

        def fake_stub_run(cmd: list[str], timeout: int = 300):
            if failing_encoder in cmd:
                return subprocess.CompletedProcess(args=cmd, returncode=1, stdout="", stderr="hw encoder failed")
            Path(cmd[-1]).write_bytes(b"ftypmp42mockdata")
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

        monkeypatch.setattr(nvenc_renderer, "_run_cmd", fake_stub_run)
        monkeypatch.setattr(nvenc_renderer, "_verify_mp4_decodable", lambda p, ff: p.is_file())
        out_path, enc_used = nvenc_renderer.render_short_sync(
            input_video_path=str(vid),
            input_audio_path=str(aud),
            ass_subtitles_path=str(ass),
            output_mp4_path=str(out_mp4),
            framing_filter_str="[v_trimmed]scale=1080:1920[framed_v]",
            relative_start_sec=0.0,
            clip_duration_sec=1.0,
            encoder_name=failing_encoder,
            target_fps=30,
        )
        assert enc_used == "libx264"
        assert Path(out_path).is_file()


# ═══════════════════════════════════════════════════════════════════════════════
# 4. macOS APPLESCRIPT PICKER & LOOPBACK 403 SECURITY
# ═══════════════════════════════════════════════════════════════════════════════


def test_macos_finder_picker_command_cancel_and_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    cmd = _build_macos_finder_command()
    assert "osascript" in cmd[0]
    assert cmd[1] == "-e"
    assert "choose file" in cmd[2]
    assert "POSIX path" in cmd[2]
    assert '"mp4"' in cmd[2] and '"mov"' in cmd[2]

    monkeypatch.setattr("app.services.local_extractor.sys.platform", "darwin")

    # Simulate user cancel (-128)
    monkeypatch.setattr(
        "app.services.local_extractor.run_subprocess_safe",
        lambda *a, **kw: subprocess.CompletedProcess(args=cmd, returncode=1, stdout="", stderr="execution error: User canceled. (-128)"),
    )
    assert _open_macos_file_dialog_sync() is None

    # Simulate valid selection
    monkeypatch.setattr(
        "app.services.local_extractor.run_subprocess_safe",
        lambda *a, **kw: subprocess.CompletedProcess(args=cmd, returncode=0, stdout="/Users/alex/Movies/clip.mp4\n", stderr=""),
    )
    assert _open_macos_file_dialog_sync() == "/Users/alex/Movies/clip.mp4"


def test_picker_label_and_loopback_403_security() -> None:
    from app.main import app
    from fastapi.testclient import TestClient

    assert "Finder" in get_picker_label_for_os("macos")
    assert "File Explorer" in get_picker_label_for_os("windows")

    client = TestClient(app)
    resp_proxy = client.post("/api/ingest/local/pick", headers={"X-Forwarded-For": "203.0.113.10"})
    assert resp_proxy.status_code == 403

    resp_real = client.post("/api/ingest/local/pick", headers={"X-Real-IP": "198.51.100.5"})
    assert resp_real.status_code == 403


# ═══════════════════════════════════════════════════════════════════════════════
# 5. API SCHEMA CONTRACTS (/api/status, /api/capabilities, /api/settings)
# ═══════════════════════════════════════════════════════════════════════════════


def test_status_capabilities_and_performance_mode_api_contracts() -> None:
    from app.config import get_settings
    from app.main import app
    from fastapi.testclient import TestClient

    cfg = get_settings()
    prev_mode = cfg.performance_mode
    client = TestClient(app)

    try:
        st_resp = client.get("/api/status")
        assert st_resp.status_code == 200
        st = st_resp.json()
        assert "encoder" in st
        assert "verified_encoders" in st and "libx264" in st["verified_encoders"]
        assert st["performance_mode"] in ("auto", "quality", "balanced", "eco")
        assert st["performance_tier"] in ("tier_s", "tier_a", "tier_b", "tier_c")
        hp = st["hardware_profile"]
        assert isinstance(hp, dict)
        assert hp["whisper_device"] in ("cuda", "cpu")
        assert "badge_label" in hp and "tier_reason" in hp

        cap_resp = client.get("/api/capabilities")
        assert cap_resp.status_code == 200
        cap = cap_resp.json()
        assert cap["primary_encoder"] == st["encoder"]
        assert cap["verified_encoders"] == st["verified_encoders"]
        assert cap["os_name"] in ("windows", "macos", "linux")
        assert isinstance(cap["picker_label"], str) and cap["picker_label"]

        # Invalid performance_mode rejected with 422
        bad = client.post("/api/settings", json={"performance_mode": "turbo_nuclear"})
        assert bad.status_code == 422

        # Valid performance_mode round-trip updates /api/status immediately
        ok = client.post("/api/settings", json={"performance_mode": "eco"})
        assert ok.status_code == 200
        st_eco = client.get("/api/status").json()
        assert st_eco["performance_mode"] == "eco"
        assert st_eco["hardware_profile"]["performance_mode"] == "eco"
    finally:
        cfg.performance_mode = prev_mode
        cfg.refresh_hardware_profile(force_probe=False)
        cfg.save_persisted_ytdlp_auth()
