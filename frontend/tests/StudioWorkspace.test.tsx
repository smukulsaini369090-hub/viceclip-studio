import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { StudioWorkspace } from "@/components/StudioWorkspace";
import type { RenderSettings } from "@/types";

const BASE_SETTINGS: RenderSettings = {
  autopilot_pro_edit: true,
  enable_demucs: false,
  enable_commentary: false,
  enable_easter_egg_zoom: true,
  enable_dead_air_cut: true,
  enable_dual_hook: true,
  enable_auto_tracking: true,
  enable_micro_zooms: true,
  enable_audio_mastering: true,
  enable_retention_bar: true,
  enable_loop_bridge: true,
  enable_music_bed: false,
  enable_scene_detect: true,
  enable_kokoro_tts: true,
  enable_whisperx: false,
  caption_theme: "vice_city_neon",
  caption_language: "hinglish",
  caption_density: "opus_3",
  layout_mode: "auto",
  manual_gemini_mode: false,
  commentary_voice: "en-US-GuyNeural",
};

function Harness({ onAnalyze = vi.fn() }: { onAnalyze?: () => void }) {
  const [url, setUrl] = useState("https://youtu.be/dQw4w9WgXcQ");
  const [settings, setSettings] = useState<RenderSettings>(BASE_SETTINGS);

  return (
    <StudioWorkspace
      url={url}
      setUrl={setUrl}
      settings={settings}
      setSettings={setSettings}
      onAnalyze={onAnalyze}
      isAnalyzing={false}
      manualPrompt={null}
      videoId={null}
      onManualClipsLoaded={vi.fn()}
    />
  );
}

describe("StudioWorkspace v2 controls", () => {
  it("renders and toggles Scene-Cut Snap, Kokoro Local TTS, and WhisperX Align", () => {
    render(<Harness />);

    const sceneBtn = screen.getByRole("button", { name: /Scene-Cut Snap/i });
    const kokoroBtn = screen.getByRole("button", { name: /Kokoro Local TTS/i });
    const whisperxBtn = screen.getByRole("button", { name: /WhisperX Align/i });

    expect(sceneBtn).toHaveAttribute("type", "button");
    expect(kokoroBtn).toHaveAttribute("type", "button");
    expect(whisperxBtn).toHaveAttribute("type", "button");

    // Default active states match RenderSettings defaults
    expect(sceneBtn.className).toContain("bg-studio-700");
    expect(kokoroBtn.className).toContain("bg-studio-700");
    expect(whisperxBtn.className).toContain("bg-studio-950");

    // Toggle each control and verify styling reflects state update
    fireEvent.click(sceneBtn);
    expect(sceneBtn.className).toContain("bg-studio-950");

    fireEvent.click(kokoroBtn);
    expect(kokoroBtn.className).toContain("bg-studio-950");

    fireEvent.click(whisperxBtn);
    expect(whisperxBtn.className).toContain("bg-studio-700");
  });

  it("triggers analyze callback when Analyze button is clicked", () => {
    const onAnalyze = vi.fn();
    render(<Harness onAnalyze={onAnalyze} />);

    const analyzeBtn = screen.getByRole("button", { name: /Analyze video/i });
    expect(analyzeBtn).toHaveAttribute("type", "button");
    fireEvent.click(analyzeBtn);
    expect(onAnalyze).toHaveBeenCalledTimes(1);
  });
});
