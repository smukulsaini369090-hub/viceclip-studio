"use client";

import {
  AlertCircle,
  AudioLines,
  Clock,
  FileVideo,
  Film,
  FolderOpen,
  HardDrive,
  Loader2,
  Play,
  RefreshCw,
  Upload,
  X,
} from "lucide-react";
import type React from "react";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  pickLocalVideoNative,
  resolveAuthMediaUrl,
  uploadLocalFileChunked,
} from "@/lib/api";
import type { ContentPreset, LocalSelection } from "@/types";

const ACCEPTED_EXTENSIONS = [".mp4", ".mkv", ".mov", ".webm", ".avi", ".flv", ".ts", ".m4v"];
const ACCEPT_ATTR = ACCEPTED_EXTENSIONS.join(",");

const CONTENT_PRESETS: Array<{ value: ContentPreset; label: string; hint: string }> = [
  { value: "auto", label: "Auto", hint: "Balanced highlight detection" },
  { value: "gaming", label: "Gaming Highlights", hint: "Clutches, kills, reactions" },
  { value: "podcast", label: "Podcast", hint: "Hot takes & storytelling peaks" },
  { value: "vlog", label: "Vlog", hint: "Action shifts & funny beats" },
  { value: "tutorial", label: "Tutorial", hint: "Aha moments & key tips" },
];

interface LocalVideoPanelProps {
  localPickerAvailable: boolean;
  pickerLabel?: string;
  selection: LocalSelection | null;
  setSelection: (sel: LocalSelection | null) => void;
  audioTrackMode: string;
  setAudioTrackMode: (mode: string) => void;
  contentPreset: ContentPreset;
  setContentPreset: (preset: ContentPreset) => void;
  userContextHint: string;
  setUserContextHint: (hint: string) => void;
  onAnalyzeLocal: () => void;
  isAnalyzing: boolean;
}

function formatFileSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 MB";
  const gb = bytes / (1024 * 1024 * 1024);
  if (gb >= 1) return `${gb.toFixed(2)} GB`;
  const mb = bytes / (1024 * 1024);
  if (mb >= 1) return `${mb.toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function formatDuration(sec: number): string {
  const safe = Math.max(0, Math.floor(sec || 0));
  const hrs = Math.floor(safe / 3600);
  const mins = Math.floor((safe % 3600) / 60);
  const rem = safe % 60;
  if (hrs > 0) {
    return `${hrs}:${mins.toString().padStart(2, "0")}:${rem.toString().padStart(2, "0")}`;
  }
  return `${mins}:${rem.toString().padStart(2, "0")}`;
}

function isSupportedVideoFile(fileName: string): boolean {
  const lower = fileName.toLowerCase();
  return ACCEPTED_EXTENSIONS.some((ext) => lower.endsWith(ext));
}

export const LocalVideoPanel: React.FC<LocalVideoPanelProps> = ({
  localPickerAvailable,
  pickerLabel = "Choose from File Explorer (Instant — No Copy)",
  selection,
  setSelection,
  audioTrackMode,
  setAudioTrackMode,
  contentPreset,
  setContentPreset,
  userContextHint,
  setUserContextHint,
  onAnalyzeLocal,
  isAnalyzing,
}) => {
  const fileInputRef = useRef<HTMLInputElement>(null);
  const abortRef = useRef<AbortController | null>(null);
  const activeUploadIdRef = useRef<string | null>(null);

  const [isPickingNative, setIsPickingNative] = useState(false);
  const [isDragging, setIsDragging] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [uploadedBytes, setUploadedBytes] = useState(0);
  const [totalBytes, setTotalBytes] = useState(0);
  const [uploadingFileName, setUploadingFileName] = useState("");
  const [localError, setLocalError] = useState<string | null>(null);
  const [thumbFailed, setThumbFailed] = useState(false);

  useEffect(() => {
    setThumbFailed(false);
  }, [selection?.selection_token, selection?.preview_url]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  const handleNativePick = async () => {
    if (isPickingNative || isUploading || isAnalyzing) return;
    setLocalError(null);
    setIsPickingNative(true);
    try {
      const res = await pickLocalVideoNative();
      if (!res.cancelled) {
        setSelection({
          selection_token: res.selection_token,
          video_id: res.video_id,
          filename: res.filename,
          storage_mode: res.storage_mode,
          size_bytes: res.size_bytes,
          media_metadata: res.media_metadata,
          preview_url: res.preview_url,
        });
        setAudioTrackMode("auto_mix");
      }
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Could not open File Explorer picker.";
      setLocalError(msg);
    } finally {
      setIsPickingNative(false);
    }
  };

  const startChunkedUpload = useCallback(
    async (file: File) => {
      if (!isSupportedVideoFile(file.name)) {
        setLocalError(
          `Unsupported file format. Choose one of: ${ACCEPTED_EXTENSIONS.join(", ")}`
        );
        return;
      }
      if (file.size <= 0) {
        setLocalError("The selected file is empty. Choose a valid video recording.");
        return;
      }

      setLocalError(null);
      setIsUploading(true);
      setUploadingFileName(file.name);
      setUploadedBytes(0);
      setTotalBytes(file.size);

      const controller = new AbortController();
      abortRef.current = controller;
      activeUploadIdRef.current = null;

      try {
        const sel = await uploadLocalFileChunked(file, {
          signal: controller.signal,
          onSessionReady: (uid) => {
            activeUploadIdRef.current = uid;
          },
          onProgress: (done, total) => {
            setUploadedBytes(done);
            setTotalBytes(total);
          },
        });
        if (!controller.signal.aborted) {
          setSelection(sel);
          setAudioTrackMode("auto_mix");
        }
      } catch (err: unknown) {
        if (err instanceof DOMException && err.name === "AbortError") {
          setLocalError(null);
        } else {
          const msg = err instanceof Error ? err.message : "Upload failed. Check connection and try again.";
          setLocalError(msg);
        }
      } finally {
        setIsUploading(false);
        abortRef.current = null;
        activeUploadIdRef.current = null;
      }
    },
    [setAudioTrackMode, setSelection]
  );

  const handleCancelUpload = () => {
    // Abort triggers single-owner cancelLocalUpload cleanup inside uploadLocalFileChunked
    abortRef.current?.abort();
    activeUploadIdRef.current = null;
    setIsUploading(false);
    setUploadedBytes(0);
    setTotalBytes(0);
    setUploadingFileName("");
  };

  const handleFileInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (file) {
      void startChunkedUpload(file);
    }
  };

  const handleDrop = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
    if (isUploading || isAnalyzing) return;
    const file = e.dataTransfer.files?.[0];
    if (file) {
      void startChunkedUpload(file);
    }
  };

  const uploadPct =
    totalBytes > 0 ? Math.min(100, Math.round((uploadedBytes / totalBytes) * 100)) : 0;

  const previewImgUrl = selection?.preview_url
    ? resolveAuthMediaUrl(selection.preview_url)
    : "";

  const tracks = selection?.media_metadata.audio_tracks || [];

  return (
    <div className="space-y-3.5">
      <input
        ref={fileInputRef}
        type="file"
        accept={ACCEPT_ATTR}
        onChange={handleFileInputChange}
        className="hidden"
        aria-label="Choose local video file to upload"
      />

      {localError && (
        <div
          role="alert"
          className="p-2.5 rounded-lg bg-studio-950 border border-tally-red/50 text-tally-red text-xs font-mono flex items-start gap-2"
        >
          <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
          <span className="flex-1 break-words">{localError}</span>
          <button
            type="button"
            onClick={() => setLocalError(null)}
            aria-label="Dismiss local video error"
            className="text-studio-400 hover:text-white transition-colors"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {/* Picker & Dropzone when no file is loaded yet */}
      {!selection && !isUploading && (
        <div className="space-y-3">
          {localPickerAvailable && (
            <button
              type="button"
              onClick={handleNativePick}
              disabled={isPickingNative || isAnalyzing}
              className="w-full min-h-[44px] px-4 py-2.5 rounded-lg bg-tally-emerald hover:bg-emerald-400 disabled:opacity-50 text-studio-950 font-semibold text-xs font-mono transition-colors flex items-center justify-center gap-2 shadow-studio-raised focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-tally-emerald/70"
            >
              {isPickingNative ? (
                <>
                  <Loader2 className="w-4 h-4 animate-spin" />
                  <span>{pickerLabel.includes("Finder") ? "Opening Finder…" : "Opening File Explorer…"}</span>
                </>
              ) : (
                <>
                  <FolderOpen className="w-4 h-4 shrink-0" />
                  <span>{pickerLabel}</span>
                </>
              )}
            </button>
          )}

          <div
            onDragOver={(e) => {
              e.preventDefault();
              setIsDragging(true);
            }}
            onDragLeave={() => setIsDragging(false)}
            onDrop={handleDrop}
            className={`rounded-lg border border-dashed p-5 text-center transition-colors ${
              isDragging
                ? "border-tally-amber bg-studio-900"
                : "border-studio-600 bg-studio-950 hover:border-studio-400"
            }`}
          >
            <div className="flex flex-col items-center gap-2">
              <div className="w-9 h-9 rounded-lg bg-studio-800 border border-studio-600 flex items-center justify-center text-studio-300">
                <Upload className="w-4 h-4" />
              </div>
              <div className="text-xs text-studio-200 font-medium">
                {localPickerAvailable
                  ? "Or drag & drop a video file for chunked workspace upload"
                  : "Drag & drop a video file here"}
              </div>
              <p className="text-[11px] font-mono text-studio-400">
                Supports MP4, MKV, MOV, WEBM, AVI, TS, FLV, M4V (8 MB resumable chunks)
              </p>
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                disabled={isAnalyzing || isPickingNative}
                className="mt-1 min-h-[36px] px-3.5 py-1.5 rounded-md bg-studio-800 hover:bg-studio-700 border border-studio-600 text-xs font-mono text-studio-100 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-studio-400"
              >
                Browse video file
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Chunked Upload Progress Bar */}
      {isUploading && (
        <div className="rounded-lg border border-studio-600 bg-studio-950 p-4 space-y-2.5">
          <div className="flex items-center justify-between gap-2 text-xs font-mono">
            <div className="flex items-center gap-2 min-w-0 text-studio-100">
              <Loader2 className="w-3.5 h-3.5 animate-spin text-tally-amber shrink-0" />
              <span className="truncate">{uploadingFileName}</span>
            </div>
            <span className="text-tally-amber tabular-nums shrink-0">{uploadPct}%</span>
          </div>
          <div className="w-full h-2 rounded-full bg-studio-800 overflow-hidden">
            <div
              className="h-full bg-tally-amber transition-[width] duration-200"
              style={{ width: `${uploadPct}%` }}
            />
          </div>
          <div className="flex items-center justify-between gap-2 text-[11px] font-mono text-studio-400">
            <span className="tabular-nums">
              {formatFileSize(uploadedBytes)} / {formatFileSize(totalBytes)}
            </span>
            <button
              type="button"
              onClick={handleCancelUpload}
              className="px-2.5 py-1 rounded bg-studio-800 hover:bg-studio-700 border border-studio-600 text-studio-200 hover:text-white transition-colors"
            >
              Cancel Upload
            </button>
          </div>
        </div>
      )}

      {/* Loaded Video Preview Card + Preset & Audio Controls */}
      {selection && !isUploading && (
        <div className="rounded-lg border border-studio-600 bg-studio-950 p-3.5 space-y-3.5">
          <div className="flex flex-col sm:flex-row gap-3.5 items-start">
            {/* Thumbnail */}
            <div className="w-full sm:w-44 aspect-video rounded-md overflow-hidden bg-studio-900 border border-studio-700 shrink-0 flex items-center justify-center">
              {previewImgUrl && !thumbFailed ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={previewImgUrl}
                  alt={`Preview frame from ${selection.filename}`}
                  width={320}
                  height={180}
                  onError={() => setThumbFailed(true)}
                  className="w-full h-full object-cover"
                />
              ) : (
                <Film className="w-6 h-6 text-studio-500" />
              )}
            </div>

            {/* Metadata */}
            <div className="flex-1 min-w-0 w-full space-y-2">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="text-xs font-medium text-studio-100 truncate max-w-full flex items-center gap-1.5">
                      <FileVideo className="w-3.5 h-3.5 text-tally-amber shrink-0" />
                      <span className="truncate">{selection.filename}</span>
                    </span>
                    <span
                      className={`px-1.5 py-0.5 rounded text-[10px] font-mono border ${
                        selection.storage_mode === "reference"
                          ? "bg-tally-emerald/15 border-tally-emerald/50 text-tally-emerald"
                          : "bg-tally-amber/15 border-tally-amber/50 text-tally-amber"
                      }`}
                    >
                      {selection.storage_mode === "reference" ? "Zero-Copy Reference" : "Uploaded"}
                    </span>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setSelection(null);
                    setLocalError(null);
                  }}
                  disabled={isAnalyzing}
                  className="px-2 py-1 rounded bg-studio-800 hover:bg-studio-700 border border-studio-600 text-[11px] font-mono text-studio-300 hover:text-white transition-colors flex items-center gap-1 shrink-0 disabled:opacity-40"
                >
                  <RefreshCw className="w-3 h-3" />
                  <span>Change</span>
                </button>
              </div>

              <div className="flex flex-wrap items-center gap-2 text-[11px] font-mono text-studio-300">
                <span className="px-2 py-0.5 rounded bg-studio-900 border border-studio-700 tabular-nums">
                  {selection.media_metadata.width}×{selection.media_metadata.height}
                </span>
                <span className="px-2 py-0.5 rounded bg-studio-900 border border-studio-700 tabular-nums">
                  {Math.round(selection.media_metadata.fps * 10) / 10} fps
                </span>
                {selection.media_metadata.is_vfr && (
                  <span className="px-2 py-0.5 rounded bg-tally-amber/15 border border-tally-amber/50 text-tally-amber">
                    VFR auto-fix
                  </span>
                )}
                <span className="px-2 py-0.5 rounded bg-studio-900 border border-studio-700 flex items-center gap-1 tabular-nums">
                  <HardDrive className="w-3 h-3 text-studio-400" />
                  {formatFileSize(selection.size_bytes)}
                </span>
                <span className="px-2 py-0.5 rounded bg-studio-900 border border-studio-700 flex items-center gap-1 tabular-nums">
                  <Clock className="w-3 h-3 text-studio-400" />
                  {formatDuration(selection.media_metadata.duration_sec)}
                </span>
                {tracks.length === 0 && (
                  <span className="px-2 py-0.5 rounded bg-studio-900 border border-studio-700 text-studio-400">
                    Silent (no audio track)
                  </span>
                )}
              </div>
            </div>
          </div>

          {/* Smart Multi-Track Audio Selector (shown only when > 1 track) */}
          {tracks.length > 1 && (
            <div className="pt-2.5 border-t border-studio-800 flex flex-col sm:flex-row sm:items-center gap-2">
              <label
                htmlFor="local-audio-track-select"
                className="text-[11px] font-mono text-studio-300 flex items-center gap-1.5 whitespace-nowrap shrink-0"
              >
                <AudioLines className="w-3.5 h-3.5 text-tally-amber" />
                <span>Audio track ({tracks.length} detected):</span>
              </label>
              <select
                id="local-audio-track-select"
                value={audioTrackMode}
                onChange={(e) => setAudioTrackMode(e.target.value)}
                disabled={isAnalyzing}
                className="flex-1 min-w-0 min-h-[38px] bg-studio-900 border border-studio-600 focus:border-tally-amber rounded-md px-2.5 py-1.5 text-xs font-mono text-studio-100 outline-none"
              >
                <option value="auto_mix">Auto-Mix All Tracks (Recommended)</option>
                {tracks.map((t) => {
                  const extras = [t.codec, `${t.channels}ch`, t.language, t.title]
                    .filter(Boolean)
                    .join(" · ");
                  return (
                    <option key={t.index} value={String(t.index)}>
                      Track {t.index + 1}
                      {extras ? ` (${extras})` : ""}
                    </option>
                  );
                })}
              </select>
            </div>
          )}

          {/* Content Preset Pills */}
          <div className="pt-2.5 border-t border-studio-800 space-y-2">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[11px] font-mono text-studio-400 mr-1">Content preset:</span>
              {CONTENT_PRESETS.map((preset) => {
                const active = contentPreset === preset.value;
                return (
                  <button
                    key={preset.value}
                    type="button"
                    disabled={isAnalyzing}
                    onClick={() => setContentPreset(preset.value)}
                    title={preset.hint}
                    className={`min-h-[32px] px-2.5 py-1 rounded-md text-[11px] font-mono border transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-tally-amber/60 ${
                      active
                        ? "bg-tally-amber/15 border-tally-amber/60 text-tally-amber font-medium"
                        : "bg-studio-900 border-studio-700 text-studio-300 hover:border-studio-500 hover:text-studio-100"
                    }`}
                  >
                    {preset.label}
                  </button>
                );
              })}
            </div>

            {/* Optional Focus Hint + Start Analysis */}
            <div className="flex flex-col sm:flex-row gap-2.5">
              <input
                type="text"
                value={userContextHint}
                onChange={(e) => setUserContextHint(e.target.value)}
                maxLength={500}
                disabled={isAnalyzing}
                placeholder="Optional AI hint: e.g., focus on clutches, rage moments, best jokes..."
                className="flex-1 min-h-[40px] bg-studio-900 border border-studio-600 focus:border-studio-400 rounded-lg px-3 py-2 text-xs font-mono text-studio-100 placeholder-studio-400 outline-none transition-colors disabled:opacity-50"
              />
              <button
                type="button"
                onClick={onAnalyzeLocal}
                disabled={isAnalyzing}
                className="min-h-[40px] px-5 py-2 bg-studio-100 hover:bg-white disabled:opacity-40 text-studio-950 font-medium text-xs rounded-lg transition-colors flex items-center justify-center gap-2 shadow-studio-raised disabled:shadow-none whitespace-nowrap focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-studio-100"
              >
                {isAnalyzing ? (
                  <>
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    <span>Analyzing…</span>
                  </>
                ) : (
                  <>
                    <Play className="w-3.5 h-3.5 fill-current" />
                    <span>Start Analysis</span>
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
