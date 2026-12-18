"use client";

import {
  AlertTriangle,
  CheckCircle2,
  Cloud,
  Download,
  Eye,
  Film,
  Laptop,
  Loader2,
  X,
} from "lucide-react";
import React, { useCallback, useEffect, useRef, useState } from "react";
import { BatchQueueModal } from "@/components/BatchQueueModal";
import { ClipCandidateCard } from "@/components/ClipCandidateCard";
import { Header } from "@/components/Header";
import { HeatmapTimeline } from "@/components/HeatmapTimeline";
import { KeyboardShortcutsModal } from "@/components/KeyboardShortcutsModal";
import { LayoutCaptionPlayground } from "@/components/LayoutCaptionPlayground";
import { OverviewLanding } from "@/components/OverviewLanding";
import { RetentionVaultModal } from "@/components/RetentionVaultModal";
import { SettingsModal } from "@/components/SettingsModal";
import { ShortPreviewModal } from "@/components/ShortPreviewModal";
import { SmartCacheSidebar } from "@/components/SmartCacheSidebar";
import { StudioWorkspace } from "@/components/StudioWorkspace";
import { TelemetryBar } from "@/components/TelemetryBar";
import { UploadKitDrawer } from "@/components/UploadKitDrawer";
import {
  analyzeLocalVideo,
  analyzeVideo,
  getCachedVideo,
  getCapabilities,
  getClipMediaUrls,
  getSystemStatus,
  probeWorkerConnection,
  renderClip,
  resolveAuthMediaUrl,
  resolveMediaUrl,
} from "@/lib/api";
import { useTelemetry } from "@/lib/sse";
import {
  DEFAULT_LOCAL_WORKER_URL,
  getWorkerBaseUrl,
  getWorkerToken,
  setWorkerConfig,
  WINDOWS_INSTALLER_URL,
  WORKER_CHANGED_EVENT,
} from "@/lib/workerConfig";
import {
  type AudioSpike,
  type ClipCandidate,
  type ContentPreset,
  type HeatmapPoint,
  type LocalSelection,
  type RenderSettings,
  type SystemStatus,
  type VisualSpike,
} from "@/types";

