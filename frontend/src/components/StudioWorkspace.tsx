"use client";

import {
  Activity,
  AlertCircle,
  Check,
  Code,
  Copy,
  Globe,
  HardDrive,
  Languages,
  Loader2,
  Mic,
  Music,
  Play,
  Repeat,
  ScanFace,
  Scissors,
  Shield,
  Sparkles,
  Split,
  Volume2,
  Wand2,
  ZoomIn,
} from "lucide-react";
import type React from "react";
import { useEffect, useState } from "react";
import { parseManualGemini } from "@/lib/api";
import { LocalVideoPanel } from "@/components/LocalVideoPanel";
import type { ContentPreset, LocalSelection, RenderSettings } from "@/types";

interface StudioWorkspaceProps {
  sourceTab: "youtube" | "local";
  setSourceTab: (tab: "youtube" | "local") => void;
  url: string;
  setUrl: (url: string) => void;
  settings: RenderSettings;
  setSettings: React.Dispatch<React.SetStateAction<RenderSettings>>;
  onAnalyze: () => void;
  onAnalyzeLocal: () => void;
  localPickerAvailable: boolean;
  pickerLabel?: string;
  localSelection: LocalSelection | null;
  setLocalSelection: (sel: LocalSelection | null) => void;
  audioTrackMode: string;
  setAudioTrackMode: (mode: string) => void;
  contentPreset: ContentPreset;
  setContentPreset: (preset: ContentPreset) => void;
  userContextHint: string;
  setUserContextHint: (hint: string) => void;
  isAnalyzing: boolean;
  manualPrompt: string | null;
  videoId: string | null;
  onManualClipsLoaded: (clips: any[]) => void;
}

