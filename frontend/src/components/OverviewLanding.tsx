"use client";

import {
  ArrowRight,
  CheckCircle2,
  Cloud,
  Cpu,
  Download,
  ExternalLink,
  Film,
  Flame,
  Laptop,
  Loader2,
  Package,
  ShieldCheck,
  Sliders,
  Terminal,
} from "lucide-react";
import type React from "react";
import { useState } from "react";
import {
  CHECKSUMS_URL,
  DEFAULT_LOCAL_WORKER_URL,
  PORTABLE_ZIP_URL,
  RELEASES_PAGE_URL,
  WINDOWS_INSTALLER_URL,
} from "@/lib/workerConfig";

interface OverviewLandingProps {
  isConnected: boolean;
  isConnectingWorker: boolean;
  initialCloudUrl: string;
  initialCloudToken: string;
  errorMessage: string | null;
  onEnterWorkspace: () => void;
  onQuickConnectWorker: (url: string, token?: string) => Promise<void>;
}

const FEATURES = [
  {
    id: "signals",
    icon: Flame,
    title: "Multi-Modal Viral Scoring",
    desc: "Converges YouTube Most-Replayed heatmaps, Librosa dB spikes, OpenCV optical flow, and PySceneDetect cuts.",
  },
  {
    id: "nvenc",
    icon: Cpu,
    title: "60fps NVENC & CPU Engine",
    desc: "Hardware-accelerated 1080x1920 60fps exports on NVIDIA RTX GPUs with automatic CPU libx264 + Whisper int8 fallback.",
  },
  {
    id: "framing",
    icon: Film,
    title: "Smart Gaming & Bilingual Captions",
    desc: "Detects facecam + gameplay for vertical splits with kinetic ASS captions, Kokoro local TTS, and dead-air cuts.",
  },
  {
    id: "kit",
    icon: Sliders,
    title: "1-Click Shorts Upload Kit",
    desc: "Outputs A/B curiosity hooks, 3 viral titles, debate comments, and high-contrast cover frames at ₹0 monthly fees.",
  },
];

const HARDWARE_ROWS = [
  {
    spec: "Operating System",
    min: "Windows 10/11 (64-bit), macOS, Linux",
    rec: "Windows 11 (1-Click .exe installer)",
  },
  {
    spec: "GPU / Video Encoder",
    min: "Any CPU (libx264 + Whisper int8)",
    rec: "NVIDIA RTX 3050 6GB+ (NVENC) · Apple M1–M4 (VideoToolbox) · Intel QSV / AMD AMF",
  },
  {
    spec: "RAM & Free Disk",
    min: "8 GB RAM · ~2 GB free space",
    rec: "16 GB RAM · SSD cache",
  },
  {
    spec: "AI Reasoning Mode",
    min: "100% Free Offline Heuristic Engine",
    rec: "Optional Gemini API Key (BYOK)",
  },
];

