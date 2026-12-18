"use client";

import {
  AlertCircle,
  CheckCircle2,
  Cloud,
  Cpu,
  Download,
  Key,
  Laptop,
  Loader2,
  Save,
  Server,
  Settings as SettingsIcon,
  ShieldCheck,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import type React from "react";
import { useEffect, useState } from "react";
import { useDialogFocusTrap } from "@/hooks/useDialogFocusTrap";
import {
  getSettings,
  getSystemStatus,
  probeWorkerConnection,
  testGemini,
  updateSettings,
} from "@/lib/api";
import {
  DEFAULT_LOCAL_WORKER_URL,
  getWorkerBaseUrl,
  getWorkerToken,
  isLocalWorkerUrl,
  resetWorkerToLocal,
  setWorkerConfig,
  WINDOWS_INSTALLER_URL,
} from "@/lib/workerConfig";
import type { GeminiTestResult, PerformanceMode, SettingsResponse, SystemStatus } from "@/types";

interface SettingsModalProps {
  isOpen: boolean;
  onClose: () => void;
  onStatusUpdated?: (status: SystemStatus) => void;
}

const PERF_MODES: Array<{ value: PerformanceMode; label: string; desc: string }> = [
  { value: "auto", label: "Auto", desc: "Optimal tier" },
  { value: "quality", label: "Quality", desc: "Max accuracy" },
  { value: "balanced", label: "Balanced", desc: "Smooth speed" },
  { value: "eco", label: "Eco", desc: "Low power" },
];

export const SettingsModal: React.FC<SettingsModalProps> = ({
  isOpen,
  onClose,
  onStatusUpdated,
}) => {
  const dialogRef = useDialogFocusTrap<HTMLDivElement>(isOpen, onClose);
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [settings, setSettings] = useState<SettingsResponse | null>(null);
  const [apiKey, setApiKey] = useState("");
  const [fastModel, setFastModel] = useState("gemini-3.5-flash-lite");
  const [deepModel, setDeepModel] = useState("gemini-3.5-flash-lite");
  const [performanceMode, setPerformanceMode] = useState<PerformanceMode>("auto");
  const [cookiesBrowser, setCookiesBrowser] = useState("");
  const [cookiesText, setCookiesText] = useState("");
  const [cookiesConfigured, setCookiesConfigured] = useState(false);
  const [workerUrl, setWorkerUrl] = useState(DEFAULT_LOCAL_WORKER_URL);
  const [workerToken, setWorkerToken] = useState("");
  const [workerStatusMsg, setWorkerStatusMsg] = useState<string | null>(null);
  const [workerError, setWorkerError] = useState<string | null>(null);
  const [isCheckingWorker, setIsCheckingWorker] = useState(false);

  const [testResult, setTestResult] = useState<GeminiTestResult | null>(null);
  const [isTesting, setIsTesting] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [saveSuccess, setSaveSuccess] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  useEffect(() => {
    if (isOpen) {
      setSaveError(null);
      setWorkerError(null);
      setWorkerStatusMsg(null);
      setWorkerUrl(getWorkerBaseUrl());
      setWorkerToken(getWorkerToken());
      getSystemStatus().then(setStatus).catch(console.error);
      getSettings().then((res) => {
        setSettings(res);
        setFastModel(res.gemini_fast_model);
        setDeepModel(res.gemini_deep_model);
        setPerformanceMode(res.performance_mode || "auto");
        setCookiesConfigured(Boolean(res.youtube_cookies_set));
        setCookiesBrowser(res.youtube_cookies_browser || "");
      }).catch(console.error);
    }
  }, [isOpen]);

  if (!isOpen) return null;

  const handleTestAndApplyWorker = async (targetUrl?: string, targetToken?: string) => {
    const candidateUrl = (targetUrl ?? workerUrl).trim() || DEFAULT_LOCAL_WORKER_URL;
    const candidateTok = targetToken ?? workerToken;
    setIsCheckingWorker(true);
    setWorkerError(null);
    setWorkerStatusMsg(null);
    try {
      const st = await probeWorkerConnection(candidateUrl, candidateTok);
      const savedUrl = setWorkerConfig(candidateUrl, candidateTok);
      setWorkerUrl(savedUrl);
      setStatus(st);
      setWorkerStatusMsg(
        `Connected (${st.worker_mode || (isLocalWorkerUrl(savedUrl) ? "local" : "cloud")} · ${st.encoder})`
      );
      const res = await getSettings();
      setSettings(res);
      setFastModel(res.gemini_fast_model);
      setDeepModel(res.gemini_deep_model);
      setCookiesConfigured(Boolean(res.youtube_cookies_set));
      setCookiesBrowser(res.youtube_cookies_browser || "");
    } catch (err: any) {
      setWorkerError(err.message || "Could not reach worker endpoint.");
    } finally {
      setIsCheckingWorker(false);
    }
  };

  const handleTestConnection = async () => {
    setIsTesting(true);
    setTestResult(null);
    try {
      const res = await testGemini();
      setTestResult(res);
    } catch (err: any) {
      setTestResult({
        success: false,
        error: err.message || "Connection test failed",
      });
    } finally {
      setIsTesting(false);
    }
  };

  const handleCookieFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setIsSaving(true);
    setSaveError(null);
    setSaveSuccess(false);
    try {
      const content = await file.text();
      if (!content.trim()) {
        setSaveError("Selected cookie file is empty.");
        return;
      }
      await updateSettings({
        ytdlp_cookies_browser: cookiesBrowser,
        youtube_cookies_text: content,
      });
      setCookiesConfigured(true);
      setCookiesText("");
      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 2500);
    } catch (err: any) {
      setSaveError(err.message || "Could not validate uploaded cookies.txt.");
    } finally {
      setIsSaving(false);
      e.target.value = "";
    }
  };

  const handleClearCookies = async () => {
    setIsSaving(true);
    setSaveError(null);
    try {
      await updateSettings({ clear_youtube_cookies: true });
      setCookiesConfigured(false);
      setCookiesBrowser("");
      setCookiesText("");
      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 2000);
    } catch (err: any) {
      setSaveError(err.message || "Failed to clear YouTube cookies.");
    } finally {
      setIsSaving(false);
    }
  };

  const handleSaveSettings = async () => {
    setIsSaving(true);
    setSaveSuccess(false);
    setSaveError(null);
    try {
      await updateSettings({
        gemini_api_key: apiKey.trim() || undefined,
        gemini_fast_model: fastModel,
        gemini_deep_model: deepModel,
        performance_mode: performanceMode,
        ytdlp_cookies_browser: cookiesBrowser,
        youtube_cookies_text: cookiesText.trim() || undefined,
      });
      const refreshedStatus = await getSystemStatus();
      setStatus(refreshedStatus);
      onStatusUpdated?.(refreshedStatus);
      if (cookiesText.trim()) {
        setCookiesConfigured(true);
        setCookiesText("");
      }
      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 2000);
    } catch (err: any) {
      console.error("Failed to save settings", err);
      setSaveError(err.message || "Failed to save settings.");
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex items-center justify-center p-4"
      role="dialog"
      aria-modal="true"
      aria-label="Settings and hardware diagnostics"
    >
      <button
        type="button"
        aria-label="Close settings modal overlay"
        onClick={onClose}
        className="fixed inset-0 bg-transparent cursor-default"
      />
      <div
        ref={dialogRef}
        className="relative z-10 bg-studio-900 border border-studio-700/80 rounded-lg max-w-xl w-full max-h-[90vh] flex flex-col p-5 shadow-2xl"
      >
        {/* Header */}
        <div className="flex items-center justify-between pb-3 border-b border-studio-800">
          <div>
            <h3 className="font-medium text-studio-100 text-sm tracking-tight flex items-center gap-2">
              <SettingsIcon className="w-4 h-4 text-studio-400" />
              <span>Settings & hardware diagnostics</span>
            </h3>
            <p className="text-xs text-studio-400 mt-0.5">Configure Gemini API and inspect hardware acceleration</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="text-studio-400 hover:text-white text-xs font-mono"
          >
            Close [Esc]
          </button>
        </div>

        {/* Content */}
        <div className="py-4 space-y-5 overflow-y-auto flex-1">
          {/* Editing Engine Connection (Cloud Worker vs Local PC) */}
          <div className="bg-studio-950 border border-studio-800 p-4 rounded space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-xs font-mono text-studio-200 flex items-center gap-1.5 font-medium">
                <Server className="w-3.5 h-3.5 text-tally-amber" />
                <span>Editing engine worker (Cloud URL or Local PC):</span>
              </div>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => {
                    const local = resetWorkerToLocal();
                    setWorkerUrl(local);
                    setWorkerToken("");
                    handleTestAndApplyWorker(local, "");
                  }}
                  className={`px-2 py-1 rounded text-[10px] font-mono border flex items-center gap-1 transition-colors ${
                    isLocalWorkerUrl(workerUrl)
                      ? "bg-studio-800 border-tally-amber/50 text-tally-amber"
                      : "bg-studio-900 border-studio-700 text-studio-400 hover:text-white"
                  }`}
                >
                  <Laptop className="w-3 h-3" />
                  <span>Local PC</span>
                </button>
                <span className="px-2 py-1 rounded text-[10px] font-mono border bg-studio-900 border-studio-700 text-studio-300 flex items-center gap-1">
                  <Cloud className="w-3 h-3 text-studio-400" />
                  <span>{isLocalWorkerUrl(workerUrl) ? "Or paste Cloud URL" : "Cloud Active"}</span>
                </span>
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-12 gap-2">
              <div className="sm:col-span-7">
                <input
                  type="text"
                  value={workerUrl}
                  onChange={(e) => setWorkerUrl(e.target.value)}
                  placeholder="https://your-gpu-worker.modal.run or http://127.0.0.1:8000"
                  className="w-full bg-studio-900 border border-studio-800 focus:border-studio-600 rounded px-3 py-2 text-xs font-mono text-studio-100 placeholder-studio-500 outline-none"
                />
              </div>
              <div className="sm:col-span-5">
                <input
                  type="password"
                  value={workerToken}
                  onChange={(e) => setWorkerToken(e.target.value)}
                  placeholder="Access token (optional)"
                  className="w-full bg-studio-900 border border-studio-800 focus:border-studio-600 rounded px-3 py-2 text-xs font-mono text-studio-100 placeholder-studio-500 outline-none"
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => handleTestAndApplyWorker()}
                  disabled={isCheckingWorker}
                  className="px-3 py-1.5 rounded bg-studio-800 hover:bg-studio-700 border border-studio-700 text-xs font-mono text-studio-200 flex items-center gap-1.5 transition-colors disabled:opacity-50"
                >
                  {isCheckingWorker ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <CheckCircle2 className="w-3.5 h-3.5 text-tally-amber" />}
                  <span>Connect & verify worker</span>
                </button>
                <a
                  href={WINDOWS_INSTALLER_URL}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="px-2.5 py-1.5 rounded bg-studio-900 hover:bg-studio-800 border border-studio-700 text-[11px] font-mono text-tally-emerald flex items-center gap-1.5 transition-colors"
                >
                  <Download className="w-3.5 h-3.5" />
                  <span>Windows .exe</span>
                </a>
              </div>
              <div className="text-[11px] font-mono">
                {workerError ? (
                  <span className="text-tally-red">{workerError}</span>
                ) : (
                  workerStatusMsg && <span className="text-tally-emerald">{workerStatusMsg}</span>
                )}
              </div>
            </div>
          </div>

          {/* Gemini API Key */}
          <div className="space-y-2">
            <label htmlFor="settings-gemini-api-key" className="text-xs font-mono text-studio-300 flex items-center gap-1.5 font-medium">
              <Key className="w-3.5 h-3.5 text-studio-400" />
              <span>Gemini API key:</span>
            </label>
            <input
              id="settings-gemini-api-key"
              type="password"
              placeholder={settings?.gemini_api_key_set ? "•••••••••••••••••••••••• (Configured)" : "Enter Gemini API Key..."}
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              className="w-full bg-studio-950 border border-studio-800 focus:border-studio-600 rounded px-3 py-2 text-xs font-mono text-studio-100 placeholder-studio-600 outline-none"
            />
            <p className="text-[11px] text-studio-500">
              Optional: Leave empty if using Zero-Cost Manual Gemini Web Mode.
            </p>
          </div>

          {/* Model Configuration */}
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="settings-fast-model" className="text-xs font-mono text-studio-400 block mb-1">
                Fast / scoring model:
              </label>
              <input
                id="settings-fast-model"
                type="text"
                value={fastModel}
                onChange={(e) => setFastModel(e.target.value)}
                className="w-full bg-studio-950 border border-studio-800 focus:border-studio-600 rounded px-3 py-2 text-xs font-mono text-studio-100 outline-none"
              />
            </div>
            <div>
              <label htmlFor="settings-deep-model" className="text-xs font-mono text-studio-400 block mb-1">
                Deep reasoning model:
              </label>
              <input
                id="settings-deep-model"
                type="text"
                value={deepModel}
                onChange={(e) => setDeepModel(e.target.value)}
                className="w-full bg-studio-950 border border-studio-800 focus:border-studio-600 rounded px-3 py-2 text-xs font-mono text-studio-100 outline-none"
              />
            </div>
          </div>

          {/* Test Connection Button & Result */}
          <div className="space-y-2">
            <button
              type="button"
              onClick={handleTestConnection}
              disabled={isTesting}
              className="px-4 py-2 bg-studio-800 hover:bg-studio-750 border border-studio-700 text-studio-200 hover:text-white rounded text-xs font-mono flex items-center gap-2 transition-colors disabled:opacity-50"
            >
              {isTesting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <CheckCircle2 className="w-3.5 h-3.5 text-tally-amber" />}
              <span>Test Gemini API & list models</span>
            </button>

            {testResult && (
              <div
                className={`p-3 rounded border text-xs font-mono space-y-1 ${
                  testResult.success
                    ? "bg-studio-950 border-tally-emerald/40 text-tally-emerald"
                    : "bg-studio-950 border-tally-red/40 text-tally-red"
                }`}
              >
                <div className="flex items-center gap-1.5 font-medium">
                  {testResult.success ? (
                    <CheckCircle2 className="w-3.5 h-3.5 text-tally-emerald" />
                  ) : (
                    <AlertCircle className="w-3.5 h-3.5 text-tally-red" />
                  )}
                  <span>{testResult.success ? "Gemini API connected successfully" : "Connection failed"}</span>
                </div>
                {testResult.error && <p className="text-[11px] text-tally-red">{testResult.error}</p>}
                {testResult.available_models && testResult.available_models.length > 0 && (
                  <p className="text-[11px] text-studio-400">
                    Available models: {testResult.available_models.slice(0, 4).join(", ")}...
                  </p>
                )}
              </div>
            )}
          </div>

          {/* YouTube Authentication (Sanctioned cookies.txt / Browser Session) */}
          <div className="bg-studio-950 border border-studio-800 p-4 rounded space-y-3">
            <div className="flex items-center justify-between gap-2">
              <label
                htmlFor="yt-browser-select"
                className="text-xs font-mono text-studio-200 flex items-center gap-1.5 font-medium"
              >
                <ShieldCheck className="w-3.5 h-3.5 text-tally-amber" />
                <span>YouTube authentication (Anti-Bot Check):</span>
              </label>
              <span
                className={`text-[10px] font-mono px-1.5 py-0.5 rounded border ${
                  cookiesConfigured || cookiesBrowser
                    ? "bg-tally-emerald/10 border-tally-emerald/40 text-tally-emerald"
                    : "bg-studio-900 border-studio-700 text-studio-400"
                }`}
              >
                {cookiesConfigured
                  ? "cookies.txt active"
                  : cookiesBrowser
                  ? `Browser: ${cookiesBrowser}`
                  : "Unauthenticated"}
              </span>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label htmlFor="yt-browser-select" className="text-[11px] font-mono text-studio-400 block mb-1">
                  Browser profile (explicit selection):
                </label>
                <select
                  id="yt-browser-select"
                  value={cookiesBrowser}
                  onChange={(e) => setCookiesBrowser(e.target.value)}
                  className="w-full bg-studio-900 border border-studio-800 focus:border-studio-600 rounded px-2.5 py-2 text-xs font-mono text-studio-100 outline-none"
                >
                  <option value="">None (Default / cookies.txt only)</option>
                  <option value="firefox">Firefox (works while open)</option>
                  <option value="brave">Brave (close Brave before extract)</option>
                  <option value="chrome">Chrome (close Chrome before extract)</option>
                  <option value="edge">Edge (close Edge before extract)</option>
                  <option value="opera">Opera</option>
                  <option value="vivaldi">Vivaldi</option>
                </select>
              </div>

              <div className="flex flex-col justify-end gap-1.5">
                <div className="flex items-center gap-2">
                  <label className="flex-1 cursor-pointer px-3 py-2 rounded bg-studio-800 hover:bg-studio-700 border border-studio-700 text-xs font-mono text-studio-200 flex items-center justify-center gap-1.5 transition-colors">
                    <Upload className="w-3.5 h-3.5 text-tally-amber" />
                    <span>Upload cookies.txt</span>
                    <input type="file" accept=".txt" onChange={handleCookieFileUpload} className="hidden" />
                  </label>
                  {(cookiesConfigured || cookiesBrowser) && (
                    <button
                      type="button"
                      onClick={handleClearCookies}
                      disabled={isSaving}
                      className="px-2.5 py-2 rounded bg-studio-900 hover:bg-tally-red/15 border border-studio-700 hover:border-tally-red/50 text-xs font-mono text-studio-300 hover:text-tally-red flex items-center gap-1 transition-colors"
                      title="Remove saved YouTube cookies"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                      <span>Clear</span>
                    </button>
                  )}
                </div>
              </div>
            </div>

            <textarea
              rows={2}
              value={cookiesText}
              onChange={(e) => setCookiesText(e.target.value)}
              placeholder={
                cookiesConfigured
                  ? "Local cookies.txt already saved (paste new Netscape cookies text here to replace)..."
                  : "Or paste Netscape cookies.txt exported from your signed-in YouTube tab (# Netscape HTTP Cookie File)..."
              }
              className="w-full bg-studio-900 border border-studio-800 focus:border-studio-600 rounded px-3 py-2 text-[11px] font-mono text-studio-100 placeholder-studio-500 outline-none resize-y"
            />
            <p className="text-[11px] text-studio-500 leading-relaxed">
              Stored locally only in git-ignored <span className="text-studio-300">cache/youtube_cookies.txt</span>. On Windows, exporting <span className="text-studio-300">cookies.txt</span> (e.g. via <span className="text-studio-300">Get cookies.txt LOCALLY</span>) works 100% reliably even while Brave/Chrome stay open.
            </p>
            {["brave", "chrome", "edge"].includes(cookiesBrowser) && !cookiesConfigured && (
              <div className="p-2 rounded bg-tally-amber/10 border border-tally-amber/30 text-[11px] font-mono text-tally-amber leading-relaxed">
                Windows locks & encrypts {cookiesBrowser} cookies while the browser is running. Upload <span className="underline">cookies.txt</span> above (recommended) or use Firefox if extraction returns an auth lock error.
              </div>
            )}
          </div>

          {/* Performance Mode & Adaptive Hardware Diagnostics */}
          <div className="bg-studio-950 border border-studio-800 p-4 rounded space-y-3 text-xs font-mono">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-studio-200 font-medium flex items-center gap-1.5">
                <Cpu className="w-3.5 h-3.5 text-tally-amber" />
                <span>Hardware engine &amp; performance mode:</span>
              </div>
              {status?.hardware_profile?.badge_label && (
                <span className="px-2 py-0.5 rounded bg-studio-900 border border-studio-700 text-[10px] text-tally-emerald">
                  {status.hardware_profile.badge_label}
                </span>
              )}
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-1.5" role="radiogroup" aria-label="Performance mode">
              {PERF_MODES.map((m) => {
                const active = performanceMode === m.value;
                return (
                  <button
                    key={m.value}
                    type="button"
                    role="radio"
                    aria-checked={active}
                    onClick={async () => {
                      setPerformanceMode(m.value);
                      try {
                        await updateSettings({ performance_mode: m.value });
                        const refreshed = await getSystemStatus();
                        setStatus(refreshed);
                        onStatusUpdated?.(refreshed);
                      } catch (err: any) {
                        setSaveError(err?.message || "Could not switch performance mode.");
                      }
                    }}
                    className={`min-h-[40px] px-2.5 py-1.5 rounded border text-left transition-colors ${
                      active
                        ? "bg-tally-amber/15 border-tally-amber text-tally-amber"
                        : "bg-studio-900 border-studio-700 text-studio-300 hover:border-studio-500 hover:text-studio-100"
                    }`}
                  >
                    <div className="text-[11px] font-medium leading-tight">{m.label}</div>
                    <div className="text-[10px] text-studio-400 leading-tight">{m.desc}</div>
                  </button>
                );
              })}
            </div>

            {status?.hardware_profile?.tier_reason && (
              <p className="text-[11px] text-studio-300 leading-relaxed bg-studio-900 border border-studio-800 rounded px-2.5 py-1.5">
                {status.hardware_profile.tier_reason}
              </p>
            )}

            <div className="grid grid-cols-2 gap-2 text-studio-400 pt-1">
              <div>
                FFmpeg: <span className="text-studio-100">{status?.ffmpeg_available ? "Available" : "Missing"}</span>
              </div>
              <div>
                OS / Arch:{" "}
                <span className="text-studio-100">
                  {status?.hardware_profile ? `${status.hardware_profile.os_name} (${status.hardware_profile.arch})` : (status?.os_name || "detecting")}
                </span>
              </div>
              <div>
                CPU Cores:{" "}
                <span className="text-studio-100 tabular-nums">
                  {status?.hardware_profile ? `${status.hardware_profile.physical_cores}P / ${status.hardware_profile.logical_cores}L` : "—"}
                </span>
              </div>
              <div>
                System RAM:{" "}
                <span className="text-studio-100 tabular-nums">
                  {status?.hardware_profile ? `${status.hardware_profile.ram_total_gb.toFixed(1)} GB` : "—"}
                </span>
              </div>
              <div>
                Primary GPU:{" "}
                <span className={status?.encoder && status.encoder !== "libx264" ? "text-tally-emerald font-medium" : "text-studio-300"}>
                  {status?.hardware_profile?.gpu_name || (status?.nvenc_available ? "NVIDIA NVENC" : "CPU Safe Mode")}
                </span>
              </div>
              <div>
                {status?.hardware_profile?.gpu_vendor === "nvidia" ? "Total VRAM: " : "Audio Shield: "}
                <span className="text-studio-100 tabular-nums">
                  {status?.hardware_profile?.gpu_vendor === "nvidia"
                    ? `${status?.vram_total_mb ?? 0} MB`
                    : status?.hardware_profile?.audio_shield_mode === "demucs_mps"
                    ? "Demucs MPS"
                    : "FFmpeg EQ Shield"}
                </span>
              </div>
              <div className="col-span-2">
                Encoder Ladder:{" "}
                <span className="text-tally-amber">
                  {(status?.verified_encoders || status?.hardware_profile?.verified_encoders || ["libx264"]).join(" → ")}
                </span>
              </div>
              <div className="col-span-2">
                Whisper Engine:{" "}
                <span className="text-studio-100">
                  {status?.hardware_profile
                    ? `${status.hardware_profile.whisper_backend} · ${status.hardware_profile.whisper_model_size} (${status.hardware_profile.whisper_device} ${status.hardware_profile.whisper_compute_type}, ${status.hardware_profile.whisper_cpu_threads} threads)`
                    : "Auto-detected"}
                </span>
              </div>
            </div>
          </div>
        </div>

        {/* Footer */}
        <div className="pt-3 border-t border-studio-800 flex items-center justify-between gap-2">
          <div className="text-xs font-mono">
            {saveError ? (
              <span className="text-tally-red">{saveError}</span>
            ) : (
              saveSuccess && <span className="text-tally-emerald">Settings saved successfully.</span>
            )}
          </div>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded bg-studio-800 hover:bg-studio-700 text-xs font-mono text-studio-300 transition-colors"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={handleSaveSettings}
              disabled={isSaving}
              className="px-5 py-2 bg-tally-amber hover:bg-amber-400 text-studio-950 font-medium font-mono text-xs rounded disabled:opacity-40 flex items-center gap-1.5 transition-colors shadow-sm"
            >
              {isSaving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
              <span>Save settings</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
