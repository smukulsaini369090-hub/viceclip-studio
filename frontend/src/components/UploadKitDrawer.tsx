"use client";

import {
  Check,
  Copy,
  Download,
  Eye,
  FolderOpen,
  Hash,
  MessageSquare,
  Type,
  X,
} from "lucide-react";
import type React from "react";
import { useEffect, useState } from "react";
import { useDialogFocusTrap } from "@/hooks/useDialogFocusTrap";
import { getClipMediaUrls, openOutputFolder } from "@/lib/api";
import type { ClipCandidate } from "@/types";

interface UploadKitDrawerProps {
  clip: ClipCandidate | null;
  videoId: string | null;
  onClose: () => void;
  onPreviewShort?: (clip: ClipCandidate) => void;
}

export const UploadKitDrawer: React.FC<UploadKitDrawerProps> = ({
  clip,
  videoId,
  onClose,
  onPreviewShort,
}) => {
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [coverFailed, setCoverFailed] = useState(false);
  const drawerRef = useDialogFocusTrap<HTMLDivElement>(Boolean(clip), onClose);

  useEffect(() => {
    setCoverFailed(false);
  }, [clip?.clip_id]);

  if (!clip) return null;

  let kit = clip.upload_kit;
  if ((!kit || Object.keys(kit).length === 0) && clip.upload_kit_json) {
    try {
      kit = JSON.parse(clip.upload_kit_json);
    } catch {
      kit = clip.upload_kit;
    }
  }
  const titles = kit?.titles && kit.titles.length > 0 ? kit.titles : [clip.title_hook];
  const hashtagsArray =
    kit?.hashtags && kit.hashtags.length > 0
      ? kit.hashtags
      : ["#GTA6", "#Shorts", "#GrandTheftAuto6"];
  const hashtags = hashtagsArray.join(" ");
  const pinnedComment =
    kit?.pinned_comment || "Did anyone else catch this secret detail in GTA 6?";
  const media = getClipMediaUrls(clip, videoId);
  const hasRenderedShort = clip.status === "completed" || Boolean(media.downloadAUrl);

  const copyToClipboard = async (text: string, key: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      setTimeout(() => setCopiedKey(null), 1800);
    } catch (err) {
      console.error("Failed to copy", err);
    }
  };

  const handleOpenFolder = async () => {
    try {
      await openOutputFolder(videoId || undefined, clip.clip_id);
    } catch (err) {
      console.error("Failed to open explorer", err);
    }
  };

  const handleDownloadBundle = () => {
    try {
      const bundleData = {
        clip_id: clip.clip_id,
        video_id: videoId,
        title_hook: clip.title_hook,
        virality_score: clip.virality_score,
        time_range: {
          start_sec: clip.start_sec,
          end_sec: clip.end_sec,
          duration_sec: Math.round((clip.end_sec - clip.start_sec) * 10) / 10,
        },
        metadata: {
          titles,
          hashtags: hashtagsArray,
          pinned_comment: pinnedComment,
        },
        banners: {
          variant_a: clip.top_banner_text_a || clip.banner_text_a || null,
          variant_b: clip.top_banner_text_b || clip.banner_text_b || null,
        },
        easter_egg_description: clip.easter_egg_description || null,
        exported_at: new Date().toISOString(),
        engine: "ViceClip Studio Broadcast Suite",
      };

      const blob = new Blob([JSON.stringify(bundleData, null, 2)], {
        type: "application/json",
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `viceclip_${clip.clip_id}_metadata.json`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    } catch (err) {
      console.error("Failed to export metadata bundle", err);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex justify-end"
      role="dialog"
      aria-modal="true"
      aria-label="Upload kit"
    >
      <button
        type="button"
        aria-label="Close upload kit overlay"
        onClick={onClose}
        className="fixed inset-0 bg-transparent cursor-default"
      />
      <div
        ref={drawerRef}
        className="relative z-10 w-full max-w-md bg-studio-900 border-l border-studio-700/80 shadow-2xl flex flex-col p-5 overflow-y-auto h-full"
      >
        {/* Drawer Header */}
        <div className="flex items-center justify-between pb-4 border-b border-studio-800">
          <div>
            <h3 className="font-medium text-studio-100 text-sm tracking-tight flex items-center gap-2">
              <span>Upload kit</span>
              <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-studio-800 text-studio-300 border border-studio-700">
                {clip.clip_id}
              </span>
            </h3>
            <p className="text-xs text-studio-400 mt-0.5">Optimized for YouTube Shorts distribution</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close upload kit"
            className="p-1.5 rounded bg-studio-800 hover:bg-studio-700 text-studio-400 hover:text-white transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

      <div className="py-4 space-y-5 flex-1">
        {/* Viral Title Options */}
        <div className="space-y-2">
          <div className="text-xs font-mono text-studio-300 flex items-center gap-1.5 font-medium">
            <Type className="w-3.5 h-3.5 text-studio-400" />
            <span>Headline variants</span>
          </div>
          {titles.map((title) => ({ id: `${clip.clip_id}-title-${title}`, text: title })).map((item) => (
            <div
              key={item.id}
              className="p-3 rounded bg-studio-950 border border-studio-800 flex items-center justify-between gap-2 group"
            >
              <span className="text-xs text-studio-200 line-clamp-2 leading-relaxed">{item.text}</span>
              <button
                type="button"
                onClick={() => copyToClipboard(item.text, item.id)}
                className="p-1.5 rounded bg-studio-850 hover:bg-studio-800 border border-studio-800 text-studio-400 hover:text-studio-200 shrink-0 transition-colors"
                title="Copy title"
              >
                {copiedKey === item.id ? (
                  <Check className="w-3.5 h-3.5 text-tally-emerald" />
                ) : (
                  <Copy className="w-3.5 h-3.5" />
                )}
              </button>
            </div>
          ))}
        </div>

        {/* Targeted GTA 6 Hashtags */}
        <div className="space-y-2">
          <div className="text-xs font-mono text-studio-300 flex items-center justify-between font-medium">
            <span className="flex items-center gap-1.5">
              <Hash className="w-3.5 h-3.5 text-studio-400" />
              <span>Targeted hashtags</span>
            </span>
            <button
              type="button"
              onClick={() => copyToClipboard(hashtags, "hashtags")}
              className="text-[11px] text-studio-400 hover:text-studio-200 flex items-center gap-1 font-mono transition-colors"
            >
              {copiedKey === "hashtags" ? (
                <>
                  <Check className="w-3 h-3 text-tally-emerald" />
                  <span>Copied</span>
                </>
              ) : (
                <>
                  <Copy className="w-3 h-3" />
                  <span>Copy all</span>
                </>
              )}
            </button>
          </div>
          <div className="p-3 rounded bg-studio-950 border border-studio-800 text-xs font-mono text-studio-300 leading-relaxed">
            {hashtags}
          </div>
        </div>

        {/* Debate-Sparking Pinned Comment */}
        <div className="space-y-2">
          <div className="text-xs font-mono text-studio-300 flex items-center justify-between font-medium">
            <span className="flex items-center gap-1.5">
              <MessageSquare className="w-3.5 h-3.5 text-studio-400" />
              <span>Pinned comment hook</span>
            </span>
            <button
              type="button"
              onClick={() => copyToClipboard(pinnedComment, "comment")}
              className="text-[11px] text-studio-400 hover:text-studio-200 flex items-center gap-1 font-mono transition-colors"
            >
              {copiedKey === "comment" ? (
                <>
                  <Check className="w-3 h-3 text-tally-emerald" />
                  <span>Copied</span>
                </>
              ) : (
                <>
                  <Copy className="w-3 h-3" />
                  <span>Copy</span>
                </>
              )}
            </button>
          </div>
          <div className="p-3 rounded bg-studio-950 border border-studio-800 text-xs text-studio-300 italic leading-relaxed">
            "{pinnedComment}"
          </div>
        </div>

        {/* Output Explorer & Export Actions */}
        <div className="pt-2 space-y-2.5">
          {hasRenderedShort && (
            <div className="p-3 rounded-lg bg-studio-950 border border-studio-800 space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <div className="text-[11px] font-mono text-studio-300 font-medium">
                  Rendered short video (1080×1920)
                </div>
                {media.coverDownloadUrl && (
                  <a
                    href={media.coverDownloadUrl}
                    download={`${clip.clip_id}_cover.png`}
                    className="text-[10px] font-mono text-tally-amber hover:underline"
                  >
                    Save cover (.png)
                  </a>
                )}
              </div>
              {media.coverUrl && !coverFailed ? (
                <div className="rounded-md overflow-hidden border border-studio-800 bg-black aspect-[9/16] max-h-44 w-24 mx-auto">
                  <img
                    src={media.coverUrl}
                    alt={`${clip.title_hook} cover frame`}
                    onError={() => setCoverFailed(true)}
                    className="w-full h-full object-cover"
                  />
                </div>
              ) : media.coverUrl ? (
                <div className="rounded-md border border-dashed border-studio-700 bg-studio-900/70 px-3 py-4 text-center text-[11px] font-mono text-studio-400">
                  Cover image unavailable on disk
                </div>
              ) : null}
              {onPreviewShort && (
                <button
                  type="button"
                  onClick={() => onPreviewShort(clip)}
                  className="w-full min-h-[42px] py-2 bg-tally-amber hover:bg-amber-400 text-studio-950 rounded-lg text-xs font-mono font-semibold flex items-center justify-center gap-2 transition-all btn-tactile shadow-studio-raised"
                >
                  <Eye className="w-4 h-4" />
                  <span>Preview 9:16 short</span>
                </button>
              )}
              {media.downloadAUrl && (
                <a
                  href={media.downloadAUrl}
                  download={`${clip.clip_id}_variant_A.mp4`}
                  className="w-full min-h-[42px] py-2 bg-tally-emerald hover:bg-emerald-400 text-studio-950 rounded-lg text-xs font-mono font-semibold flex items-center justify-center gap-2 transition-all btn-tactile shadow-studio-raised"
                >
                  <Download className="w-4 h-4" />
                  <span>Download {media.downloadBUrl ? "Variant A (.mp4)" : "Short (.mp4)"}</span>
                </a>
              )}
              {media.downloadBUrl && (
                <a
                  href={media.downloadBUrl}
                  download={`${clip.clip_id}_variant_B.mp4`}
                  className="w-full min-h-[40px] py-2 bg-studio-850 hover:bg-studio-800 border border-studio-700 text-studio-200 hover:text-white rounded-lg text-xs font-mono font-medium flex items-center justify-center gap-2 transition-all btn-tactile"
                >
                  <Download className="w-4 h-4 text-tally-amber" />
                  <span>Download Variant B (.mp4)</span>
                </a>
              )}
            </div>
          )}

          <button
            type="button"
            onClick={handleDownloadBundle}
            className="w-full py-2.5 bg-studio-800 hover:bg-studio-750 border border-tally-amber/40 hover:border-tally-amber text-tally-amber hover:text-white rounded-lg text-xs font-mono font-medium flex items-center justify-center gap-2 transition-all btn-tactile shadow-studio-card"
          >
            <Download className="w-4 h-4" />
            <span>Download metadata bundle (.json)</span>
          </button>

          <button
            type="button"
            onClick={handleOpenFolder}
            className="w-full py-2.5 bg-studio-850 hover:bg-studio-800 border border-studio-700 text-studio-300 hover:text-white rounded-lg text-xs font-mono font-medium flex items-center justify-center gap-2 transition-all btn-tactile shadow-sm"
          >
            <FolderOpen className="w-4 h-4 text-studio-400" />
            <span>Open output folder</span>
          </button>
        </div>
      </div>
    </div>
    </div>
  );
};