export default function StudioPage() {
  const { telemetry, isConnected } = useTelemetry();

  // Hardware Status, Landing Toggle & Worker Onboarding
  const [viewMode, setViewMode] = useState<"overview" | "studio">("overview");
  const hasAutoEnteredStudio = useRef(false);
  const [systemStatus, setSystemStatus] = useState<SystemStatus | null>(null);
  const [showOnboarding, setShowOnboarding] = useState(true);
  const [showAdvancedConnect, setShowAdvancedConnect] = useState(false);
  const [cloudUrlInput, setCloudUrlInput] = useState("");
  const [cloudTokenInput, setCloudTokenInput] = useState("");
  const [isConnectingWorker, setIsConnectingWorker] = useState(false);

  // In-app Notifications
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  // Studio State
  const [sourceTab, setSourceTab] = useState<"youtube" | "local">("youtube");
  const [url, setUrl] = useState("");
  const [localPickerAvailable, setLocalPickerAvailable] = useState(false);
  const [pickerLabel, setPickerLabel] = useState("Choose from File Explorer (Instant — No Copy)");
  const [localSelection, setLocalSelection] = useState<LocalSelection | null>(null);
  const [audioTrackMode, setAudioTrackMode] = useState("auto_mix");
  const [contentPreset, setContentPreset] = useState<ContentPreset>("auto");
  const [userContextHint, setUserContextHint] = useState("");
  const [settings, setSettings] = useState<RenderSettings>({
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
  });

  // Active Video State
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [activeVideoId, setActiveVideoId] = useState<string | null>(null);
  const [videoTitle, setVideoTitle] = useState("");
  const [thumbnailUrl, setThumbnailUrl] = useState("");
  const [durationSec, setDurationSec] = useState(0);
  const [videoSrc, setVideoSrc] = useState("");
  const [heatmap, setHeatmap] = useState<HeatmapPoint[]>([]);
  const [audioSpikes, setAudioSpikes] = useState<AudioSpike[]>([]);
  const [visualSpikes, setVisualSpikes] = useState<VisualSpike[]>([]);

  // Candidate Clips State
  const [clips, setClips] = useState<ClipCandidate[]>([]);
  const [activeClip, setActiveClip] = useState<ClipCandidate | null>(null);
  const [renderingClipId, setRenderingClipId] = useState<string | null>(null);
  const [manualPrompt, setManualPrompt] = useState<string | null>(null);

  // Modals & Drawers
  const [isSettingsOpen, setIsSettingsOpen] = useState(false);
  const [isBatchOpen, setIsBatchOpen] = useState(false);
  const [isVaultOpen, setIsVaultOpen] = useState(false);
  const [isCacheOpen, setIsCacheOpen] = useState(false);
  const [isShortcutsOpen, setIsShortcutsOpen] = useState(false);
  const [uploadKitClip, setUploadKitClip] = useState<ClipCandidate | null>(null);
  const [previewClip, setPreviewClip] = useState<ClipCandidate | null>(null);
  const [lastRenderedClip, setLastRenderedClip] = useState<ClipCandidate | null>(null);
  const analysisReqIdRef = useRef(0);
  const cacheReqIdRef = useRef(0);
  const isAnalyzingRef = useRef(false);
  const isRenderingRef = useRef(false);

  const closeAllOverlays = useCallback(() => {
    setIsSettingsOpen(false);
    setIsBatchOpen(false);
    setIsVaultOpen(false);
    setIsCacheOpen(false);
    setIsShortcutsOpen(false);
    setUploadKitClip(null);
    setPreviewClip(null);
  }, []);

  const openOverlay = (target: "settings" | "batch" | "vault" | "cache" | "shortcuts") => {
    closeAllOverlays();
    if (target === "settings") setIsSettingsOpen(true);
    if (target === "batch") setIsBatchOpen(true);
    if (target === "vault") setIsVaultOpen(true);
    if (target === "cache") setIsCacheOpen(true);
    if (target === "shortcuts") setIsShortcutsOpen(true);
  };

  // Global '?' shortcut & 'Escape' key listeners
  useEffect(() => {
    const handleGlobalKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        closeAllOverlays();
        return;
      }
      if (["INPUT", "TEXTAREA", "SELECT"].includes((e.target as HTMLElement)?.tagName)) return;
      if (e.key === "?" || (e.shiftKey && e.key === "/")) {
        e.preventDefault();
        setIsShortcutsOpen((prev) => {
          const next = !prev;
          if (next) closeAllOverlays();
          return next;
        });
      }
    };
    window.addEventListener("keydown", handleGlobalKeyDown);
    return () => window.removeEventListener("keydown", handleGlobalKeyDown);
  }, [closeAllOverlays]);

  // Hardware Capability Check (initial + automatic refresh whenever backend comes online or worker changes)
  useEffect(() => {
    if (!isConnected && typeof window === "undefined") return;
    let active = true;
    setCloudUrlInput(getWorkerBaseUrl());
    setCloudTokenInput(getWorkerToken());
    const fetchStatus = () => {
      getSystemStatus()
        .then((res) => {
          if (active) {
            setSystemStatus(res);
            if (typeof res.local_picker_available === "boolean") {
              setLocalPickerAvailable(res.local_picker_available);
            }
            if (res.picker_label) {
              setPickerLabel(res.picker_label);
            }
          }
        })
        .catch(() => {
          if (active) {
            setSystemStatus(null);
            setLocalPickerAvailable(false);
          }
        });
      getCapabilities()
        .then((caps) => {
          if (active) {
            setLocalPickerAvailable(Boolean(caps.local_picker_available));
            if (caps.picker_label) {
              setPickerLabel(caps.picker_label);
            }
          }
        })
        .catch(() => {
          if (active) {
            setLocalPickerAvailable(false);
          }
        });
    };
    fetchStatus();
    window.addEventListener(WORKER_CHANGED_EVENT, fetchStatus);
    return () => {
      active = false;
      window.removeEventListener(WORKER_CHANGED_EVENT, fetchStatus);
    };
  }, [isConnected]);

  // Enter Studio automatically on local single-port (8000), explicit ?view=studio/?worker=, or first live connect
  useEffect(() => {
    if (typeof window === "undefined" || hasAutoEnteredStudio.current) return;
    const params = new URLSearchParams(window.location.search);
    if (
      window.location.port === "8000" ||
      params.get("view") === "studio" ||
      (params.get("worker") ?? "").trim() !== "" ||
      isConnected ||
      systemStatus !== null
    ) {
      hasAutoEnteredStudio.current = true;
      setViewMode("studio");
    }
  }, [isConnected, systemStatus]);

  const handleQuickConnectWorker = async (targetUrl: string, targetToken?: string) => {
    const cleanUrl = targetUrl.trim() || DEFAULT_LOCAL_WORKER_URL;
    setIsConnectingWorker(true);
    setErrorMessage(null);
    try {
      const st = await probeWorkerConnection(cleanUrl, targetToken);
      setWorkerConfig(cleanUrl, targetToken);
      setSystemStatus(st);
      hasAutoEnteredStudio.current = true;
      setViewMode("studio");
      setSuccessMessage(`Connected to ${st.worker_mode || "editing"} worker (${st.encoder})`);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Could not reach worker endpoint.";
      setErrorMessage(msg);
    } finally {
      setIsConnectingWorker(false);
    }
  };

  // Analyze Video Pipeline Action
  const handleAnalyze = async () => {
    if (!url.trim() || isAnalyzingRef.current) return;
    isAnalyzingRef.current = true;
    const reqId = ++analysisReqIdRef.current;
    cacheReqIdRef.current += 1;
    setIsAnalyzing(true);
    setManualPrompt(null);
    setErrorMessage(null);
    setSuccessMessage(null);
    setLastRenderedClip(null);
    setHeatmap([]);
    setAudioSpikes([]);
    setVisualSpikes([]);
    try {
      const res = await analyzeVideo(url, settings);
      if (reqId !== analysisReqIdRef.current) return;
      setActiveVideoId(res.video_id);
      setVideoTitle(res.title);
      setDurationSec(res.duration_sec);
      setClips(res.clips || []);
      if (res.clips && res.clips.length > 0) {
        setActiveClip(res.clips[0]);
        setSuccessMessage(`Analysis complete: ${res.clips.length} viral candidate clips ready.`);
      } else {
        setActiveClip(null);
        if (res.manual_prompt) {
          setSuccessMessage("Manual Gemini prompt compiled. Open 'Manual Gemini Web Mode' to copy.");
        }
      }
      setManualPrompt(res.manual_prompt || null);

      const mediaFile = res.download_path
        ? `${res.video_id}.mp4`
        : (res.audio_path ? res.audio_path.split(/[\\/]/).pop() : "");
      setThumbnailUrl(resolveAuthMediaUrl(res.thumbnail_url || ""));
      setVideoSrc(mediaFile ? resolveAuthMediaUrl(`/cache/${res.video_id}/${mediaFile}`) : "");

      // Isolate optional signal fetch so clips never fail if cache hydrate hiccups
      try {
        const cached = await getCachedVideo(res.video_id);
        if (reqId === analysisReqIdRef.current && cached.video) {
          setHeatmap(JSON.parse(cached.video.heatmap_json || "[]"));
          setAudioSpikes(JSON.parse(cached.video.audio_spikes_json || "[]"));
          setVisualSpikes(JSON.parse(cached.video.visual_spikes_json || "[]"));
        }
      } catch {
        // non-fatal signal hydration failure
      }
    } catch (err: unknown) {
      if (reqId !== analysisReqIdRef.current) return;
      const msg = err instanceof Error ? err.message : "Analysis request failed";
      console.error("Analysis failed", err);
      setErrorMessage(msg);
    } finally {
      if (reqId === analysisReqIdRef.current) {
        isAnalyzingRef.current = false;
        setIsAnalyzing(false);
      }
    }
  };

  // Analyze Local PC Video Action
  const handleAnalyzeLocal = async () => {
    if (!localSelection || isAnalyzingRef.current) return;
    isAnalyzingRef.current = true;
    const reqId = ++analysisReqIdRef.current;
    cacheReqIdRef.current += 1;
    setIsAnalyzing(true);
    setManualPrompt(null);
    setErrorMessage(null);
    setSuccessMessage(null);
    setLastRenderedClip(null);
    setHeatmap([]);
    setAudioSpikes([]);
    setVisualSpikes([]);
    try {
      const res = await analyzeLocalVideo({
        selection_token: localSelection.selection_token,
        audio_track_mode: audioTrackMode,
        content_preset: contentPreset,
        user_context_hint: userContextHint.trim() || undefined,
        settings,
      });
      if (reqId !== analysisReqIdRef.current) return;
      setActiveVideoId(res.video_id);
      setVideoTitle(res.title);
      setDurationSec(res.duration_sec);
      setClips(res.clips || []);
      if (res.clips && res.clips.length > 0) {
        setActiveClip(res.clips[0]);
        setSuccessMessage(`Local analysis complete: ${res.clips.length} viral candidate clips ready.`);
      } else {
        setActiveClip(null);
        if (res.manual_prompt) {
          setSuccessMessage("Manual Gemini prompt compiled. Open 'Manual Gemini Web Mode' to copy.");
        }
      }
      setManualPrompt(res.manual_prompt || null);
      setThumbnailUrl(resolveAuthMediaUrl(res.thumbnail_url || ""));
      setVideoSrc(resolveAuthMediaUrl(res.stream_url));

      try {
        const cached = await getCachedVideo(res.video_id);
        if (reqId === analysisReqIdRef.current && cached.video) {
          setHeatmap(JSON.parse(cached.video.heatmap_json || "[]"));
          setAudioSpikes(JSON.parse(cached.video.audio_spikes_json || "[]"));
          setVisualSpikes(JSON.parse(cached.video.visual_spikes_json || "[]"));
        }
      } catch {
        // non-fatal signal hydration failure
      }
    } catch (err: unknown) {
      if (reqId !== analysisReqIdRef.current) return;
      const msg = err instanceof Error ? err.message : "Local video analysis failed";
      console.error("Local analysis failed", err);
      setErrorMessage(msg);
    } finally {
      if (reqId === analysisReqIdRef.current) {
        isAnalyzingRef.current = false;
        setIsAnalyzing(false);
      }
    }
  };

  // Instant Smart Cache Reload
  const handleSelectCachedVideo = async (videoId: string) => {
    const reqId = ++cacheReqIdRef.current;
    analysisReqIdRef.current += 1;
    isAnalyzingRef.current = false;
    setIsAnalyzing(false);
    setErrorMessage(null);
    setHeatmap([]);
    setAudioSpikes([]);
    setVisualSpikes([]);
    try {
      const res = await getCachedVideo(videoId);
      if (reqId !== cacheReqIdRef.current) return;
      setActiveVideoId(videoId);
      setVideoTitle(res.video.title || videoId);
      setDurationSec(res.video.duration_sec || 0);
      if (res.video.source_type === "local_file") {
        setThumbnailUrl(resolveAuthMediaUrl(res.video.thumbnail_url || ""));
        setVideoSrc(resolveAuthMediaUrl(`/api/ingest/local/stream/${videoId}`));
        setSourceTab("local");
      } else {
        setThumbnailUrl(resolveAuthMediaUrl(res.video.thumbnail_url || ""));
        const cachedFile = res.video.download_path
          ? `${videoId}.mp4`
          : (res.video.audio_path ? res.video.audio_path.split(/[\\/]/).pop() : "");
        setVideoSrc(cachedFile ? resolveAuthMediaUrl(`/cache/${videoId}/${cachedFile}`) : "");
        setSourceTab("youtube");
      }
      setLastRenderedClip(null);
      setClips(res.clips || []);
      setActiveClip(res.clips && res.clips.length > 0 ? res.clips[0] : null);
      setSuccessMessage(`Loaded ${res.video.title || videoId} from Smart Cache (${res.clips.length} clips)`);
      try {
        setHeatmap(JSON.parse(res.video.heatmap_json || "[]"));
        setAudioSpikes(JSON.parse(res.video.audio_spikes_json || "[]"));
        setVisualSpikes(JSON.parse(res.video.visual_spikes_json || "[]"));
      } catch {
        // ignore
      }
    } catch (err: any) {
      console.error("Failed to load cached video", err);
      setErrorMessage(err.message || "Failed to load cached video");
    }
  };

  // Render Clip Action
  const handleRenderClip = async (clip: ClipCandidate) => {
    if (!activeVideoId || renderingClipId !== null || isRenderingRef.current) return;
    isRenderingRef.current = true;
    const targetVid = activeVideoId;
    setRenderingClipId(clip.clip_id);
    setErrorMessage(null);
    try {
      const res = await renderClip(
        targetVid,
        clip.clip_id,
        settings,
        { clip_id: clip.clip_id, start_sec: clip.start_sec, end_sec: clip.end_sec },
        settings.custom_crop || undefined
      );

      // Update clip status in state
      const updatedClip: ClipCandidate = {
        ...clip,
        video_id: activeVideoId,
        status: "completed",
        output_path_a: res.variant_a_path,
        output_path_b: res.variant_b_path || undefined,
        cover_path: res.cover_image_path,
        variant_a_url: res.variant_a_url || null,
        variant_b_url: res.variant_b_url || null,
        variant_a_download_url: res.variant_a_download_url || null,
        variant_b_download_url: res.variant_b_download_url || null,
        cover_image_url: res.cover_image_url || null,
      };
      setClips((prev) =>
        prev.map((c) => (c.clip_id === clip.clip_id ? updatedClip : c))
      );
      if (activeClip?.clip_id === clip.clip_id) {
        setActiveClip(updatedClip);
      }
      setLastRenderedClip(updatedClip);
      setSuccessMessage(`Clip '${clip.title_hook}' rendered via ${res.encoder_used || "NVENC"}!`);
    } catch (err: any) {
      console.error("Render failed", err);
      setErrorMessage(err.message || "Render failed");
    } finally {
      isRenderingRef.current = false;
      setRenderingClipId(null);
    }
  };

  // Update Trim Boundaries
  const handleUpdateTrim = (clipId: string, startSec: number, endSec: number) => {
    setClips((prev) =>
      prev.map((c) =>
        c.clip_id === clipId ? { ...c, start_sec: startSec, end_sec: endSec } : c
      )
    );
    if (activeClip && activeClip.clip_id === clipId) {
      setActiveClip({ ...activeClip, start_sec: startSec, end_sec: endSec });
    }
  };

  return (
    <div className="min-h-screen flex flex-col pb-16">
      {/* Top Navigation */}
      <Header
        systemStatus={systemStatus}
        isBackendOnline={isConnected}
        vramUsedMb={telemetry.vram_used_mb}
        vramTotalMb={telemetry.vram_total_mb}
        activeView={viewMode}
        onToggleView={() => setViewMode((v) => (v === "overview" ? "studio" : "overview"))}
        onOpenSettings={() => openOverlay("settings")}
        onOpenBatchQueue={() => openOverlay("batch")}
        onOpenRetentionVault={() => openOverlay("vault")}
        onOpenCache={() => openOverlay("cache")}
        onOpenShortcuts={() => openOverlay("shortcuts")}
        onWorkerNotice={(msg) => setSuccessMessage(msg)}
      />

      {viewMode === "overview" ? (
        <main className="flex-1">
          <OverviewLanding
            isConnected={isConnected}
            isConnectingWorker={isConnectingWorker}
            initialCloudUrl={cloudUrlInput}
            initialCloudToken={cloudTokenInput}
            errorMessage={errorMessage}
            onEnterWorkspace={() => {
              hasAutoEnteredStudio.current = true;
              setViewMode("studio");
            }}
            onQuickConnectWorker={handleQuickConnectWorker}
          />
        </main>
      ) : (
        <>
          {/* Main Studio Viewport */}
          <main className="flex-1 max-w-[1600px] w-full mx-auto p-4 sm:p-6 space-y-6">
        {/* Simplified 1-Click Onboarding Banner when no local/remote engine is reachable */}
        {!isConnected && !systemStatus && showOnboarding && (
          <div className="bg-studio-900 border border-tally-amber/40 rounded-xl p-4 sm:p-5 space-y-4 shadow-studio-card">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 className="text-sm font-medium text-studio-100 flex items-center gap-2">
                  <Download className="w-4 h-4 text-tally-amber" />
                  <span>Get ViceClip Studio Running in 1 Click</span>
                </h2>
                <p className="text-xs text-studio-400 mt-1">
                  Download the Windows app to install everything automatically (NVIDIA GPU or standard CPU laptop — no coding needed).
                </p>
              </div>
              <button
                type="button"
                onClick={() => setShowOnboarding(false)}
                aria-label="Dismiss setup banner"
                className="p-1 text-studio-400 hover:text-white rounded"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="flex flex-wrap items-center gap-3">
              <a
                href={WINDOWS_INSTALLER_URL}
                target="_blank"
                rel="noopener noreferrer"
                className="px-4 py-2 rounded-lg bg-tally-emerald hover:bg-emerald-400 text-studio-950 font-mono text-xs font-semibold flex items-center gap-2 btn-tactile whitespace-nowrap"
              >
                <Download className="w-4 h-4" />
                <span>Download Windows App (.exe)</span>
              </a>
              <button
                type="button"
                disabled={isConnectingWorker}
                onClick={() => handleQuickConnectWorker(DEFAULT_LOCAL_WORKER_URL, "")}
                className="px-3.5 py-2 rounded-lg bg-studio-800 hover:bg-studio-700 border border-studio-700 text-xs font-mono text-studio-100 flex items-center gap-2 whitespace-nowrap"
              >
                {isConnectingWorker && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                <Laptop className="w-3.5 h-3.5 text-tally-amber" />
                <span>I Already Opened the App (Connect)</span>
              </button>
              <button
                type="button"
                onClick={() => setShowAdvancedConnect((v) => !v)}
                className="px-2.5 py-2 text-[11px] font-mono text-studio-400 hover:text-studio-200 underline underline-offset-4 whitespace-nowrap"
              >
                {showAdvancedConnect ? "Hide advanced options" : "Advanced: Cloud Worker / Mac & Linux"}
              </button>
            </div>

            {showAdvancedConnect && (
              <div className="bg-studio-950 border border-studio-800 rounded-lg p-3.5 space-y-3">
                <div className="text-xs font-mono text-tally-amber font-medium flex items-center gap-1.5">
                  <Cloud className="w-3.5 h-3.5" />
                  <span>Connect a Remote Cloud Worker URL (Modal / Docker / Render)</span>
                </div>
                <div className="flex flex-col sm:flex-row gap-2">
                  <input
                    type="text"
                    value={cloudUrlInput}
                    onChange={(e) => setCloudUrlInput(e.target.value)}
                    placeholder="https://your-worker.modal.run"
                    className="flex-1 bg-studio-900 border border-studio-800 focus:border-studio-600 rounded px-3 py-1.5 text-xs font-mono text-studio-100 placeholder-studio-500 outline-none"
                  />
                  <input
                    type="password"
                    value={cloudTokenInput}
                    onChange={(e) => setCloudTokenInput(e.target.value)}
                    placeholder="Token (optional)"
                    className="sm:w-36 bg-studio-900 border border-studio-800 focus:border-studio-600 rounded px-3 py-1.5 text-xs font-mono text-studio-100 placeholder-studio-500 outline-none"
                  />
                  <button
                    type="button"
                    disabled={isConnectingWorker}
                    onClick={() => handleQuickConnectWorker(cloudUrlInput, cloudTokenInput)}
                    className="px-3 py-1.5 rounded bg-tally-amber hover:bg-amber-400 text-studio-950 font-mono text-xs font-semibold flex items-center justify-center gap-1.5 btn-tactile whitespace-nowrap"
                  >
                    {isConnectingWorker && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                    <span>Connect Cloud</span>
                  </button>
                </div>
                <p className="text-[11px] font-mono text-studio-400">
                  macOS / Linux: extract <span className="text-studio-200">ViceClip-Studio-Portable.zip</span> and run <span className="text-studio-200">./setup.sh &amp;&amp; ./start.sh</span>.
                </p>
              </div>
            )}
          </div>
        )}
        {/* In-app Notification Banners */}
        {errorMessage && (
          <div className="flex flex-wrap items-center justify-between gap-2 p-3 bg-studio-900 border border-tally-red/40 text-tally-red rounded text-xs font-mono">
            <div className="flex items-center gap-2.5 min-w-0 flex-1">
              <AlertTriangle className="w-4 h-4 text-tally-red shrink-0" />
              <span className="break-words">{errorMessage}</span>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              {(errorMessage.includes("Settings") ||
                errorMessage.toLowerCase().includes("cookie") ||
                errorMessage.toLowerCase().includes("sign-in") ||
                errorMessage.toLowerCase().includes("not a bot")) && (
                <button
                  type="button"
                  onClick={() => openOverlay("settings")}
                  className="px-2.5 py-1 rounded bg-tally-amber hover:bg-amber-400 text-studio-950 font-semibold text-[11px] transition-colors btn-tactile"
                >
                  Open Settings
                </button>
              )}
              <button
                type="button"
                onClick={() => setErrorMessage(null)}
                aria-label="Dismiss error"
                className="p-1 hover:text-white rounded transition-colors"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          </div>
        )}

        {successMessage && (
          <div className="flex flex-wrap items-center justify-between gap-2 p-3 bg-studio-900 border border-tally-emerald/40 text-tally-emerald rounded text-xs font-mono">
            <div className="flex items-center gap-2.5 min-w-0">
              <CheckCircle2 className="w-4 h-4 text-tally-emerald shrink-0" />
              <span className="break-words">{successMessage}</span>
            </div>
            <div className="flex items-center gap-2 shrink-0 flex-wrap">
              {lastRenderedClip && (() => {
                const media = getClipMediaUrls(lastRenderedClip, activeVideoId);
                return (
                  <>
                    <button
                      type="button"
                      onClick={() => {
                        closeAllOverlays();
                        setPreviewClip(lastRenderedClip);
                      }}
                      className="px-2.5 py-1 min-h-[32px] rounded bg-tally-amber hover:bg-amber-400 text-studio-950 font-semibold flex items-center gap-1.5 transition-all btn-tactile"
                    >
                      <Eye className="w-3.5 h-3.5" />
                      <span>Preview short</span>
                    </button>
                    {media.downloadAUrl && (
                      <a
                        href={media.downloadAUrl}
                        download={`${lastRenderedClip.clip_id}_variant_A.mp4`}
                        className="px-2.5 py-1 min-h-[32px] rounded bg-tally-emerald hover:bg-emerald-400 text-studio-950 font-semibold flex items-center gap-1.5 transition-all btn-tactile"
                      >
                        <Download className="w-3.5 h-3.5" />
                        <span>Download MP4</span>
                      </a>
                    )}
                  </>
                );
              })()}
              <button
                type="button"
                onClick={() => setSuccessMessage(null)}
                aria-label="Dismiss notification"
                className="p-1 hover:text-white rounded transition-colors"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          </div>
        )}

        {/* URL / Local Video Input & Pipeline Controls */}
        <StudioWorkspace
          sourceTab={sourceTab}
          setSourceTab={setSourceTab}
          url={url}
          setUrl={setUrl}
          settings={settings}
          setSettings={setSettings}
          onAnalyze={handleAnalyze}
          onAnalyzeLocal={handleAnalyzeLocal}
          localPickerAvailable={localPickerAvailable}
          pickerLabel={pickerLabel}
          localSelection={localSelection}
          setLocalSelection={setLocalSelection}
          audioTrackMode={audioTrackMode}
          setAudioTrackMode={setAudioTrackMode}
          contentPreset={contentPreset}
          setContentPreset={setContentPreset}
          userContextHint={userContextHint}
          setUserContextHint={setUserContextHint}
          isAnalyzing={isAnalyzing}
          manualPrompt={manualPrompt}
          videoId={activeVideoId}
          onManualClipsLoaded={(loadedClips) => {
            setClips(loadedClips);
            if (loadedClips.length > 0) setActiveClip(loadedClips[0]);
          }}
        />

        {/* Studio Dual-Pane: Heatmap Timeline + 9:16 Playground */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
          {/* Left Pane (Timeline & Trimmer) */}
          <div className="lg:col-span-6 xl:col-span-6 space-y-6">
            <HeatmapTimeline
              videoSrc={videoSrc}
              posterUrl={thumbnailUrl}
              durationSec={durationSec}
              heatmap={heatmap}
              audioSpikes={audioSpikes}
              visualSpikes={visualSpikes}
              activeClip={activeClip}
              onUpdateTrim={handleUpdateTrim}
            />
          </div>

          {/* Right Pane (Live 9:16 Canvas & Caption Presets) */}
          <div className="lg:col-span-6 xl:col-span-6 space-y-6">
            <LayoutCaptionPlayground
              activeClip={activeClip}
              videoSrc={videoSrc}
              captionTheme={settings.caption_theme}
              captionLanguage={settings.caption_language || "hinglish"}
              captionDensity={settings.caption_density || "opus_3"}
              layoutMode={settings.layout_mode || "split"}
              showRetentionBar={settings.enable_retention_bar ?? true}
              onChangeTheme={(theme) =>
                setSettings((prev) => ({ ...prev, caption_theme: theme }))
              }
              onChangeCaptionLanguage={(lang) =>
                setSettings((prev) => ({ ...prev, caption_language: lang }))
              }
              onChangeCaptionDensity={(density) =>
                setSettings((prev) => ({ ...prev, caption_density: density }))
              }
              onChangeLayoutMode={(mode) =>
                setSettings((prev) => ({ ...prev, layout_mode: mode }))
              }
              onUpdateCrop={(crop) =>
                setSettings((prev) => ({ ...prev, custom_crop: crop }))
              }
            />
          </div>
        </div>

        {/* Candidate Clips Grid */}
        <div className="space-y-4">
          <div className="flex items-center justify-between border-b border-studio-800 pb-2">
            <div className="flex items-center gap-2">
              <Film className="w-4 h-4 text-studio-400" />
              <h2 className="font-medium text-studio-100 text-sm tracking-tight">
                Candidate clips ({clips.length})
              </h2>
            </div>
            {clips.length > 0 && (
              <span className="text-xs font-mono text-studio-400">
                Ranked by multi-vector virality score
              </span>
            )}
          </div>

          {clips.length === 0 ? (
            <div className="p-12 text-center flex flex-col items-center justify-center bg-studio-900 border border-dashed border-studio-700/80 rounded-xl shadow-studio-card">
              <div className="w-10 h-10 rounded-xl bg-studio-800 border border-studio-700 flex items-center justify-center mb-3 text-studio-400 shadow-sm">
                <Film className="w-5 h-5 text-studio-400" />
              </div>
              <h3 className="text-sm font-medium text-studio-200 tracking-tight">Workstation ready for ingest</h3>
              <p className="text-xs text-studio-400 mt-1 max-w-md">
                Paste a long-form YouTube video URL, switch to Local Video (PC), or load from Smart Cache to extract 9:16 viral candidate clips using multi-modal retention &amp; audio spike convergence.
              </p>
              <div className="mt-4 flex flex-wrap items-center justify-center gap-2 text-xs font-mono">
                <span className="text-studio-500 text-[11px]">Quick test:</span>
                <button
                  type="button"
                  onClick={() => setUrl("https://www.youtube.com/watch?v=NBV_oeNEaxw")}
                  className="px-2.5 py-1 rounded-md bg-studio-800 hover:bg-studio-750 border border-studio-700 text-studio-300 hover:text-white transition-all btn-tactile text-[11px] shadow-sm"
                >
                  Load GTA 6 cached demo (NBV_oeNEaxw)
                </button>
              </div>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4">
              {clips.map((clip, idx) => (
                <ClipCandidateCard
                  key={clip.clip_id || idx}
                  clip={clip}
                  videoId={activeVideoId}
                  index={idx}
                  isActive={activeClip?.clip_id === clip.clip_id}
                  onSelect={() => setActiveClip(clip)}
                  onRender={() => handleRenderClip(clip)}
                  onPreview={() => {
                    closeAllOverlays();
                    setPreviewClip(clip);
                  }}
                  onOpenUploadKit={() => {
                    closeAllOverlays();
                    setUploadKitClip(clip);
                  }}
                  isRendering={renderingClipId === clip.clip_id}
                />
              ))}
            </div>
          )}
        </div>
      </main>

      {/* Sticky Bottom Telemetry Strip */}
      <TelemetryBar telemetry={telemetry} />
        </>
      )}

      {/* Modals & Slide-out Drawers */}
      <SettingsModal
        isOpen={isSettingsOpen}
        onClose={() => setIsSettingsOpen(false)}
        onStatusUpdated={(updated) => {
          setSystemStatus(updated);
          if (updated.picker_label) setPickerLabel(updated.picker_label);
        }}
      />
      <BatchQueueModal isOpen={isBatchOpen} onClose={() => setIsBatchOpen(false)} settings={settings} />
      <RetentionVaultModal isOpen={isVaultOpen} onClose={() => setIsVaultOpen(false)} />
      <SmartCacheSidebar
        isOpen={isCacheOpen}
        onClose={() => setIsCacheOpen(false)}
        onSelectVideo={handleSelectCachedVideo}
      />
      <UploadKitDrawer
        clip={uploadKitClip}
        videoId={activeVideoId}
        onClose={() => setUploadKitClip(null)}
        onPreviewShort={(targetClip) => {
          closeAllOverlays();
          setPreviewClip(targetClip);
        }}
      />
      <ShortPreviewModal
        clip={previewClip}
        videoId={activeVideoId}
        onClose={() => setPreviewClip(null)}
        onOpenUploadKit={(targetClip) => {
          closeAllOverlays();
          setUploadKitClip(targetClip);
        }}
      />
      <KeyboardShortcutsModal
        isOpen={isShortcutsOpen}
        onClose={() => setIsShortcutsOpen(false)}
      />
    </div>
  );
}
