"use client";

import React, { useState } from "react";
import { Layout, Type, Shield, Heart, MessageCircle, Share2 } from "lucide-react";
import { ClipCandidate, CropOverride } from "@/types";

interface LayoutCaptionPlaygroundProps {
  activeClip: ClipCandidate | null;
  captionTheme: "vice_city_neon" | "rockstar_bold" | "clean_minimal";
  layoutMode?: "split" | "pure_916" | "blurred";
  onChangeTheme: (theme: "vice_city_neon" | "rockstar_bold" | "clean_minimal") => void;
  onChangeLayoutMode?: (mode: "split" | "pure_916" | "blurred") => void;
  onUpdateCrop: (crop: CropOverride) => void;
}

type SafeZonePlatform = "none" | "shorts" | "tiktok" | "reels";

export const LayoutCaptionPlayground: React.FC<LayoutCaptionPlaygroundProps> = ({
  activeClip,
  captionTheme,
  layoutMode: controlledLayoutMode,
  onChangeTheme,
  onChangeLayoutMode,
  onUpdateCrop,
}) => {
  const [localLayoutMode, setLocalLayoutMode] = useState<"split" | "pure_916" | "blurred">("split");
  const layoutMode = controlledLayoutMode ?? localLayoutMode;
  const setLayoutMode = (mode: "split" | "pure_916" | "blurred") => {
    setLocalLayoutMode(mode);
    onChangeLayoutMode?.(mode);
  };
  const [bannerVariant, setBannerVariant] = useState<"A" | "B">("A");
  const [safeZonePlatform, setSafeZonePlatform] = useState<SafeZonePlatform>("shorts");

  // Sample banner text
  const bannerTextA = activeClip?.top_banner_text_a || activeClip?.banner_text_a || "DID YOU SPOT THIS IN GTA 6?";
  const bannerTextB = activeClip?.top_banner_text_b || activeClip?.banner_text_b || "ROCKSTAR HID THIS IN TRAILER 1";
  const currentBanner = bannerVariant === "A" ? bannerTextA : bannerTextB;

  return (
    <div className="bg-studio-900 border border-studio-700/80 rounded-lg p-4 sm:p-5 flex flex-col gap-4 shadow-studio-card">
      <div className="flex flex-col xl:flex-row xl:items-center justify-between gap-3 pb-3 border-b border-studio-800">
        <div>
          <h2 className="font-medium text-studio-100 text-sm tracking-tight flex items-center gap-2">
            <Layout className="w-4 h-4 text-studio-400" />
            <span>Vertical canvas & framing</span>
          </h2>
          <p className="text-[11px] text-studio-400 mt-0.5">Real-time 9:16 vertical composition and subtitle preview</p>
        </div>

        {/* Layout Mode Selector */}
        <div className="flex items-center gap-1 bg-studio-950 border border-studio-800 p-1 rounded-lg text-[11px] font-mono shadow-sm self-start xl:self-auto">
          <button
            onClick={() => setLayoutMode("split")}
            className={`px-2.5 py-1 rounded-md transition-all btn-tactile whitespace-nowrap ${
              layoutMode === "split" ? "bg-studio-800 text-tally-amber font-medium shadow-studio-card" : "text-studio-400 hover:text-white"
            }`}
          >
            Split (35/65)
          </button>
          <button
            onClick={() => setLayoutMode("pure_916")}
            className={`px-2.5 py-1 rounded-md transition-all btn-tactile whitespace-nowrap ${
              layoutMode === "pure_916" ? "bg-studio-800 text-tally-amber font-medium shadow-studio-card" : "text-studio-400 hover:text-white"
            }`}
          >
            Pure 9:16
          </button>
          <button
            onClick={() => setLayoutMode("blurred")}
            className={`px-2.5 py-1 rounded-md transition-all btn-tactile whitespace-nowrap ${
              layoutMode === "blurred" ? "bg-studio-800 text-tally-amber font-medium shadow-studio-card" : "text-studio-400 hover:text-white"
            }`}
          >
            Blurred BG
          </button>
        </div>
      </div>

      <div className="flex flex-col sm:flex-row items-center sm:items-start gap-5 justify-center">
        {/* 9:16 Phone Canvas Preview + Hardware Bezel Meta */}
        <div className="flex flex-col items-center shrink-0">
          <div className="mb-2 flex items-center justify-center">
            <span className="text-[9.5px] font-mono text-studio-400 tracking-wider uppercase bg-studio-950 px-2.5 py-0.5 rounded-full border border-studio-800 whitespace-nowrap">
              9:16 · 1080x1920 · 60FPS NVENC
            </span>
          </div>

          <div className="relative w-[225px] h-[400px] bg-studio-950 rounded-2xl overflow-hidden border border-studio-700 shadow-2xl flex flex-col select-none ring-1 ring-white/5">
            {/* Hardware Camera Viewport Framing Marks */}
            <div className="absolute top-1.5 left-1.5 text-[10px] text-studio-500/40 font-mono pointer-events-none select-none z-10">⌜</div>
            <div className="absolute top-1.5 right-1.5 text-[10px] text-studio-500/40 font-mono pointer-events-none select-none z-10">⌝</div>
            <div className="absolute bottom-1.5 left-1.5 text-[10px] text-studio-500/40 font-mono pointer-events-none select-none z-10">⌞</div>
            <div className="absolute bottom-1.5 right-1.5 text-[10px] text-studio-500/40 font-mono pointer-events-none select-none z-10">⌟</div>

            {/* Top 3s Curiosity Banner Overlay */}
            <div
              className={`absolute z-30 transition-all ${
                safeZonePlatform !== "none"
                  ? "top-[68px] left-2.5 right-[48px]"
                  : "top-4 left-3 right-3"
              }`}
            >
              <div
                className={`p-1.5 rounded-lg text-center text-[9.5px] leading-tight font-mono font-medium tracking-wide shadow-md transition-all ${
                  captionTheme === "vice_city_neon"
                    ? "bg-studio-800/95 text-tally-amber border border-tally-amber/40 shadow-studio-card"
                    : captionTheme === "rockstar_bold"
                    ? "bg-studio-800/95 text-studio-100 border border-studio-600 font-bold"
                    : "bg-studio-900/90 text-studio-300 border border-studio-750"
                }`}
              >
                <div className="flex items-center justify-center gap-1 mb-0.5 text-[7.5px] opacity-80">
                  <span className="w-1.5 h-1.5 rounded-full bg-tally-amber animate-pulse" />
                  <span>HOOK TALLY 00:03.00</span>
                </div>
                <div className="line-clamp-2">{currentBanner}</div>
              </div>
            </div>

            {/* Canvas Framing Body */}
            {layoutMode === "split" ? (
              <>
                {/* Top 35% Facecam Region */}
                <div className="relative h-[35%] bg-studio-850 border-b border-studio-700/80 flex items-end justify-center pb-2 overflow-hidden">
                  <div className="text-[10px] font-mono text-studio-300 flex flex-col items-center leading-tight">
                    <span className="font-medium">Facecam (top 35%)</span>
                    <span className="text-[8.5px] text-studio-500">Auto-tracked crop</span>
                  </div>
                </div>

                {/* Bottom 65% Gameplay Region */}
                <div className="relative h-[65%] bg-studio-900 flex items-center justify-center pb-14 overflow-hidden">
                  <div className="text-[10.5px] font-mono text-studio-300 flex flex-col items-center gap-0.5">
                    <span className="font-medium">Gameplay (bottom 65%)</span>
                    <span className="text-[9px] text-studio-500">Center-tracked action</span>
                  </div>
                </div>
              </>
            ) : layoutMode === "blurred" ? (
              <div className="relative w-full h-full bg-studio-900 flex items-center justify-center p-2">
                <div className="w-full aspect-video bg-studio-800 border border-studio-700 rounded flex items-center justify-center text-[11px] font-mono text-studio-200">
                  16:9 Inset frame
                </div>
              </div>
            ) : (
              <div className="relative w-full h-full bg-studio-900 flex items-center justify-center">
                <div className="text-[11px] font-mono text-studio-300 flex flex-col items-center gap-0.5">
                  <span className="font-medium">Pure 9:16 crop</span>
                  <span className="text-[9px] text-studio-500">Centered 1080x1920</span>
                </div>
              </div>
            )}

            {/* Dynamic Caption Bursts in Protected Safe Zone */}
            <div
              className={`absolute bottom-[24%] z-30 flex flex-col items-center pointer-events-none transition-all ${
                safeZonePlatform !== "none" ? "left-2.5 right-[48px]" : "left-3 right-3"
              }`}
            >
              <div className="text-center font-medium text-[10.5px] tracking-wide whitespace-nowrap">
                {captionTheme === "vice_city_neon" && (
                  <div className="bg-black/80 px-2.5 py-1 rounded text-studio-200 font-mono border border-studio-700">
                    LOOK WHAT <span className="text-tally-amber font-bold">HAPPENS</span> NEXT
                  </div>
                )}
                {captionTheme === "rockstar_bold" && (
                  <div className="bg-black/85 px-2.5 py-1 rounded font-mono text-studio-100 font-bold border border-studio-600">
                    LOOK WHAT <span className="text-tally-amber underline">HAPPENS</span> NEXT
                  </div>
                )}
                {captionTheme === "clean_minimal" && (
                  <div className="text-studio-200 bg-studio-950/85 px-2.5 py-1 rounded border border-studio-800">
                    Look what <span className="text-studio-100 font-medium">happens</span> next
                  </div>
                )}
              </div>
            </div>

            {/* Platform Safe Zone Guide Overlay */}
            {safeZonePlatform !== "none" && (
              <div className="absolute inset-0 z-20 pointer-events-none select-none">
                {/* Header UI Area */}
                <div
                  className={`absolute top-0 left-0 right-0 border-b border-dashed border-red-400/40 bg-red-950/25 flex items-center justify-between px-3 text-[8px] font-mono text-red-300/90 ${
                    safeZonePlatform === "tiktok" ? "h-[14%]" : safeZonePlatform === "shorts" ? "h-[12%]" : "h-[10%]"
                  }`}
                >
                  <span>Header UI</span>
                  <span className="uppercase">{safeZonePlatform}</span>
                </div>

                {/* Right-Rail Engagement Buttons (Like, Comment, Share) */}
                <div
                  className={`absolute right-0 border-l border-dashed border-red-400/40 bg-red-950/25 flex flex-col items-center justify-center gap-2 text-[8px] font-mono text-red-300/90 py-2 ${
                    safeZonePlatform === "tiktok"
                      ? "top-[30%] bottom-[22%] w-[44px]"
                      : safeZonePlatform === "shorts"
                      ? "top-[36%] bottom-[16%] w-[40px]"
                      : "top-[40%] bottom-[18%] w-[38px]"
                  }`}
                >
                  <div className="w-5 h-5 rounded-full border border-red-400/40 bg-red-950/30 flex items-center justify-center text-red-300">
                    <Heart className="w-2.5 h-2.5" />
                  </div>
                  <div className="w-5 h-5 rounded-full border border-red-400/40 bg-red-950/30 flex items-center justify-center text-red-300">
                    <MessageCircle className="w-2.5 h-2.5" />
                  </div>
                  <div className="w-5 h-5 rounded-full border border-red-400/40 bg-red-950/30 flex items-center justify-center text-red-300">
                    <Share2 className="w-2.5 h-2.5" />
                  </div>
                  <span className="text-[6.5px] tracking-tighter opacity-75">UI RAIL</span>
                </div>

                {/* Bottom Metadata & Captions Danger Zone */}
                <div
                  className={`absolute bottom-0 left-0 right-0 border-t border-dashed border-red-400/40 bg-red-950/25 flex items-center justify-between px-2.5 text-[7.5px] font-mono text-red-300/90 ${
                    safeZonePlatform === "tiktok" ? "h-[22%]" : safeZonePlatform === "shorts" ? "h-[16%]" : "h-[18%]"
                  }`}
                >
                  <span>@creator · audio</span>
                  <span className="text-[7px] text-red-400/90">AVOID SUBS</span>
                </div>

                {/* Center Safe Canvas Rect */}
                <div
                  className="absolute border border-dashed border-tally-emerald/45 pointer-events-none rounded"
                  style={{
                    top: safeZonePlatform === "tiktok" ? "14%" : safeZonePlatform === "shorts" ? "12%" : "10%",
                    bottom: safeZonePlatform === "tiktok" ? "22%" : safeZonePlatform === "shorts" ? "16%" : "18%",
                    left: "8px",
                    right: safeZonePlatform === "tiktok" ? "46px" : safeZonePlatform === "shorts" ? "42px" : "40px",
                  }}
                >
                  <span className="absolute top-1 left-1.5 text-[6.5px] font-mono text-tally-emerald/90 font-medium tracking-wide">
                    SAFE CONTENT AREA
                  </span>
                </div>
              </div>
            )}

            {/* Simulated Controls Strip fallback when safe-zone off */}
            {safeZonePlatform === "none" && (
              <div className="absolute right-2 bottom-8 z-20 flex flex-col gap-2 items-center opacity-30">
                <div className="w-4 h-4 rounded-full bg-white/30" />
                <div className="w-4 h-4 rounded-full bg-white/30" />
                <div className="w-4 h-4 rounded-full bg-white/30" />
              </div>
            )}
          </div>
        </div>

        {/* Playground Controls Side Panel */}
        <div className="flex-1 w-full min-w-0 flex flex-col gap-3.5">
          {/* Platform Safe Zone Preview Selector */}
          <div className="bg-studio-950 border border-studio-800 p-3.5 rounded-lg shadow-sm">
            <div className="text-xs font-mono text-studio-400 mb-2 flex items-center justify-between gap-2 font-medium">
              <span className="flex items-center gap-1.5 whitespace-nowrap">
                <Shield className="w-3.5 h-3.5 text-studio-400" />
                <span>Safe zone preview</span>
              </span>
              {safeZonePlatform !== "none" ? (
                <span className="text-[10px] font-mono text-tally-emerald bg-tally-emerald/10 border border-tally-emerald/30 px-1.5 py-0.5 rounded whitespace-nowrap">
                  Active
                </span>
              ) : (
                <span className="text-[10px] font-mono text-studio-500 whitespace-nowrap">Off</span>
              )}
            </div>
            <div className="grid grid-cols-4 gap-1.5">
              {(
                [
                  { id: "none", label: "Off" },
                  { id: "shorts", label: "Shorts" },
                  { id: "tiktok", label: "TikTok" },
                  { id: "reels", label: "Reels" },
                ] as const
              ).map((plat) => (
                <button
                  key={plat.id}
                  onClick={() => setSafeZonePlatform(plat.id)}
                  className={`py-1.5 px-1.5 rounded-md text-[11px] font-mono border transition-all text-center btn-tactile whitespace-nowrap ${
                    safeZonePlatform === plat.id
                      ? "bg-studio-800 border-tally-amber text-tally-amber font-medium ring-1 ring-tally-amber/30 shadow-studio-card"
                      : "bg-studio-900 border-studio-800 text-studio-400 hover:text-white"
                  }`}
                >
                  {plat.label}
                </button>
              ))}
            </div>
            <p className="text-[10px] font-mono text-studio-500 mt-2">
              Prevents captions & hooks from being obscured by UI buttons or title bars.
            </p>
          </div>
          {/* Caption Theme Switcher */}
          <div className="bg-studio-950 border border-studio-800 p-3.5 rounded-lg shadow-sm">
            <div className="text-xs font-mono text-studio-400 mb-2.5 flex items-center gap-1.5 font-medium">
              <Type className="w-3.5 h-3.5 text-studio-500" />
              <span>Caption preset</span>
            </div>
            <div className="grid grid-cols-3 gap-1.5">
              <button
                onClick={() => onChangeTheme("vice_city_neon")}
                className={`py-2 px-1.5 rounded-md text-[11px] font-mono border transition-all text-center btn-tactile whitespace-nowrap ${
                  captionTheme === "vice_city_neon"
                    ? "bg-studio-800 border-tally-amber text-tally-amber font-medium ring-1 ring-tally-amber/30 shadow-studio-card"
                    : "bg-studio-900 border-studio-800 text-studio-400 hover:text-white"
                }`}
              >
                Vice Neon
              </button>
              <button
                onClick={() => onChangeTheme("rockstar_bold")}
                className={`py-2 px-1.5 rounded-md text-[11px] font-mono border transition-all text-center btn-tactile whitespace-nowrap ${
                  captionTheme === "rockstar_bold"
                    ? "bg-studio-800 border-tally-amber text-tally-amber font-medium ring-1 ring-tally-amber/30 shadow-studio-card"
                    : "bg-studio-900 border-studio-800 text-studio-400 hover:text-white"
                }`}
              >
                Rockstar Bold
              </button>
              <button
                onClick={() => onChangeTheme("clean_minimal")}
                className={`py-2 px-1.5 rounded-md text-[11px] font-mono border transition-all text-center btn-tactile whitespace-nowrap ${
                  captionTheme === "clean_minimal"
                    ? "bg-studio-800 border-tally-amber text-tally-amber font-medium ring-1 ring-tally-amber/30 shadow-studio-card"
                    : "bg-studio-900 border-studio-800 text-studio-400 hover:text-white"
                }`}
              >
                Clean Minimal
              </button>
            </div>
          </div>

          {/* Curiosity Banner Variant Switcher */}
          <div className="bg-studio-950 border border-studio-800 p-3.5 rounded-lg shadow-sm">
            <div className="text-xs font-mono text-studio-400 mb-2.5 flex flex-wrap items-center justify-between gap-2 font-medium">
              <span className="flex items-center gap-1.5 whitespace-nowrap">
                <Layout className="w-3.5 h-3.5 text-studio-500" />
                <span>3s hook banner</span>
              </span>
              <div className="flex gap-1.5">
                <button
                  onClick={() => setBannerVariant("A")}
                  className={`px-2 py-0.5 rounded-md text-[10px] font-mono transition-all btn-tactile whitespace-nowrap ${
                    bannerVariant === "A"
                      ? "bg-studio-800 text-tally-amber border border-tally-amber/40 font-medium shadow-studio-card"
                      : "bg-studio-900 text-studio-400 border border-studio-800"
                  }`}
                >
                  Variant A
                </button>
                <button
                  onClick={() => setBannerVariant("B")}
                  className={`px-2 py-0.5 rounded-md text-[10px] font-mono transition-all btn-tactile whitespace-nowrap ${
                    bannerVariant === "B"
                      ? "bg-studio-800 text-tally-amber border border-tally-amber/40 font-medium shadow-studio-card"
                      : "bg-studio-900 text-studio-400 border border-studio-800"
                  }`}
                >
                  Variant B
                </button>
              </div>
            </div>
            <div className="p-2.5 bg-studio-900 border border-studio-800 rounded text-xs font-mono text-studio-200">
              {currentBanner}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
