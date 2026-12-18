import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Header } from "@/components/Header";
import { useDialogFocusTrap } from "@/hooks/useDialogFocusTrap";
import type { SystemStatus } from "@/types";

function DialogHarness() {
  const [open, setOpen] = useState(false);
  const dialogRef = useDialogFocusTrap<HTMLDivElement>(open, () => setOpen(false));
  return (
    <div>
      <button type="button" onClick={() => setOpen(true)}>
        Launch Dialog
      </button>
      {open && (
        <div role="dialog" aria-modal="true" aria-label="Test trap" ref={dialogRef}>
          <button type="button">First Action</button>
          <button type="button">Second Action</button>
          <button type="button" onClick={() => setOpen(false)}>
            Done
          </button>
        </div>
      )}
    </div>
  );
}

describe("useDialogFocusTrap & unified VRAM header", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("moves initial focus inside, cycles Tab/Shift+Tab, closes on Escape, and restores trigger focus", () => {
    render(<DialogHarness />);
    const trigger = screen.getByRole("button", { name: "Launch Dialog" });
    trigger.focus();
    fireEvent.click(trigger);

    const first = screen.getByRole("button", { name: "First Action" });
    const done = screen.getByRole("button", { name: "Done" });
    expect(document.activeElement).toBe(first);

    // Shift+Tab on first element wraps to last element
    fireEvent.keyDown(window, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(done);

    // Tab on last element wraps back to first element
    fireEvent.keyDown(window, { key: "Tab", shiftKey: false });
    expect(document.activeElement).toBe(first);

    // Escape closes dialog and restores focus to trigger
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(document.activeElement).toBe(trigger);
  });

  it("displays canonical vramTotalMb in Header popover even if nested profile differs", async () => {
    const status: SystemStatus = {
      ffmpeg_available: true,
      nvenc_available: true,
      cuda_available: true,
      cuda_device: "NVIDIA GeForce RTX 3050 6GB Laptop GPU",
      vram_total_mb: 6144,
      encoder: "h264_nvenc",
      verified_encoders: ["h264_nvenc", "h264_amf", "libx264"],
      python_version: "3.12.10",
      workspace_dir: "C:\\ViceClip-Studio",
      worker_mode: "local",
      auth_required: false,
      local_picker_available: true,
      os_name: "windows",
      performance_mode: "auto",
      performance_tier: "tier_a",
      hardware_profile: {
        os_name: "windows",
        arch: "amd64",
        cpu_model: "AMD Ryzen 7",
        physical_cores: 6,
        logical_cores: 12,
        ram_total_gb: 15.2,
        ram_available_gb: 6.0,
        gpu_vendor: "nvidia",
        gpu_name: "NVIDIA GeForce RTX 3050 6GB Laptop GPU",
        vram_total_mb: 6143,
        vram_free_mb: 5200,
        cuda_available: true,
        mps_available: false,
        mlx_whisper_available: false,
        apple_silicon: false,
        verified_encoders: ["h264_nvenc", "h264_amf", "libx264"],
        primary_encoder: "h264_nvenc",
        base_tier: "tier_a",
        tier: "tier_a",
        performance_mode: "auto",
        whisper_backend: "faster-whisper",
        whisper_model_size: "medium",
        whisper_device: "cuda",
        whisper_compute_type: "int8_float16",
        whisper_cpu_threads: 5,
        whisper_beam_size: 2,
        audio_shield_mode: "demucs_cuda",
        demucs_device: "cuda",
        max_fps: 60,
        smart_30fps_cap: false,
        safe_cpu_threads: 5,
        low_priority_workers: true,
        badge_label: "RTX 3050 6GB · NVENC · Tier A",
        tier_reason: "Auto-tuned for Tier A",
        picker_label: "Choose from File Explorer (Instant — No Copy)",
      },
    };

    render(
      <Header
        systemStatus={status}
        isBackendOnline={true}
        vramUsedMb={480}
        vramTotalMb={6144}
        onOpenSettings={vi.fn()}
        onOpenBatchQueue={vi.fn()}
        onOpenRetentionVault={vi.fn()}
        onOpenCache={vi.fn()}
      />
    );

    const pillBtn = screen.getByRole("button", {
      name: /Inspect detected hardware profile and encoder ladder/i,
    });
    fireEvent.click(pillBtn);
    await waitFor(() => {
      const region = screen.getByRole("region", { name: /Hardware profile details/i });
      expect(within(region).getByText(/6144 MB/)).toBeInTheDocument();
      expect(within(region).queryByText(/6143 MB/)).not.toBeInTheDocument();
    });
  });
});
