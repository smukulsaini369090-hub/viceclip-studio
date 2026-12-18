"use client";

import {
  ChevronLeft,
  ChevronRight,
  Flame,
  Pause,
  Play,
  Repeat,
  RotateCcw,
  Volume2,
  VolumeX,
  Zap,
} from "lucide-react";
import type React from "react";
import { useCallback, useEffect, useRef, useState } from "react";
import type { AudioSpike, ClipCandidate, HeatmapPoint, VisualSpike } from "@/types";

interface HeatmapTimelineProps {
  videoSrc: string;
  posterUrl?: string;
  durationSec: number;
  heatmap: HeatmapPoint[];
  audioSpikes: AudioSpike[];
  visualSpikes: VisualSpike[];
  activeClip: ClipCandidate | null;
  onUpdateTrim: (clipId: string, startSec: number, endSec: number) => void;
}

export const HeatmapTimeline: React.FC<HeatmapTimelineProps> = ({
  videoSrc,
  posterUrl,
  durationSec,
  heatmap,
  audioSpikes,
  visualSpikes,
  activeClip,
  onUpdateTrim,
}) => {
  const videoRef = useRef<HTMLVideoElement>(null);
  const timelineRef = useRef<HTMLDivElement>(null);

  const [currentTime, setCurrentTime] = useState(0);
  const [isPlaying, setIsPlaying] = useState(false);
  const [isMuted, setIsMuted] = useState(false);
  const [isLooping, setIsLooping] = useState(false);

  // Local trim boundaries
  const [trimStart, setTrimStart] = useState(activeClip ? activeClip.start_sec : 0);
  const [trimEnd, setTrimEnd] = useState(activeClip ? activeClip.end_sec : Math.min(30, durationSec));

  // Reset playhead only when switching to a different clip ID
  const activeClipId = activeClip?.clip_id;
  const activeClipStart = activeClip?.start_sec;
  useEffect(() => {
    if (activeClipId && activeClipStart !== undefined && videoRef.current) {
      videoRef.current.currentTime = activeClipStart;
    }
  }, [activeClipId, activeClipStart]);

  // Keep trim bounds synced with activeClip without disturbing playhead
  useEffect(() => {
    if (activeClip) {
      setTrimStart(activeClip.start_sec);
      setTrimEnd(activeClip.end_sec);
    }
  }, [activeClip]);

  // Video Time Update & Infinite Loop Simulation
  const handleTimeUpdate = () => {
    if (!videoRef.current) return;
    const t = videoRef.current.currentTime;
    setCurrentTime(t);

    if (isLooping) {
      // In loop mode: when we reach within 0.1s of trimEnd, seamless loop jump back to trimStart
      if (t >= trimEnd) {
        videoRef.current.currentTime = trimStart;
      }
    }
  };

  const nudgeTrim = useCallback(
    (handle: "start" | "end", delta: number) => {
      if (!activeClip) return;
      if (handle === "start") {
        const next = Math.round(Math.max(0, Math.min(trimEnd - 1.0, trimStart + delta)) * 10) / 10;
        setTrimStart(next);
        onUpdateTrim(activeClip.clip_id, next, trimEnd);
      } else {
        const maxEnd = durationSec > 0 ? durationSec : Math.max(trimEnd + delta, trimStart + 1.0);
        const next = Math.round(Math.min(maxEnd, Math.max(trimStart + 1.0, trimEnd + delta)) * 10) / 10;
        setTrimEnd(next);
        onUpdateTrim(activeClip.clip_id, trimStart, next);
      }
    },
    [activeClip, durationSec, onUpdateTrim, trimStart, trimEnd]
  );

  // Keyboard Shortcuts (Space, J, K, L, I, O, Left/Right arrow)
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName || "";
      if (
        ["INPUT", "TEXTAREA", "SELECT", "BUTTON", "A"].includes(tag) ||
        target?.isContentEditable ||
        document.querySelector('[role="dialog"]') !== null
      ) {
        return;
      }

      const vid = videoRef.current;
      if (!vid) return;

      switch (e.code) {
        case "Space":
          e.preventDefault();
          if (vid.paused) void vid.play().catch(() => setIsPlaying(false));
          else vid.pause();
          break;
        case "KeyK":
          if (vid.paused) void vid.play().catch(() => setIsPlaying(false));
          else vid.pause();
          break;
        case "KeyJ":
          vid.currentTime = Math.max(0, vid.currentTime - 2);
          break;
        case "KeyL":
          vid.currentTime = Math.min(durationSec, vid.currentTime + 2);
          break;
        case "KeyI":
          nudgeTrim("start", vid.currentTime - trimStart);
          break;
        case "KeyO":
          nudgeTrim("end", vid.currentTime - trimEnd);
          break;
        case "ArrowLeft":
          e.preventDefault();
          vid.currentTime = Math.max(0, vid.currentTime - 0.1);
          break;
        case "ArrowRight":
          e.preventDefault();
          vid.currentTime = Math.min(durationSec, vid.currentTime + 0.1);
          break;
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [durationSec, trimStart, trimEnd, nudgeTrim]);

  const togglePlay = () => {
    const vid = videoRef.current;
    if (!vid) return;
    if (vid.paused) {
      setIsPlaying(true);
      void vid.play().catch(() => setIsPlaying(false));
    } else {
      vid.pause();
      setIsPlaying(false);
    }
  };

  const toggleMute = () => {
    if (!videoRef.current) return;
    videoRef.current.muted = !isMuted;
    setIsMuted(!isMuted);
  };

  const handleTimelineClick = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!timelineRef.current || !videoRef.current || durationSec <= 0) return;
    const rect = timelineRef.current.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const targetTime = ratio * durationSec;
    videoRef.current.currentTime = targetTime;
  };

  const formatSec = (s: number) => {
    const m = Math.floor(s / 60);
    const sec = Math.floor(s % 60);
    const ms = Math.floor((s - Math.floor(s)) * 10);
    return `${m}:${sec.toString().padStart(2, "0")}.${ms}`;
  };

  // Convert Heatmap to SVG Polyline Points
  const getHeatmapSvgPoints = () => {
    if (!heatmap || heatmap.length === 0 || durationSec <= 0) return "";
    return heatmap
      .map((hp) => {
        const x = (hp.start_sec / durationSec) * 1000;
        const y = 50 - hp.intensity * 45; // 0 intensity = bottom (y=50), 1.0 = top (y=5)
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(" ");
  };

  // Generate Simulated Audio Waveform Bars (80 bars across timeline)
  const getAudioWaveformBars = () => {
    if (durationSec <= 0) return [];
    const barsCount = 80;
    const bars = [];
    for (let i = 0; i < barsCount; i++) {
      const timeAtBar = (i / barsCount) * durationSec;
      const nearSpike = audioSpikes.some(
        (sp) => Math.abs(sp.timestamp_sec - timeAtBar) < Math.max(1.5, durationSec * 0.02)
      );
      // Pseudo-random deterministic amplitude
      const seed = Math.sin(i * 12.9898 + 78.233) * 43758.5453;
      const noise = seed - Math.floor(seed);
      const baseHeight = 5 + noise * 14;
      const height = nearSpike ? Math.min(32, baseHeight * 2.2) : baseHeight;
      const x = (i / barsCount) * 1000 + 4;
      bars.push({ x, height, isHot: nearSpike });
    }
    return bars;
  };

  return (
    <div className="bg-studio-900 border border-studio-700/80 rounded-lg p-4 sm:p-5 flex flex-col gap-4 shadow-studio-card">
      {/* Player Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs font-mono text-studio-400">
        <div className="flex items-center gap-2 min-w-0">
          <span className="text-studio-200 font-medium whitespace-nowrap">Precision trimmer</span>
          {activeClip && (
            <span className="text-tally-amber px-2 py-0.5 rounded bg-tally-amber/10 border border-tally-amber/30 text-xs font-mono font-medium truncate">
              {activeClip.title_hook}
            </span>
          )}
        </div>
        <div className="flex items-center gap-2.5 flex-wrap whitespace-nowrap shrink-0">
          <span>
            Time: <span className="text-studio-100 tabular-nums">{formatSec(currentTime)}</span> /{" "}
            <span className="tabular-nums text-studio-400">{formatSec(durationSec)}</span>
          </span>
          <span className="text-studio-700">|</span>
          <span>
            Clip duration:{" "}
            <span className="text-tally-amber tabular-nums font-medium">
              {formatSec(Math.max(0, trimEnd - trimStart))}
            </span>
          </span>
        </div>
      </div>

      {/* HTML5 Video Canvas */}
      <div className="relative aspect-video bg-black rounded-md overflow-hidden border border-studio-800 group">
        {videoSrc ? (
          <video
            ref={videoRef}
            src={videoSrc}
            poster={posterUrl || undefined}
            onTimeUpdate={handleTimeUpdate}
            onPlay={() => setIsPlaying(true)}
            onPause={() => setIsPlaying(false)}
            className="w-full h-full object-contain"
          >
            <track kind="captions" srcLang="en" label="English" />
          </video>
        ) : (
          <div className="w-full h-full flex flex-col items-center justify-center text-studio-500 text-xs font-mono gap-2">
            <Play className="w-8 h-8 opacity-40 text-studio-600" />
            <span>No video loaded. Enter a YouTube URL above.</span>
          </div>
        )}

        {/* Video Overlay Controls (visible on touch & keyboard focus) */}
        <div className="absolute inset-0 bg-gradient-to-t from-black/80 via-transparent to-transparent opacity-100 sm:opacity-0 sm:group-hover:opacity-100 sm:focus-within:opacity-100 transition-opacity flex items-end justify-between p-3 sm:p-4 pointer-events-none">
          <div className="flex items-center gap-2 pointer-events-auto">
            <button
              type="button"
              onClick={togglePlay}
              aria-label={isPlaying ? "Pause video" : "Play video"}
              className="p-2 rounded bg-studio-100 text-studio-950 hover:bg-white transition-colors"
            >
              {isPlaying ? <Pause className="w-4 h-4 fill-current" /> : <Play className="w-4 h-4 fill-current" />}
            </button>
            <button
              type="button"
              onClick={toggleMute}
              aria-label={isMuted ? "Unmute video" : "Mute video"}
              className="p-2 rounded bg-studio-800 text-studio-200 hover:bg-studio-700 transition-colors"
            >
              {isMuted ? <VolumeX className="w-4 h-4" /> : <Volume2 className="w-4 h-4" />}
            </button>
          </div>

          <div className="flex items-center gap-2 pointer-events-auto">
            <button
              type="button"
              onClick={() => setIsLooping(!isLooping)}
              className={`px-3 py-1.5 rounded text-xs font-mono flex items-center gap-1.5 border transition-colors ${
                isLooping
                  ? "bg-tally-amber border-tally-amber text-studio-950 font-medium"
                  : "bg-studio-800 border-studio-700 text-studio-300 hover:text-white"
              }`}
              title="Infinite loop preview: seamlessly loops between clip end and clip start"
            >
              <Repeat className="w-3.5 h-3.5" />
              <span>Loop range</span>
            </button>
          </div>
        </div>
      </div>

      {/* Interactive Timeline & Heatmap */}
      <div className="flex flex-col gap-1.5">
        <div
          ref={timelineRef}
          role="slider"
          tabIndex={0}
          aria-label="Seek video timeline"
          aria-valuemin={0}
          aria-valuemax={Math.max(1, Math.round(durationSec))}
          aria-valuenow={Math.round(currentTime)}
          onClick={handleTimelineClick}
          onKeyDown={(e) => {
            if (!videoRef.current || durationSec <= 0) return;
            if (e.key === "ArrowLeft") {
              e.preventDefault();
              videoRef.current.currentTime = Math.max(0, videoRef.current.currentTime - 1);
            } else if (e.key === "ArrowRight") {
              e.preventDefault();
              videoRef.current.currentTime = Math.min(durationSec, videoRef.current.currentTime + 1);
            }
          }}
          className="relative h-20 bg-studio-950 border border-studio-800 rounded cursor-pointer overflow-hidden select-none"
        >
          {/* Simulated DAW / NLE Audio Waveform Track */}
          <svg
            viewBox="0 0 1000 50"
            preserveAspectRatio="none"
            className="absolute inset-0 w-full h-full pointer-events-none opacity-40"
          >
            <title>Audio waveform track</title>
            {getAudioWaveformBars().map((bar) => (
              <line
                key={`wf-${bar.x.toFixed(1)}`}
                x1={bar.x}
                y1={48 - bar.height}
                x2={bar.x}
                y2={48}
                stroke={bar.isHot ? "#F59E0B" : "#475569"}
                strokeWidth="5"
                strokeLinecap="round"
              />
            ))}
          </svg>

          {/* Heatmap SVG Curve */}
          <svg
            viewBox="0 0 1000 50"
            preserveAspectRatio="none"
            className="absolute inset-0 w-full h-full pointer-events-none opacity-60"
          >
            <title>Viewer retention heatmap curve</title>
            <polyline
              fill="none"
              stroke="#94A3B8"
              strokeWidth="2.5"
              points={getHeatmapSvgPoints()}
            />
          </svg>

          {/* Active Clip Highlight Zone */}
          {durationSec > 0 && (
            <div
              className="absolute top-0 bottom-0 bg-tally-amber/15 border-x-2 border-tally-amber pointer-events-none"
              style={{
                left: `${(trimStart / durationSec) * 100}%`,
                width: `${((trimEnd - trimStart) / durationSec) * 100}%`,
              }}
            >
              <div className="absolute top-1 left-1 right-1 text-[10px] font-mono text-tally-amber font-medium whitespace-nowrap truncate">
                Active range
              </div>
            </div>
          )}

          {/* Audio Spikes (Red Markers) */}
          {durationSec > 0 &&
            audioSpikes.map((sp) => (
              <div
                key={`a-${sp.timestamp_sec}-${sp.spike_type}`}
                className="absolute top-0 bottom-0 w-[2px] bg-tally-red/70 pointer-events-none"
                style={{ left: `${(sp.timestamp_sec / durationSec) * 100}%` }}
                title={`Audio spike: ${sp.spike_type} at ${formatSec(sp.timestamp_sec)}`}
              />
            ))}

          {/* Playhead Marker */}
          {durationSec > 0 && (
            <div
              className="absolute top-0 bottom-0 w-[2px] bg-white pointer-events-none shadow-md z-10"
              style={{ left: `${(currentTime / durationSec) * 100}%` }}
            >
              <div className="w-2.5 h-2.5 bg-white -ml-[4px] rounded-full shadow" />
            </div>
          )}
        </div>

        {/* Legend */}
        <div className="flex flex-col gap-1.5 text-[11px] font-mono text-studio-500">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
            <span className="flex items-center gap-1.5 whitespace-nowrap">
              <span className="w-2 h-2 rounded-full bg-slate-400 shrink-0" /> Retention curve
            </span>
            <span className="flex items-center gap-1.5 whitespace-nowrap">
              <span className="w-2 h-2 rounded-full bg-studio-600 shrink-0" /> Audio waveform
            </span>
            <span className="flex items-center gap-1.5 whitespace-nowrap">
              <span className="w-2 h-2 rounded-full bg-tally-red/70 shrink-0" /> Audio spikes
            </span>
            <span className="flex items-center gap-1.5 whitespace-nowrap">
              <span className="w-2 h-2 rounded-full bg-tally-amber shrink-0" /> Active clip zone
            </span>
          </div>
          <div className="text-[10.5px] text-studio-500/90 leading-relaxed">
            Shortcuts: <span className="text-studio-400">Space</span> (Play) · <span className="text-studio-400">J/L</span> (Seek) · <span className="text-studio-400">I/O</span> (Trim) · <span className="text-studio-400">←/→</span> (0.1s)
          </div>
        </div>
      </div>

      {/* 0.1s Precision Nudge Controls */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-2 border-t border-studio-800">
        {/* Start Trim Nudge */}
        <div className="flex items-center justify-between bg-studio-950 border border-studio-800 p-2.5 rounded">
          <div>
            <div className="text-[11px] font-mono text-studio-400">In-point (start)</div>
            <div className="text-sm font-mono font-medium text-studio-100 tabular-nums">
              {formatSec(trimStart)}
            </div>
          </div>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => nudgeTrim("start", -0.1)}
              className="px-2.5 py-1 bg-studio-800 hover:bg-studio-750 text-studio-200 rounded-md text-xs font-mono border border-studio-700 transition-all btn-tactile shadow-sm"
              title="Step backward 0.1s"
            >
              -0.1s
            </button>
            <button
              type="button"
              onClick={() => nudgeTrim("start", +0.1)}
              className="px-2.5 py-1 bg-studio-800 hover:bg-studio-750 text-studio-200 rounded-md text-xs font-mono border border-studio-700 transition-all btn-tactile shadow-sm"
              title="Step forward 0.1s"
            >
              +0.1s
            </button>
          </div>
        </div>

        {/* End Trim Nudge */}
        <div className="flex items-center justify-between bg-studio-950 border border-studio-800 p-2.5 rounded-lg shadow-sm">
          <div>
            <div className="text-[11px] font-mono text-studio-400">Out-point (end)</div>
            <div className="text-sm font-mono font-medium text-studio-100 tabular-nums">
              {formatSec(trimEnd)}
            </div>
          </div>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => nudgeTrim("end", -0.1)}
              className="px-2.5 py-1 bg-studio-800 hover:bg-studio-750 text-studio-200 rounded-md text-xs font-mono border border-studio-700 transition-all btn-tactile shadow-sm"
              title="Step backward 0.1s"
            >
              -0.1s
            </button>
            <button
              type="button"
              onClick={() => nudgeTrim("end", +0.1)}
              className="px-2.5 py-1 bg-studio-800 hover:bg-studio-750 text-studio-200 rounded-md text-xs font-mono border border-studio-700 transition-all btn-tactile shadow-sm"
              title="Step forward 0.1s"
            >
              +0.1s
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
