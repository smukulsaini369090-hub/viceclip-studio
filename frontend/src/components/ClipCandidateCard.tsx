"use client";

import { CheckCircle, Download, Eye, FileText, Loader2, Play } from "lucide-react";
import type React from "react";
import { getClipMediaUrls } from "@/lib/api";
import type { ClipCandidate } from "@/types";

interface ClipCandidateCardProps {
  clip: ClipCandidate;
  videoId?: string | null;
  index: number;
  isActive: boolean;
  onSelect: () => void;
  onRender: () => void;
  onPreview: () => void;
  onOpenUploadKit: () => void;
  isRendering: boolean;
}

export const ClipCandidateCard: React.FC<ClipCandidateCardProps> = ({
  clip,
  videoId,
  index,
  isActive,
  onSelect,
  onRender,
  onPreview,
  onOpenUploadKit,
  isRendering,
}) => {
  const duration = (clip.end_sec - clip.start_sec).toFixed(1);

  // Compute composite and per-vector scores across fresh API & SQLite-cached shapes
  const v = clip.virality;
  const scoreVisualHook = Math.round(v?.three_second_visual_hook ?? clip.score_visual_hook ?? 0);
  const scoreReplayLoop = Math.round(v?.replay_loop_factor ?? clip.score_replay_loop ?? 0);
  const scoreDebateBait = Math.round(v?.debate_comment_bait_potential ?? clip.score_debate_bait ?? 0);
  const scorePayoffSpeed = Math.round(v?.payoff_speed ?? clip.score_payoff_speed ?? 0);
  const hasVectorScores =
    Boolean(v) ||
    clip.score_visual_hook !== undefined ||
    clip.score_replay_loop !== undefined ||
    clip.score_debate_bait !== undefined ||
    clip.score_payoff_speed !== undefined;
  const overallScore = hasVectorScores
    ? Math.round(
        scoreVisualHook * 0.3 +
          scoreReplayLoop * 0.25 +
          scoreDebateBait * 0.25 +
          scorePayoffSpeed * 0.2
      )
    : Math.round(clip.virality_score || 0);

  const isCompleted = clip.status === "completed";
  const isFailed = clip.status === "failed";
  const media = getClipMediaUrls(clip, videoId);
  const hasRenderedMedia = isCompleted || Boolean(media.downloadAUrl || media.previewAUrl);

  return (
    <div
      className={`p-4 rounded-xl border transition-all duration-150 flex flex-col gap-3 group hover:-translate-y-0.5 ${
        isActive
          ? "bg-studio-850 border-tally-amber shadow-studio-card ring-1 ring-tally-amber/30"
          : "bg-studio-900 border-studio-700/60 hover:border-studio-600 hover:bg-studio-850/80 shadow-studio-card"
      }`}
    >
      <button
        type="button"
        onClick={onSelect}
        className="w-full text-left flex flex-col gap-3 cursor-pointer"
      >
      {/* Card Header */}
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="w-6 h-6 rounded-md bg-studio-800 border border-studio-700 flex items-center justify-center font-mono text-xs font-medium text-studio-200 shadow-sm">
            #{index + 1}
          </span>
          <span className="text-xs font-mono px-2 py-0.5 rounded-md bg-studio-950 border border-studio-800 text-studio-300 tabular-nums">
            {duration}s
          </span>
          {clip.needs_easter_egg_zoom && (
            <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-tally-amber/10 border border-tally-amber/30 text-tally-amber font-medium">
              Zoom detail
            </span>
          )}
          {isFailed && !isRendering && (
            <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-rose-500/15 border border-rose-500/40 text-rose-300 font-medium">
              Failed
            </span>
          )}
        </div>

        {/* Overall Virality Score */}
        <div className={`flex items-center gap-1.5 px-2 py-0.5 rounded-md border text-xs font-mono font-medium tabular-nums ${
          overallScore >= 85
            ? "bg-tally-amber/10 border-tally-amber/40 text-tally-amber shadow-sm"
            : "bg-studio-950 border-studio-800 text-studio-100"
        }`}>
          <span className={`w-1.5 h-1.5 rounded-full ${overallScore >= 85 ? "bg-tally-amber animate-pulse" : "bg-studio-500"}`} />
          <span>{overallScore}</span>
          <span className="text-[10px] text-studio-500">/100</span>
        </div>
      </div>

      {/* Title Hook */}
      <h3 className="font-medium text-studio-100 text-sm leading-snug line-clamp-2 group-hover:text-white transition-colors">
        {clip.title_hook}
      </h3>

      {/* 4-Vector Virality Scorecard Bars */}
      <div className="grid grid-cols-2 gap-2.5 text-[10px] font-mono text-studio-400 pt-1">
        <div>
          <div className="flex justify-between mb-1">
            <span>Visual hook</span>
            <span className="text-studio-200 tabular-nums">{scoreVisualHook}%</span>
          </div>
          <div className="h-1 bg-studio-950 rounded-full overflow-hidden border border-studio-800/60">
            <div
              className="h-full bg-tally-amber transition-all duration-300"
              style={{ width: `${Math.min(100, scoreVisualHook)}%` }}
            />
          </div>
        </div>

        <div>
          <div className="flex justify-between mb-1">
            <span>Replay loop</span>
            <span className="text-studio-200 tabular-nums">{scoreReplayLoop}%</span>
          </div>
          <div className="h-1 bg-studio-950 rounded-full overflow-hidden border border-studio-800/60">
            <div
              className="h-full bg-tally-emerald transition-all duration-300"
              style={{ width: `${Math.min(100, scoreReplayLoop)}%` }}
            />
          </div>
        </div>

        <div>
          <div className="flex justify-between mb-1">
            <span>Debate bait</span>
            <span className="text-studio-200 tabular-nums">{scoreDebateBait}%</span>
          </div>
          <div className="h-1 bg-studio-950 rounded-full overflow-hidden border border-studio-800/60">
            <div
              className="h-full bg-sky-400 transition-all duration-300"
              style={{ width: `${Math.min(100, scoreDebateBait)}%` }}
            />
          </div>
        </div>

        <div>
          <div className="flex justify-between mb-1">
            <span>Payoff speed</span>
            <span className="text-studio-200 tabular-nums">{scorePayoffSpeed}%</span>
          </div>
          <div className="h-1 bg-studio-950 rounded-full overflow-hidden border border-studio-800/60">
            <div
              className="h-full bg-indigo-400 transition-all duration-300"
              style={{ width: `${Math.min(100, scorePayoffSpeed)}%` }}
            />
          </div>
        </div>
      </div>
      </button>

      {/* Action Footer */}
      <div className="pt-2.5 border-t border-studio-800 space-y-2">
        {hasRenderedMedia && !isRendering && (
          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onPreview();
              }}
              className="min-h-[38px] max-[900px]:min-h-[44px] px-2.5 py-1.5 rounded-md bg-tally-amber hover:bg-amber-400 text-studio-950 font-mono text-xs font-semibold transition-all flex items-center justify-center gap-1.5 btn-tactile shadow-studio-raised"
              title="Preview rendered 9:16 Short video"
            >
              <Eye className="w-3.5 h-3.5 shrink-0" />
              <span>Preview short</span>
            </button>

            <a
              href={media.downloadAUrl}
              download={`${clip.clip_id}_variant_A.mp4`}
              onClick={(e) => e.stopPropagation()}
              className="min-h-[38px] max-[900px]:min-h-[44px] px-2.5 py-1.5 rounded-md bg-tally-emerald hover:bg-emerald-400 text-studio-950 font-mono text-xs font-semibold transition-all flex items-center justify-center gap-1.5 btn-tactile shadow-studio-raised"
              title="Download rendered MP4 directly"
            >
              <Download className="w-3.5 h-3.5 shrink-0" />
              <span>Download MP4</span>
            </a>
          </div>
        )}

        <div className="flex items-center justify-between gap-2 flex-wrap">
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onOpenUploadKit();
            }}
            className="min-h-[36px] max-[900px]:min-h-[44px] px-2.5 py-1.5 rounded-md bg-studio-800 hover:bg-studio-750 border border-studio-700 text-studio-300 hover:text-white text-xs font-mono transition-colors flex items-center gap-1.5 btn-tactile shadow-sm"
            title="Open upload kit metadata & cover prompt"
          >
            <FileText className="w-3.5 h-3.5 text-studio-400" />
            <span>Upload kit</span>
          </button>

          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onRender();
            }}
            disabled={isRendering}
            className={`min-h-[36px] max-[900px]:min-h-[44px] px-3 py-1.5 rounded-md text-xs font-mono font-medium transition-all flex items-center gap-1.5 btn-tactile ${
              isCompleted
                ? "bg-studio-800 hover:bg-studio-750 border border-tally-emerald/40 text-tally-emerald"
                : isRendering
                ? "bg-studio-800 text-studio-400 cursor-wait border border-studio-700"
                : "bg-tally-amber hover:bg-amber-400 text-studio-950 shadow-studio-raised font-semibold"
            }`}
          >
            {isRendering ? (
              <>
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
                <span>Rendering...</span>
              </>
            ) : isCompleted ? (
              <>
                <CheckCircle className="w-3.5 h-3.5" />
                <span>Re-export</span>
              </>
            ) : isFailed ? (
              <>
                <Play className="w-3.5 h-3.5 fill-current" />
                <span>Retry render</span>
              </>
            ) : (
              <>
                <Play className="w-3.5 h-3.5 fill-current" />
                <span>Render short</span>
              </>
            )}
          </button>
        </div>
      </div>
    </div>
  );
};