export const OverviewLanding: React.FC<OverviewLandingProps> = ({
  isConnected,
  isConnectingWorker,
  initialCloudUrl,
  initialCloudToken,
  errorMessage,
  onEnterWorkspace,
  onQuickConnectWorker,
}) => {
  const [showWorkerForm, setShowWorkerForm] = useState(false);
  const [cloudUrlInput, setCloudUrlInput] = useState(initialCloudUrl);
  const [cloudTokenInput, setCloudTokenInput] = useState(initialCloudToken);

  return (
    <section
      aria-label="ViceClip Studio Product Overview and Downloads"
      className="max-w-6xl mx-auto px-4 sm:px-6 py-8 sm:py-12 space-y-10"
    >
      {/* Hero Banner */}
      <div className="bg-studio-900 border border-studio-600 rounded-2xl p-6 sm:p-10 shadow-studio-card space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="inline-flex items-center gap-2 rounded-full border border-tally-amber/35 bg-tally-amber/10 px-3 py-1 text-xs font-mono text-tally-amber">
            <span className="h-1.5 w-1.5 rounded-full bg-tally-amber" />
            <span>Local-First AI Shorts Workstation · ₹0 Cloud Fees</span>
          </div>
          {isConnected && (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-tally-emerald/40 bg-tally-emerald/10 px-3 py-1 text-xs font-mono text-tally-emerald">
              <CheckCircle2 className="w-3.5 h-3.5" aria-hidden="true" />
              <span>Local Worker Connected</span>
            </span>
          )}
        </div>

        <div className="space-y-3 max-w-3xl">
          <h2 className="text-3xl sm:text-5xl font-semibold tracking-tight text-studio-100 leading-[1.08]">
            Turn Long Videos Into 60fps Viral Shorts — On Your Own PC.
          </h2>
          <p className="text-sm sm:text-base text-studio-300 leading-relaxed">
            ViceClip Studio finds high-retention moments, crops gaming facecams and gameplay into
            vertical 9:16 frames, burns kinetic subtitles, and masters broadcast-ready Shorts
            locally with zero upload queues or monthly subscriptions.
          </p>
        </div>

        {/* Primary Action Row */}
        <div className="flex flex-wrap items-center gap-3 pt-1">
          <a
            href={WINDOWS_INSTALLER_URL}
            target="_blank"
            rel="noopener noreferrer"
            className="min-h-[44px] px-5 py-2.5 rounded-xl bg-tally-emerald hover:bg-emerald-400 text-studio-950 font-mono text-xs sm:text-sm font-semibold inline-flex items-center gap-2 btn-tactile"
          >
            <Download className="w-4 h-4 shrink-0" aria-hidden="true" />
            <span>Download Windows Installer (.exe)</span>
          </a>

          <a
            href={PORTABLE_ZIP_URL}
            target="_blank"
            rel="noopener noreferrer"
            className="min-h-[44px] px-4 py-2.5 rounded-xl bg-studio-800 hover:bg-studio-700 border border-studio-600 text-studio-100 font-mono text-xs sm:text-sm inline-flex items-center gap-2 btn-tactile"
          >
            <Package className="w-4 h-4 text-tally-amber shrink-0" aria-hidden="true" />
            <span>macOS / Linux (.zip)</span>
          </a>

          <button
            type="button"
            onClick={onEnterWorkspace}
            className="min-h-[44px] px-4 py-2.5 rounded-xl bg-tally-amber hover:bg-amber-400 text-studio-950 font-mono text-xs sm:text-sm font-semibold inline-flex items-center gap-2 btn-tactile"
          >
            <span>Open Studio Workspace</span>
            <ArrowRight className="w-4 h-4 shrink-0" aria-hidden="true" />
          </button>
        </div>

        {/* Quick Worker Connect Option */}
        <div className="pt-2 border-t border-studio-800 flex flex-wrap items-center gap-3 text-xs font-mono">
          <button
            type="button"
            disabled={isConnectingWorker}
            onClick={() => onQuickConnectWorker(DEFAULT_LOCAL_WORKER_URL, "")}
            className="min-h-[38px] px-3 py-1.5 rounded-lg bg-studio-800 hover:bg-studio-700 border border-studio-600 text-studio-200 inline-flex items-center gap-2 btn-tactile"
          >
            {isConnectingWorker ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
            ) : (
              <Laptop className="w-3.5 h-3.5 text-tally-amber" aria-hidden="true" />
            )}
            <span>Connect Running Local App (127.0.0.1:8000)</span>
          </button>
          <button
            type="button"
            onClick={() => setShowWorkerForm((prev) => !prev)}
            className="text-studio-300 hover:text-studio-100 underline underline-offset-4 py-1.5"
          >
            {showWorkerForm ? "Hide Remote Worker Form" : "Have a Modal / Render Cloud Worker URL?"}
          </button>
        </div>

        {errorMessage && !showWorkerForm && (
          <p role="alert" className="text-xs font-mono text-tally-red pt-1">
            {errorMessage}
          </p>
        )}

        {showWorkerForm && (
          <div className="bg-studio-950 border border-studio-700 rounded-xl p-4 space-y-3">
            <div className="flex items-center gap-2 text-xs font-mono text-tally-amber">
              <Cloud className="w-4 h-4" aria-hidden="true" />
              <span>Connect Remote GPU / CPU Worker</span>
            </div>
            <div className="flex flex-col sm:flex-row gap-2">
              <input
                type="text"
                aria-label="Remote worker URL"
                value={cloudUrlInput}
                onChange={(e) => setCloudUrlInput(e.target.value)}
                placeholder="https://your-worker.modal.run"
                className="flex-1 bg-studio-900 border border-studio-600 focus:border-tally-amber rounded-lg px-3 py-2 text-xs font-mono text-studio-100 placeholder-studio-400 outline-none"
              />
              <input
                type="password"
                aria-label="Worker access token"
                value={cloudTokenInput}
                onChange={(e) => setCloudTokenInput(e.target.value)}
                placeholder="Token (optional)"
                className="sm:w-44 bg-studio-900 border border-studio-600 focus:border-tally-amber rounded-lg px-3 py-2 text-xs font-mono text-studio-100 placeholder-studio-400 outline-none"
              />
              <button
                type="button"
                disabled={isConnectingWorker}
                onClick={() => onQuickConnectWorker(cloudUrlInput, cloudTokenInput)}
                className="min-h-[38px] px-4 py-2 rounded-lg bg-tally-amber hover:bg-amber-400 text-studio-950 font-mono text-xs font-semibold inline-flex items-center justify-center gap-1.5 btn-tactile"
              >
                {isConnectingWorker && <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />}
                <span>Connect &amp; Open Studio</span>
              </button>
            </div>
            {errorMessage && (
              <p className="text-xs font-mono text-tally-red">{errorMessage}</p>
            )}
          </div>
        )}
      </div>

      {/* Platform Download Cards & SmartScreen / SHA-256 Trust Box */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        {/* Windows Card */}
        <div className="bg-studio-900 border border-tally-emerald/35 rounded-2xl p-6 space-y-4 shadow-studio-card">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-mono uppercase tracking-wider text-tally-emerald">
              Windows 10 / 11 (x64) · Recommended
            </span>
            <span className="rounded-full bg-tally-emerald/15 border border-tally-emerald/35 px-2.5 py-0.5 text-[11px] font-mono text-tally-emerald">
              1-Click .EXE
            </span>
          </div>
          <h3 className="text-lg font-semibold text-studio-100">
            ViceClipStudio.exe
          </h3>
          <p className="text-xs text-studio-300 leading-relaxed">
            Installs cleanly into <code className="text-studio-100">%LocalAppData%\ViceClip-Studio</code> (no admin password needed), bundles prebuilt single-port Studio UI, installs Python 3.12 + FFmpeg + CUDA/CPU PyTorch, and creates Desktop &amp; Start Menu shortcuts.
          </p>
          <div className="flex flex-wrap items-center gap-3 pt-1">
            <a
              href={WINDOWS_INSTALLER_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="min-h-[40px] px-4 py-2 rounded-lg bg-tally-emerald hover:bg-emerald-400 text-studio-950 font-mono text-xs font-semibold inline-flex items-center gap-2 btn-tactile"
            >
              <Download className="w-3.5 h-3.5" aria-hidden="true" />
              <span>Download Setup (.exe)</span>
            </a>
            <a
              href={RELEASES_PAGE_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="text-xs font-mono text-studio-300 hover:text-studio-100 inline-flex items-center gap-1 underline underline-offset-4"
            >
              <span>GitHub Releases</span>
              <ExternalLink className="w-3 h-3" aria-hidden="true" />
            </a>
          </div>

          <div className="rounded-xl bg-studio-950 border border-studio-700 p-3.5 space-y-1.5 text-xs">
            <div className="flex items-center gap-1.5 font-mono text-tally-amber font-medium">
              <ShieldCheck className="w-4 h-4 shrink-0" aria-hidden="true" />
              <span>Windows SmartScreen &amp; SHA-256 Verification</span>
            </div>
            <p className="text-studio-300 leading-relaxed">
              Because this ₹0 open-source release is unsigned, Windows Defender SmartScreen may display <em>&quot;Windows protected your PC&quot;</em> once. Click <strong className="text-studio-100">More info -&gt; Run anyway</strong> after checking the file hash against{" "}
              <a
                href={CHECKSUMS_URL}
                target="_blank"
                rel="noopener noreferrer"
                className="text-tally-amber hover:underline"
              >
                SHA256SUMS.txt
              </a>
              :
            </p>
            <code className="block rounded bg-studio-900 border border-studio-800 px-2.5 py-1.5 font-metric text-[11px] text-studio-200 overflow-x-auto">
              Get-FileHash .\ViceClipStudio.exe -Algorithm SHA256
            </code>
          </div>
        </div>

        {/* macOS / Linux Card */}
        <div className="bg-studio-900 border border-studio-600 rounded-2xl p-6 space-y-4 shadow-studio-card flex flex-col justify-between">
          <div className="space-y-4">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-mono uppercase tracking-wider text-tally-amber">
                macOS &amp; Linux · Portable Archive
              </span>
              <span className="rounded-full bg-studio-800 border border-studio-600 px-2.5 py-0.5 text-[11px] font-mono text-studio-200">
                .ZIP Bundle
              </span>
            </div>
            <h3 className="text-lg font-semibold text-studio-100">
              ViceClip-Studio-Portable.zip
            </h3>
            <p className="text-xs text-studio-300 leading-relaxed">
              Includes pre-exported single-port Studio UI, clean Python backend, and universal setup scripts with zero Node.js build required on user machines.
            </p>
            <div className="rounded-xl bg-studio-950 border border-studio-700 p-3.5 space-y-2 text-xs">
              <div className="flex items-center gap-1.5 font-mono text-studio-200 font-medium">
                <Terminal className="w-3.5 h-3.5 text-tally-amber shrink-0" aria-hidden="true" />
                <span>macOS (Apple Silicon M1–M4 / Intel)</span>
              </div>
              <pre className="font-metric text-[11px] text-studio-300 overflow-x-auto leading-relaxed">
{`unzip ViceClip-Studio-Portable.zip -d viceclip
cd viceclip && chmod +x setup_macos.sh start_macos.command
./setup_macos.sh && ./start_macos.command`}
              </pre>
              <p className="text-[11px] text-studio-400">
                Linux users: run <code className="text-studio-200">./setup.sh &amp;&amp; ./start.sh</code> instead.
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3 pt-2">
            <a
              href={PORTABLE_ZIP_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="min-h-[40px] px-4 py-2 rounded-lg bg-studio-800 hover:bg-studio-700 border border-studio-600 text-studio-100 font-mono text-xs font-semibold inline-flex items-center gap-2 btn-tactile"
            >
              <Download className="w-3.5 h-3.5 text-tally-amber" aria-hidden="true" />
              <span>Download Portable (.zip)</span>
            </a>
            <a
              href={CHECKSUMS_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="text-xs font-mono text-studio-300 hover:text-studio-100 underline underline-offset-4"
            >
              Verify SHA256SUMS.txt
            </a>
          </div>
        </div>
      </div>

      {/* Capabilities Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {FEATURES.map((item) => {
          const Icon = item.icon;
          return (
            <div
              key={item.id}
              className="bg-studio-900 border border-studio-600 rounded-xl p-5 space-y-2.5 shadow-studio-card"
            >
              <div className="w-9 h-9 rounded-lg bg-studio-800 border border-studio-600 flex items-center justify-center text-tally-amber">
                <Icon className="w-4 h-4" aria-hidden="true" />
              </div>
              <h3 className="text-sm font-semibold text-studio-100">{item.title}</h3>
              <p className="text-xs text-studio-300 leading-relaxed">{item.desc}</p>
            </div>
          );
        })}
      </div>

      {/* Hardware Requirements Table */}
      <div className="bg-studio-900 border border-studio-600 rounded-2xl overflow-hidden shadow-studio-card">
        <div className="px-5 py-4 border-b border-studio-800 flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-studio-100">
            Hardware &amp; Runtime Requirements
          </h3>
          <button
            type="button"
            onClick={onEnterWorkspace}
            className="text-xs font-mono text-tally-amber hover:text-amber-300 inline-flex items-center gap-1"
          >
            <span>Preview Studio UI</span>
            <ArrowRight className="w-3.5 h-3.5" aria-hidden="true" />
          </button>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="bg-studio-950 border-b border-studio-800 text-studio-400 font-mono uppercase">
                <th className="py-3 px-5 font-medium">Component</th>
                <th className="py-3 px-4 font-medium">Minimum</th>
                <th className="py-3 px-5 font-medium">Recommended</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-studio-800">
              {HARDWARE_ROWS.map((row) => (
                <tr key={row.spec}>
                  <td className="py-3 px-5 font-medium text-studio-100">{row.spec}</td>
                  <td className="py-3 px-4 text-studio-300">{row.min}</td>
                  <td className="py-3 px-5 text-tally-emerald font-medium">{row.rec}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
};
