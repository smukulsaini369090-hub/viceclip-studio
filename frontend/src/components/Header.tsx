"use client";

import { Cpu, FolderOpen, HardDrive, Keyboard, ListVideo, Settings, Sparkles } from "lucide-react";
import type React from "react";
import { openOutputFolder } from "@/lib/api";
import type { SystemStatus } from "@/types";

interface HeaderProps {
  systemStatus: SystemStatus | null;
  isBackendOnline?: boolean;
  vramUsedMb: number;
  vramTotalMb: number;
  activeView?: "overview" | "studio";
  onToggleView?: () => void;
  onOpenSettings: () => void;
  onOpenBatchQueue: () => void;
  onOpenRetentionVault: () => void;
  onOpenCache: () => void;
  onOpenShortcuts?: () => void;
  onWorkerNotice?: (msg: string) => void;
}

export const Header: React.FC<HeaderProps> = ({
  systemStatus,
  isBackendOnline = true,
  vramUsedMb,
  vramTotalMb,
  activeView = "studio",
  onToggleView,
  onOpenSettings,
  onOpenBatchQueue,
  onOpenRetentionVault,
  onOpenCache,
  onOpenShortcuts,
  onWorkerNotice,
}) => {
  const vramPct = vramTotalMb > 0 ? Math.round((vramUsedMb / vramTotalMb) * 100) : 0;
  const isDetectingStatus = isBackendOnline && systemStatus === null;
  const isNvenc = systemStatus?.encoder === "h264_nvenc";
  const hasTelemetry = Boolean(systemStatus) || isBackendOnline;
  const modeTag = systemStatus?.worker_mode === "cloud" ? "Cloud" : "Local";

  const handleOpenExplorer = async () => {
    try {
      const res = await openOutputFolder();
      if (res.hosted && res.message) {
        onWorkerNotice?.(res.message);
      }
    } catch (err) {
      console.error("Failed to open explorer", err);
    }
  };

  return (
    <header className="sticky top-0 z-40 bg-studio-900/95 backdrop-blur-md border-b border-studio-600 px-3 sm:px-4 py-2.5 flex flex-wrap items-center justify-between gap-2.5">
      {/* Brand Identity */}
      <div className="flex items-center gap-2.5 sm:gap-3 min-w-0">
        <div className="w-8 h-8 rounded-lg bg-studio-700 border border-studio-600 flex items-center justify-center font-mono font-bold text-studio-100 text-xs shadow-studio-card relative shrink-0">
          <span>VC</span>
          <span className="absolute -top-0.5 -right-0.5 w-2 h-2 rounded-full bg-tally-amber animate-pulse shadow-sm" />
        </div>
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <h1 className="font-medium tracking-tight text-studio-100 text-sm whitespace-nowrap">ViceClip Studio</h1>
            <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-studio-700 text-studio-300 border border-studio-600 whitespace-nowrap shrink-0">
              GTA 6
            </span>
          </div>
          <p className="text-[11px] text-studio-400 truncate">Local-first AI clipping workstation</p>
        </div>
      </div>

      {/* Hardware Telemetry Strip */}
      <div className="hidden lg:flex items-center gap-3.5 bg-studio-800 border border-studio-600 px-3 py-1.5 rounded-lg text-xs shadow-studio-card">
        {/* Encoder Pill */}
        <div className="flex items-center gap-1.5 font-mono text-[11px]">
          <span
            className={`w-1.5 h-1.5 rounded-full ${
              !hasTelemetry
                ? "bg-tally-red"
                : isDetectingStatus
                ? "bg-tally-amber animate-pulse"
                : isNvenc
                ? "bg-tally-emerald"
                : "bg-tally-amber"
            }`}
          />
          <span className="text-studio-400">Encoder:</span>
          <span className="text-studio-200 font-medium">
            {!hasTelemetry
              ? "Worker offline"
              : isDetectingStatus
              ? "Detecting GPU..."
              : isNvenc
              ? `NVENC (${modeTag})`
              : `x264 CPU (${modeTag})`}
          </span>
        </div>

        <div className="h-3 w-[1px] bg-studio-600" />

        {/* VRAM Meter */}
        <div className="flex items-center gap-2 font-mono text-[11px]">
          <span className="text-studio-400">VRAM:</span>
          <span className="tabular-nums text-studio-200">
            {vramUsedMb} <span className="text-studio-400">/ {vramTotalMb} MB</span>
          </span>
          <div className="w-14 h-1.5 bg-studio-950 rounded-full overflow-hidden border border-studio-600">
            <div
              className="h-full bg-tally-amber transition-all duration-300"
              style={{ width: `${Math.min(100, vramPct)}%` }}
            />
          </div>
          <span className="tabular-nums text-[10px] text-studio-400">
            {vramPct}%
          </span>
        </div>
      </div>

      {/* Action Controls */}
      <div className="flex items-center justify-between sm:justify-end gap-1.5 w-full sm:w-auto flex-wrap">
        {onToggleView && (
          <button
            type="button"
            onClick={onToggleView}
            className="px-2.5 py-1.5 rounded-lg bg-studio-800 hover:bg-studio-700 border border-tally-amber/40 text-tally-amber hover:text-amber-300 transition-all text-xs font-mono flex items-center gap-1.5 shadow-studio-card btn-tactile"
            title={activeView === "overview" ? "Switch to Studio Workspace" : "View Product Overview & Downloads"}
          >
            <span>{activeView === "overview" ? "Open Studio" : "Overview & Download"}</span>
          </button>
        )}
        <button
          type="button"
          onClick={handleOpenExplorer}
          className="px-2.5 py-1.5 rounded-lg bg-studio-800 hover:bg-studio-700 border border-studio-600 text-studio-300 hover:text-studio-100 transition-all text-xs flex items-center gap-1.5 shadow-studio-card btn-tactile"
          title="Open Output Folder in Windows Explorer"
          aria-label="Open output folder"
        >
          <FolderOpen className="w-3.5 h-3.5 text-studio-400" />
          <span className="hidden sm:inline">Outputs</span>
        </button>

        <button
          type="button"
          onClick={onOpenCache}
          className="px-2.5 py-1.5 rounded-lg bg-studio-800 hover:bg-studio-700 border border-studio-600 text-studio-300 hover:text-studio-100 transition-all text-xs flex items-center gap-1.5 shadow-studio-card btn-tactile"
          title="SQLite Smart Cache Library"
          aria-label="Open SQLite Smart Cache library"
        >
          <HardDrive className="w-3.5 h-3.5 text-studio-400" />
          <span className="hidden sm:inline">Cache</span>
        </button>

        <button
          type="button"
          onClick={onOpenBatchQueue}
          className="px-2.5 py-1.5 rounded-lg bg-studio-800 hover:bg-studio-700 border border-studio-600 text-studio-300 hover:text-studio-100 transition-all text-xs flex items-center gap-1.5 shadow-studio-card btn-tactile"
          title="Batch Watchlist Queue"
          aria-label="Open batch queue"
        >
          <ListVideo className="w-3.5 h-3.5 text-studio-400" />
          <span className="hidden sm:inline">Batch Queue</span>
        </button>

        <button
          type="button"
          onClick={onOpenRetentionVault}
          className="px-2.5 py-1.5 rounded-lg bg-studio-800 hover:bg-studio-700 border border-studio-600 text-studio-300 hover:text-studio-100 transition-all text-xs flex items-center gap-1.5 shadow-studio-card btn-tactile"
          title="Self-Learning Retention Vault"
          aria-label="Open retention vault"
        >
          <Sparkles className="w-3.5 h-3.5 text-studio-400" />
          <span className="hidden sm:inline">Vault</span>
        </button>

        {onOpenShortcuts && (
          <button
            type="button"
            onClick={onOpenShortcuts}
            className="p-1.5 rounded-lg bg-studio-800 hover:bg-studio-700 border border-studio-600 text-studio-400 hover:text-studio-100 transition-all shadow-studio-card btn-tactile"
            title="Keyboard Shortcuts (?)"
            aria-label="Open keyboard shortcuts"
          >
            <Keyboard className="w-4 h-4" />
          </button>
        )}

        <button
          type="button"
          onClick={onOpenSettings}
          className="p-1.5 rounded-lg bg-studio-800 hover:bg-studio-700 border border-studio-600 text-studio-400 hover:text-studio-100 transition-all shadow-studio-card btn-tactile"
          title="Settings & Hardware Diagnostics"
          aria-label="Open settings and hardware diagnostics"
        >
          <Settings className="w-4 h-4" />
        </button>
      </div>
    </header>
  );
};