export const StudioWorkspace: React.FC<StudioWorkspaceProps> = ({
  sourceTab,
  setSourceTab,
  url,
  setUrl,
  settings,
  setSettings,
  onAnalyze,
  onAnalyzeLocal,
  localPickerAvailable,
  pickerLabel,
  localSelection,
  setLocalSelection,
  audioTrackMode,
  setAudioTrackMode,
  contentPreset,
  setContentPreset,
  userContextHint,
  setUserContextHint,
  isAnalyzing,
  manualPrompt,
  videoId,
  onManualClipsLoaded,
}) => {
  const [showManualModal, setShowManualModal] = useState(false);
  const [copied, setCopied] = useState(false);
  const [pastedJson, setPastedJson] = useState("");
  const [parseError, setParseError] = useState<string | null>(null);
  const [isParsing, setIsParsing] = useState(false);

  useEffect(() => {
    if (!showManualModal) return;
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === "Escape") setShowManualModal(false);
    };
    window.addEventListener("keydown", handleEsc);
    return () => window.removeEventListener("keydown", handleEsc);
  }, [showManualModal]);

  const handleCopyPrompt = async () => {
    if (!manualPrompt) return;
    try {
      await navigator.clipboard.writeText(manualPrompt);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch (err) {
      console.error("Failed to copy prompt", err);
    }
  };

  const handleIngestJson = async () => {
    if (!videoId || !pastedJson.trim()) return;
    setIsParsing(true);
    setParseError(null);
    try {
      const res = await parseManualGemini(videoId, pastedJson);
      onManualClipsLoaded(res.clips);
      setShowManualModal(false);
      setPastedJson("");
    } catch (err: any) {
      setParseError(err.message || "Failed to parse JSON");
    } finally {
      setIsParsing(false);
    }
  };

  const toggleSetting = (key: keyof RenderSettings) => {
    setSettings((prev) => ({
      ...prev,
      [key]: !prev[key],
    }));
  };

  return (
    <div className="bg-studio-800 border border-studio-600 rounded-xl p-4 sm:p-5 shadow-studio-card">
      {/* Dual-Mode Source Switcher */}
      <div
        role="tablist"
        aria-label="Video source mode"
        className="inline-flex items-center p-1 mb-3.5 rounded-lg bg-studio-950 border border-studio-700"
      >
        <button
          type="button"
          role="tab"
          aria-selected={sourceTab === "youtube"}
          onClick={() => setSourceTab("youtube")}
          className={`min-h-[34px] px-3 py-1.5 rounded-md text-xs font-mono transition-colors flex items-center gap-1.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-tally-amber/60 ${
            sourceTab === "youtube"
              ? "bg-studio-700 text-studio-100 border border-studio-500 font-medium"
              : "text-studio-400 hover:text-studio-200 border border-transparent"
          }`}
        >
          <Globe className="w-3.5 h-3.5 shrink-0" />
          <span>YouTube Link</span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={sourceTab === "local"}
          onClick={() => setSourceTab("local")}
          className={`min-h-[34px] px-3 py-1.5 rounded-md text-xs font-mono transition-colors flex items-center gap-1.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-tally-emerald/60 ${
            sourceTab === "local"
              ? "bg-studio-700 text-studio-100 border border-tally-emerald/60 font-medium"
              : "text-studio-400 hover:text-studio-200 border border-transparent"
          }`}
        >
          <HardDrive className="w-3.5 h-3.5 shrink-0" />
          <span>Local Video (PC)</span>
        </button>
      </div>

      {sourceTab === "youtube" ? (
        /* URL Input Bar */
        <div className="flex flex-col sm:flex-row gap-3">
          <div className="relative flex-1">
            <input
              type="text"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder="Paste YouTube URL or video ID (e.g. https://youtu.be/...)"
              disabled={isAnalyzing}
              className="w-full bg-studio-950 border border-studio-600 focus:border-studio-400 rounded-lg px-3.5 py-2.5 text-xs font-mono text-studio-100 placeholder-studio-400 outline-none transition-colors disabled:opacity-50"
            />
          </div>
          <button
            type="button"
            onClick={onAnalyze}
            disabled={isAnalyzing || !url.trim()}
            className="px-5 py-2.5 bg-studio-100 hover:bg-white disabled:opacity-40 text-studio-950 font-medium text-xs rounded-lg transition-colors flex items-center justify-center gap-2 shadow-studio-raised disabled:shadow-none whitespace-nowrap"
          >
            {isAnalyzing ? (
              <>
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
                <span>Analyzing…</span>
              </>
            ) : (
              <>
                <Play className="w-3.5 h-3.5 fill-current" />
                <span>Analyze video</span>
              </>
            )}
          </button>
        </div>
      ) : (
        <LocalVideoPanel
          localPickerAvailable={localPickerAvailable}
          pickerLabel={pickerLabel}
          selection={localSelection}
          setSelection={setLocalSelection}
          audioTrackMode={audioTrackMode}
          setAudioTrackMode={setAudioTrackMode}
          contentPreset={contentPreset}
          setContentPreset={setContentPreset}
          userContextHint={userContextHint}
          setUserContextHint={setUserContextHint}
          onAnalyzeLocal={onAnalyzeLocal}
          isAnalyzing={isAnalyzing}
        />
      )}

      {/* Feature Toggles Strip */}
      <div className="mt-3.5 pt-3.5 border-t border-studio-600 flex flex-wrap items-center gap-1.5">
        <span className="text-[11px] font-mono text-studio-400 mr-1.5">
          Pipeline modes:
        </span>

        {/* Master Autopilot Pro Edit Toggle */}
        <button
          type="button"
          onClick={() =>
            setSettings((prev) => {
              const nextVal = !(prev.autopilot_pro_edit ?? true);
              return {
                ...prev,
                autopilot_pro_edit: nextVal,
                enable_auto_tracking: nextVal,
                enable_micro_zooms: nextVal,
                enable_audio_mastering: nextVal,
                enable_retention_bar: nextVal,
                enable_loop_bridge: nextVal,
                enable_dead_air_cut: nextVal ? true : prev.enable_dead_air_cut,
                enable_easter_egg_zoom: nextVal ? true : prev.enable_easter_egg_zoom,
              };
            })
          }
          className={`px-2.5 py-1 rounded-md text-[11px] font-mono border transition-all flex items-center gap-1.5 font-medium ${
            settings.autopilot_pro_edit ?? true
              ? "bg-tally-emerald/15 border-tally-emerald/60 text-tally-emerald shadow-studio-card"
              : "bg-studio-950 border-studio-600 text-studio-400 hover:border-studio-500 hover:text-studio-200"
          }`}
          title="Master 1-Click Autonomous Pro Edit: enables tracking, micro-zooms, -14 LUFS mastering, retention bar & loop bridge"
        >
          <Wand2 className="w-3 h-3 shrink-0" />
          <span>Autopilot Pro Edit</span>
        </button>

        {/* Auto-Tracking */}
        <button
          type="button"
          onClick={() => toggleSetting("enable_auto_tracking")}
          className={`px-2.5 py-1 rounded-md text-[11px] font-mono border transition-all flex items-center gap-1.5 ${
            settings.enable_auto_tracking ?? true
              ? "bg-studio-700 border-studio-400 text-studio-100"
              : "bg-studio-950 border-studio-600 text-studio-400 hover:border-studio-500 hover:text-studio-300"
          }`}
          title="Dynamic subject/action camera pan tracking across sampled frames"
        >
          <span className={`w-1.5 h-1.5 rounded-full ${settings.enable_auto_tracking ?? true ? "bg-tally-amber" : "bg-transparent"}`} />
          <ScanFace className="w-3 h-3 text-studio-400" />
          <span>Auto-Track</span>
        </button>

        {/* Pattern-Interrupt Micro-Zooms */}
        <button
          type="button"
          onClick={() => toggleSetting("enable_micro_zooms")}
          className={`px-2.5 py-1 rounded-md text-[11px] font-mono border transition-all flex items-center gap-1.5 ${
            settings.enable_micro_zooms ?? true
              ? "bg-studio-700 border-studio-400 text-studio-100"
              : "bg-studio-950 border-studio-600 text-studio-400 hover:border-studio-500 hover:text-studio-300"
          }`}
          title="Rhythmic pattern-interrupt micro-zooms + OLED contrast & sharpness polish"
        >
          <span className={`w-1.5 h-1.5 rounded-full ${settings.enable_micro_zooms ?? true ? "bg-tally-amber" : "bg-transparent"}`} />
          <ZoomIn className="w-3 h-3 text-studio-400" />
          <span>Micro-Zooms</span>
        </button>

        {/* Broadcast -14 LUFS Audio Master */}
        <button
          type="button"
          onClick={() => toggleSetting("enable_audio_mastering")}
          className={`px-2.5 py-1 rounded-md text-[11px] font-mono border transition-all flex items-center gap-1.5 ${
            settings.enable_audio_mastering ?? true
              ? "bg-studio-700 border-studio-400 text-studio-100"
              : "bg-studio-950 border-studio-600 text-studio-400 hover:border-studio-500 hover:text-studio-300"
          }`}
          title="2-pass -14 LUFS EBU R128 broadcast mastering, voice EQ, compression & SFX cues"
        >
          <span className={`w-1.5 h-1.5 rounded-full ${settings.enable_audio_mastering ?? true ? "bg-tally-amber" : "bg-transparent"}`} />
          <Volume2 className="w-3 h-3 text-studio-400" />
          <span>-14 LUFS Master</span>
        </button>

        {/* Retention Bar */}
        <button
          type="button"
          onClick={() => toggleSetting("enable_retention_bar")}
          className={`px-2.5 py-1 rounded-md text-[11px] font-mono border transition-all flex items-center gap-1.5 ${
            settings.enable_retention_bar ?? true
              ? "bg-studio-700 border-studio-400 text-studio-100"
              : "bg-studio-950 border-studio-600 text-studio-400 hover:border-studio-500 hover:text-studio-300"
          }`}
          title="Sleek 5px amber retention progress bar along top edge"
        >
          <span className={`w-1.5 h-1.5 rounded-full ${settings.enable_retention_bar ?? true ? "bg-tally-amber" : "bg-transparent"}`} />
          <Activity className="w-3 h-3 text-studio-400" />
          <span>Retention Bar</span>
        </button>

        {/* Loop Bridge */}
        <button
          type="button"
          onClick={() => toggleSetting("enable_loop_bridge")}
          className={`px-2.5 py-1 rounded-md text-[11px] font-mono border transition-all flex items-center gap-1.5 ${
            settings.enable_loop_bridge ?? true
              ? "bg-studio-700 border-studio-400 text-studio-100"
              : "bg-studio-950 border-studio-600 text-studio-400 hover:border-studio-500 hover:text-studio-300"
          }`}
          title="Tight dead-air cuts (0.35s) + seamless loop-bridge audio crossfade"
        >
          <span className={`w-1.5 h-1.5 rounded-full ${settings.enable_loop_bridge ?? true ? "bg-tally-amber" : "bg-transparent"}`} />
          <Repeat className="w-3 h-3 text-studio-400" />
          <span>Loop-Bridge</span>
        </button>

        {/* Standalone Ducked Synthwave Music Bed */}
        <button
          type="button"
          onClick={() => toggleSetting("enable_music_bed")}
          className={`px-2.5 py-1 rounded-md text-[11px] font-mono border transition-all flex items-center gap-1.5 ${
            settings.enable_music_bed
              ? "bg-studio-700 border-studio-400 text-studio-100"
              : "bg-studio-950 border-studio-600 text-studio-400 hover:border-studio-500 hover:text-studio-300"
          }`}
          title="Sidechain-ducked background synthwave music bed (works independently without heavy Demucs)"
        >
          <span className={`w-1.5 h-1.5 rounded-full ${settings.enable_music_bed ? "bg-tally-amber" : "bg-transparent"}`} />
          <Music className="w-3 h-3 text-studio-400" />
          <span>Music Bed</span>
        </button>

        {/* Demucs */}
        <button
          type="button"
          onClick={() => toggleSetting("enable_demucs")}
          className={`px-2.5 py-1 rounded-md text-[11px] font-mono border transition-all flex items-center gap-1.5 ${
            settings.enable_demucs
              ? "bg-studio-700 border-studio-400 text-studio-100"
              : "bg-studio-950 border-studio-600 text-studio-400 hover:border-studio-500 hover:text-studio-300"
          }`}
          title="Demucs stem separation: removes copyrighted radio music while keeping speech + SFX"
        >
          <span className={`w-1.5 h-1.5 rounded-full ${settings.enable_demucs ? "bg-tally-amber" : "bg-transparent"}`} />
          <Shield className="w-3 h-3 text-studio-400" />
          <span>Copyright Shield</span>
        </button>

        {/* Commentary */}
        <button
          type="button"
          onClick={() => toggleSetting("enable_commentary")}
          className={`px-2.5 py-1 rounded-md text-[11px] font-mono border transition-all flex items-center gap-1.5 ${
            settings.enable_commentary
              ? "bg-studio-700 border-studio-400 text-studio-100"
              : "bg-studio-950 border-studio-600 text-studio-400 hover:border-studio-500 hover:text-studio-300"
          }`}
          title="Transformative AI voiceover via edge-tts (Anti-Reused Content)"
        >
          <span className={`w-1.5 h-1.5 rounded-full ${settings.enable_commentary ? "bg-tally-amber" : "bg-transparent"}`} />
          <Mic className="w-3 h-3 text-studio-400" />
          <span>Transformative Commentary</span>
        </button>

        {/* Easter Egg Zoom */}
        <button
          type="button"
          onClick={() => toggleSetting("enable_easter_egg_zoom")}
          className={`px-2.5 py-1 rounded-md text-[11px] font-mono border transition-all flex items-center gap-1.5 ${
            settings.enable_easter_egg_zoom
              ? "bg-studio-700 border-studio-400 text-studio-100"
              : "bg-studio-950 border-studio-600 text-studio-400 hover:border-studio-500 hover:text-studio-300"
          }`}
          title="God-Mode Easter-Egg Auto-Zoom: Gemini Vision detects coordinates for smooth zoom callout"
        >
          <span className={`w-1.5 h-1.5 rounded-full ${settings.enable_easter_egg_zoom ? "bg-tally-amber" : "bg-transparent"}`} />
          <ZoomIn className="w-3 h-3 text-studio-400" />
          <span>Easter-Egg Zoom</span>
        </button>

        {/* Dead Air Cut */}
        <button
          type="button"
          onClick={() => toggleSetting("enable_dead_air_cut")}
          className={`px-2.5 py-1 rounded-md text-[11px] font-mono border transition-all flex items-center gap-1.5 ${
            settings.enable_dead_air_cut
              ? "bg-studio-700 border-studio-400 text-studio-100"
              : "bg-studio-950 border-studio-600 text-studio-400 hover:border-studio-500 hover:text-studio-300"
          }`}
          title="Splices out silence > 0.4s with smooth audio crossfades"
        >
          <span className={`w-1.5 h-1.5 rounded-full ${settings.enable_dead_air_cut ? "bg-tally-amber" : "bg-transparent"}`} />
          <Scissors className="w-3 h-3 text-studio-400" />
          <span>Dead-Air Cut</span>
        </button>

        {/* Dual Hook */}
        <button
          type="button"
          onClick={() => toggleSetting("enable_dual_hook")}
          className={`px-2.5 py-1 rounded-md text-[11px] font-mono border transition-all flex items-center gap-1.5 ${
            settings.enable_dual_hook
              ? "bg-studio-700 border-studio-400 text-studio-100"
              : "bg-studio-950 border-studio-600 text-studio-400 hover:border-studio-500 hover:text-studio-300"
          }`}
          title="Renders Variant A & Variant B with different curiosity banners for A/B testing"
        >
          <span className={`w-1.5 h-1.5 rounded-full ${settings.enable_dual_hook ? "bg-tally-amber" : "bg-transparent"}`} />
          <Split className="w-3 h-3 text-studio-400" />
          <span>Dual-Hook A/B</span>
        </button>

        {/* PySceneDetect Shot-Cut Snap */}
        <button
          type="button"
          onClick={() => toggleSetting("enable_scene_detect")}
          className={`px-2.5 py-1 rounded-md text-[11px] font-mono border transition-all flex items-center gap-1.5 ${
            settings.enable_scene_detect ?? true
              ? "bg-studio-700 border-studio-400 text-studio-100"
              : "bg-studio-950 border-studio-600 text-studio-400 hover:border-studio-500 hover:text-studio-300"
          }`}
          title="CPU PySceneDetect AdaptiveDetector snaps clip bounds cleanly onto camera shot cuts (0 VRAM)"
        >
          <span className={`w-1.5 h-1.5 rounded-full ${(settings.enable_scene_detect ?? true) ? "bg-tally-amber" : "bg-transparent"}`} />
          <Scissors className="w-3 h-3 text-studio-400" />
          <span>Scene-Cut Snap</span>
        </button>

        {/* Offline Kokoro-ONNX TTS */}
        <button
          type="button"
          onClick={() => toggleSetting("enable_kokoro_tts")}
          className={`px-2.5 py-1 rounded-md text-[11px] font-mono border transition-all flex items-center gap-1.5 ${
            settings.enable_kokoro_tts ?? true
              ? "bg-studio-700 border-studio-400 text-studio-100"
              : "bg-studio-950 border-studio-600 text-studio-400 hover:border-studio-500 hover:text-studio-300"
          }`}
          title="Local offline Kokoro-ONNX TTS primary engine (<0.5 GB RAM, ₹0) with edge-tts fallback"
        >
          <span className={`w-1.5 h-1.5 rounded-full ${(settings.enable_kokoro_tts ?? true) ? "bg-tally-amber" : "bg-transparent"}`} />
          <Mic className="w-3 h-3 text-studio-400" />
          <span>Kokoro Local TTS</span>
        </button>

        {/* Opt-in WhisperX Forced Word Alignment */}
        <button
          type="button"
          onClick={() => toggleSetting("enable_whisperx")}
          className={`px-2.5 py-1 rounded-md text-[11px] font-mono border transition-all flex items-center gap-1.5 ${
            settings.enable_whisperx
              ? "bg-studio-700 border-studio-400 text-studio-100"
              : "bg-studio-950 border-studio-600 text-studio-400 hover:border-studio-500 hover:text-studio-300"
          }`}
          title="Opt-in sequential WhisperX Wav2Vec2 word alignment for frame-accurate karaoke captions (unloaded strictly after Whisper)"
        >
          <span className={`w-1.5 h-1.5 rounded-full ${settings.enable_whisperx ? "bg-tally-amber" : "bg-transparent"}`} />
          <Activity className="w-3 h-3 text-studio-400" />
          <span>WhisperX Align</span>
        </button>

        {/* Caption Language Quick Switcher */}
        <button
          type="button"
          onClick={() =>
            setSettings((prev) => ({
              ...prev,
              caption_language: (prev.caption_language || "hinglish") === "hinglish" ? "english" : "hinglish",
            }))
          }
          className="px-2.5 py-1 rounded-md text-[11px] font-mono border transition-all flex items-center gap-1.5 bg-studio-700 border-tally-amber/50 text-studio-100 hover:border-tally-amber"
          title="Switch rendered captions between Hinglish (Roman Hindi) and Pure English"
        >
          <span className="w-1.5 h-1.5 rounded-full bg-tally-amber" />
          <Languages className="w-3 h-3 text-tally-amber" />
          <span>
            Captions: {(settings.caption_language || "hinglish") === "hinglish" ? "Hinglish" : "Pure English"}
          </span>
        </button>

        {/* Manual Web Mode Toggle */}
        <button
          type="button"
          onClick={() => toggleSetting("manual_gemini_mode")}
          className={`px-2.5 py-1 rounded-md text-[11px] font-mono border transition-all flex items-center gap-1.5 ${
            settings.manual_gemini_mode
              ? "bg-studio-700 border-studio-400 text-studio-100"
              : "bg-studio-950 border-studio-600 text-studio-400 hover:border-studio-500 hover:text-studio-300"
          }`}
          title="Zero-cost mode: Copy compiled prompt to gemini.google.com and paste response back"
        >
          <Code className="w-3.5 h-3.5" />
          <span>Manual Gemini Web Mode</span>
        </button>

        {/* Open Manual Modal Button if prompt is ready */}
        {manualPrompt && (
          <button
            type="button"
            onClick={() => setShowManualModal(true)}
            className="ml-auto px-3 py-1.5 rounded-md bg-studio-700 hover:bg-studio-600 border border-tally-amber/40 text-tally-amber hover:text-white text-xs font-mono tracking-tight transition-all flex items-center gap-1.5 btn-tactile shadow-studio-card"
          >
            <Sparkles className="w-3.5 h-3.5" />
            <span>Open manual prompt ingest</span>
          </button>
        )}
      </div>

      {/* Manual Gemini Web Mode Modal */}
      {showManualModal && (
        <div
          className="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-label="Manual Gemini web ingest"
        >
          <button
            type="button"
            aria-label="Close manual Gemini web ingest overlay"
            onClick={() => setShowManualModal(false)}
            className="fixed inset-0 bg-transparent cursor-default"
          />
          <div className="relative z-10 bg-studio-900 border border-studio-700/80 rounded-xl max-w-2xl w-full max-h-[90vh] flex flex-col p-5 shadow-2xl">
            <div className="flex items-center justify-between pb-3 border-b border-studio-800">
              <div>
                <h3 className="font-medium text-studio-100 text-sm tracking-tight flex items-center gap-2">
                  <Code className="w-4 h-4 text-studio-400" />
                  <span>Manual Gemini web ingest</span>
                </h3>
                <p className="text-xs text-studio-400 mt-0.5">Zero-cost unlimited fallback mode</p>
              </div>
              <button
                type="button"
                onClick={() => setShowManualModal(false)}
                className="text-studio-400 hover:text-white text-xs font-mono"
              >
                Close [Esc]
              </button>
            </div>

            <div className="py-4 space-y-4 overflow-y-auto flex-1">
              {/* Step 1: Copy Prompt */}
              <div>
                <div className="flex items-center justify-between mb-2">
                  <span className="text-xs font-mono text-studio-300 font-medium">
                    Step 1: Copy compiled prompt
                  </span>
                  <button
                    type="button"
                    onClick={handleCopyPrompt}
                    className="px-3 py-1 bg-studio-800 hover:bg-studio-750 border border-studio-700 text-studio-200 rounded text-xs font-mono flex items-center gap-1.5 btn-tactile transition-colors"
                  >
                    {copied ? <Check className="w-3 h-3 text-tally-emerald" /> : <Copy className="w-3 h-3 text-studio-400" />}
                    <span>{copied ? "Copied" : "Copy prompt"}</span>
                  </button>
                </div>
                <div className="max-h-28 overflow-y-auto p-2.5 bg-studio-950 border border-studio-800 rounded text-[11px] font-mono text-studio-400 whitespace-pre-wrap select-all">
                  {manualPrompt}
                </div>
              </div>

              {/* Step 2: Paste JSON */}
              <div>
                <div className="flex items-center justify-between mb-2">
                  <span className="text-xs font-mono text-studio-300 font-medium">
                    Step 2: Paste JSON from gemini.google.com
                  </span>
                </div>
                <textarea
                  value={pastedJson}
                  onChange={(e) => setPastedJson(e.target.value)}
                  placeholder="Paste the raw response from Gemini here (markdown code fences ```json are automatically stripped)..."
                  rows={8}
                  className="w-full bg-studio-950 border border-studio-700 focus:border-tally-amber rounded-lg p-3 text-xs font-mono text-studio-100 placeholder-studio-500 outline-none transition-colors"
                />
              </div>

              {parseError && (
                <div className="p-3 rounded-lg bg-red-950/40 border border-red-500/50 flex items-start gap-2 text-xs text-red-300">
                  <AlertCircle className="w-4 h-4 shrink-0 mt-0.5 text-red-400" />
                  <span>{parseError}</span>
                </div>
              )}
            </div>

            <div className="pt-3 border-t border-studio-800 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowManualModal(false)}
                className="px-4 py-2 rounded-lg bg-studio-800 hover:bg-studio-750 border border-studio-700 text-xs font-mono text-studio-300 hover:text-white btn-tactile transition-colors"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleIngestJson}
                disabled={isParsing || !pastedJson.trim()}
                className="px-5 py-2 bg-studio-100 hover:bg-white text-studio-950 font-medium text-xs font-mono rounded-lg hover:opacity-90 disabled:opacity-40 transition-all flex items-center gap-1.5 btn-tactile shadow-studio-raised"
              >
                {isParsing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Check className="w-3.5 h-3.5" />}
                <span>Validate & ingest clips</span>
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
