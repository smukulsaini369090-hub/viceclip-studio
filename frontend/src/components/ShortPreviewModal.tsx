"use client";

import {
  Download,
  ExternalLink,
  FileText,
  Film,
  Image as ImageIcon,
  Layers,
  X,
} from "lucide-react";
import type React from "react";
import { useEffect, useRef, useState } from "react";
import { getClipMediaUrls } from "@/lib/api";
import type { ClipCandidate } from "@/types";

interface ShortPreviewModalProps {
  clip: ClipCandidate | null;
  videoId: string | null;
  onClose: () => void;
  onOpenUploadKit?: (clip: ClipCandidate) => void;
}

export const ShortPreviewModal: React.FC<ShortPreviewModalProps> = ({
  clip,
  videoId,
  onClose,
  onOpenUploadKit,
}) => {
  const [variant, setVariant] = useState<"A" | "B">("A");
  const [videoError, setVideoError] = useState<string | null>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const closeBtnRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (clip !== undefined) {
      setVariant("A");
      setVideoError(null);
    }
  }, [clip]);

  // Accessible Escape + Tab focus trapping + focus restoration
  useEffect(() => {
    if (!clip) return;
    const prevFocus = document.activeElement as HTMLElement | null;
    closeBtnRef.current?.focus();

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
        return;
      }
      if (e.key === "Tab" && dialogRef.current) {
        const focusables = dialogRef.current.querySelectorAll<HTMLElement>(
          'a[href], button:not([disabled]), video[controls], [tabindex]:not([tabindex="-1"])'
        );
        if (focusables.length === 0) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
      prevFocus?.focus?.();
    };
  }, [clip, onClose]);

  if (!clip) return null;

  const media = getClipMediaUrls(clip, videoId);
  const hasVariantB = Boolean(media.previewBUrl && media.downloadBUrl);
  const activeVariant = variant === "B" && hasVariantB ? "B" : "A";
  const activeVideoUrl = activeVariant === "B" ? media.previewBUrl : media.previewAUrl;
  const activeDownloadUrl =
    activeVariant === "B" ? media.downloadBUrl : media.downloadAUrl;
  const activeBanner =
    activeVariant === "B"
      ? clip.top_banner_text_b || clip.banner_text_b
      : clip.top_banner_text_a || clip.banner_text_a;
  const durationLabel = (clip.end_sec - clip.start_sec).toFixed(1);

  return (
    <div
      className="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex items-center justify-center p-3 sm:p-5 overflow-y-auto"
      role="dialog"
      aria-modal="true"
      aria-label="Rendered short video preview"
    >
      <button
        type="button"
        aria-label="Close short video preview overlay"
        onClick={onClose}
        className="fixed inset-0 bg-transparent cursor-default"
      />
      <div
        ref={dialogRef}
        className="relative z-10 bg-studio-900 border border-studio-700/80 rounded-xl max-w-3xl w-full max-h-[92vh] flex flex-col overflow-hidden shadow-2xl ring-1 ring-white/5"
      >
        {/* Header */}
        <div className="flex items-center justify-between px-4 sm:px-5 py-3.5 border-b border-studio-800 gap-3">
          <div className="min-w-0">
            <h3 className="font-medium text-studio-100 text-sm tracking-tight flex items-center gap-2 flex-wrap">
              <Film className="w-4 h-4 text-tally-amber shrink-0" />
              <span>Rendered 9:16 short preview</span>
              <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-studio-800 text-studio-300 border border-studio-700">
                {clip.clip_id}
              </span>
            </h3>
            <p className="text-xs text-studio-400 mt-0.5 truncate">{clip.title_hook}</p>
          </div>

          <button
            type="button"
            ref={closeBtnRef}
            onClick={onClose}
            aria-label="Close short video preview"
            className="p-2 min-h-[40px] min-w-[40px] flex items-center justify-center rounded-lg bg-studio-800 hover:bg-studio-700 text-studio-400 hover:text-white transition-colors shrink-0"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Body */}
        <div className="p-4 sm:p-5 overflow-y-auto grid grid-cols-1 md:grid-cols-[minmax(220px,280px)_1fr] gap-5 items-start">
          {/* 9:16 Video Player */}
          <div className="flex flex-col items-center gap-2.5 w-full">
            <div className="relative w-full max-w-[280px] aspect-[9/16] bg-black rounded-xl overflow-hidden border border-studio-700 shadow-studio-card">
              {activeVideoUrl && !videoError ? (
                <video
                  key={activeVideoUrl}
                  src={activeVideoUrl}
                  poster={media.coverUrl || undefined}
                  controls
                  playsInline
                  loop
                  autoPlay
                  onError={() =>
                    setVideoError(
                      "Video stream could not load in the browser player. Verify the local backend worker is running on port 8000, or use the direct Download MP4 button."
                    )
                  }
                  className="w-full h-full object-contain bg-black"
                >
                  <track kind="captions" srcLang="en" label="English" />
                </video>
              ) : (
                <div className="w-full h-full flex flex-col items-center justify-center p-4 text-center gap-2 text-xs text-studio-300">
                  <Film className="w-7 h-7 text-studio-500" />
                  <p>{videoError || "Rendered MP4 file not found for this variant."}</p>
                </div>
              )}
            </div>
            <div className="text-[11px] font-metric text-studio-400">
              1080×1920 · 60fps NVENC · {durationLabel}s source span
            </div>
          </div>

          {/* Controls, Variant A/B Toggle & Direct Downloads */}
          <div className="flex flex-col gap-4 min-w-0">
            {/* Variant Switcher */}
            <div className="p-3.5 rounded-lg bg-studio-950 border border-studio-800 space-y-2.5">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <span className="text-xs font-mono text-studio-300 flex items-center gap-1.5 font-medium">
                  <Layers className="w-3.5 h-3.5 text-tally-amber" />
                  <span>Hook variant</span>
                </span>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => {
                      setVideoError(null);
                      setVariant("A");
                    }}
                    className={`px-3 py-1.5 min-h-[36px] rounded text-xs font-mono font-medium border transition-colors ${
                      activeVariant === "A"
                        ? "bg-tally-amber text-studio-950 border-tally-amber font-semibold"
                        : "bg-studio-800 text-studio-300 border-studio-700 hover:text-white"
                    }`}
                  >
                    Variant A
                  </button>
                  {hasVariantB && (
                    <button
                      type="button"
                      onClick={() => {
                        setVideoError(null);
                        setVariant("B");
                      }}
                      className={`px-3 py-1.5 min-h-[36px] rounded text-xs font-mono font-medium border transition-colors ${
                        activeVariant === "B"
                          ? "bg-tally-amber text-studio-950 border-tally-amber font-semibold"
                          : "bg-studio-800 text-studio-300 border-studio-700 hover:text-white"
                      }`}
                    >
                      Variant B
                    </button>
                  )}
                </div>
              </div>
              {activeBanner && (
                <div className="text-xs font-mono px-2.5 py-2 rounded bg-studio-900 border border-studio-800 text-studio-200">
                  <span className="text-studio-400 mr-1.5">Banner:</span>
                  {activeBanner}
                </div>
              )}
            </div>

            {/* Direct Download Actions */}
            <div className="p-3.5 rounded-lg bg-studio-950 border border-studio-800 space-y-2.5">
              <div className="text-xs font-mono text-studio-300 font-medium">
                Direct browser download
              </div>

              {activeDownloadUrl && (
                <a
                  href={activeDownloadUrl}
                  download={`${clip.clip_id}_variant_${activeVariant}.mp4`}
                  className="w-full min-h-[44px] px-4 py-2.5 rounded-lg bg-tally-emerald hover:bg-emerald-400 text-studio-950 font-mono text-xs font-semibold flex items-center justify-center gap-2 transition-all btn-tactile shadow-studio-raised"
                >
                  <Download className="w-4 h-4 shrink-0" />
                  <span>
                    Download {hasVariantB ? `Variant ${activeVariant}` : "Short"} (.mp4)
                  </span>
                </a>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {hasVariantB && media.downloadAUrl && media.downloadBUrl && (
                  <a
                    href={activeVariant === "A" ? media.downloadBUrl : media.downloadAUrl}
                    download={`${clip.clip_id}_variant_${activeVariant === "A" ? "B" : "A"}.mp4`}
                    className="min-h-[44px] px-3 py-2 rounded-lg bg-studio-850 hover:bg-studio-800 border border-studio-700 text-studio-200 hover:text-white font-mono text-xs flex items-center justify-center gap-1.5 transition-all btn-tactile"
                  >
                    <Download className="w-3.5 h-3.5 text-tally-amber shrink-0" />
                    <span>Download Variant {activeVariant === "A" ? "B" : "A"}</span>
                  </a>
                )}

                {media.coverDownloadUrl && (
                  <a
                    href={media.coverDownloadUrl}
                    download={`${clip.clip_id}_cover.png`}
                    className="min-h-[44px] px-3 py-2 rounded-lg bg-studio-850 hover:bg-studio-800 border border-studio-700 text-studio-200 hover:text-white font-mono text-xs flex items-center justify-center gap-1.5 transition-all btn-tactile"
                  >
                    <ImageIcon className="w-3.5 h-3.5 text-studio-400 shrink-0" />
                    <span>Download cover (.png)</span>
                  </a>
                )}
              </div>

              {activeVideoUrl && (
                <a
                  href={activeVideoUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="w-full min-h-[40px] px-3 py-2 rounded-lg bg-studio-900 hover:bg-studio-850 border border-studio-800 text-studio-300 hover:text-white font-mono text-xs flex items-center justify-center gap-1.5 transition-colors"
                >
                  <ExternalLink className="w-3.5 h-3.5 text-studio-400 shrink-0" />
                  <span>Open video stream in new tab</span>
                </a>
              )}
            </div>

            {/* Jump to Upload Kit */}
            {onOpenUploadKit && (
              <button
                type="button"
                onClick={() => onOpenUploadKit(clip)}
                className="w-full min-h-[44px] px-3.5 py-2 rounded-lg bg-studio-800 hover:bg-studio-750 border border-studio-700 text-studio-200 hover:text-white font-mono text-xs flex items-center justify-center gap-2 transition-all btn-tactile"
              >
                <FileText className="w-4 h-4 text-tally-amber shrink-0" />
                <span>Open upload kit metadata & hashtags</span>
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
