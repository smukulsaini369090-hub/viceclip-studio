export const DEFAULT_LOCAL_WORKER_URL = "http://127.0.0.1:8000";
export const WORKER_CHANGED_EVENT = "viceclip-worker-changed";
export const WINDOWS_INSTALLER_URL =
  "https://github.com/smukulsaini369090-hub/viceclip-studio/releases/latest/download/ViceClip-Studio-Setup.exe";
export const PORTABLE_ZIP_URL =
  "https://github.com/smukulsaini369090-hub/viceclip-studio/releases/latest/download/ViceClip-Studio-Portable.zip";
export const CHECKSUMS_URL =
  "https://github.com/smukulsaini369090-hub/viceclip-studio/releases/latest/download/SHA256SUMS.txt";
export const RELEASES_PAGE_URL =
  "https://github.com/smukulsaini369090-hub/viceclip-studio/releases/latest";

const STORAGE_URL_KEY = "viceclip_worker_url";
const STORAGE_TOKEN_KEY = "viceclip_worker_token";

let queryInitialized = false;

function sanitizeHttpUrl(raw: string, allowRelativePath = false): string | null {
  const trimmed = (raw || "").trim();
  if (!trimmed) return null;
  if (allowRelativePath && trimmed.startsWith("/") && !trimmed.startsWith("//")) {
    return trimmed;
  }
  try {
    const candidate =
      /^https?:\/\//i.test(trimmed)
        ? trimmed
        : /^(localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])(:\d+)?$/i.test(trimmed.replace(/\/+$/, ""))
          ? `http://${trimmed}`
          : trimmed.includes("://") || /^[a-z][a-z0-9+.-]*:/i.test(trimmed)
            ? trimmed
            : `https://${trimmed}`;
    const parsed = new URL(candidate);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return null;
    }
    if (parsed.username || parsed.password) {
      parsed.username = "";
      parsed.password = "";
    }
    return parsed.toString().replace(/\/+$/, "");
  } catch {
    return null;
  }
}

export function normalizeWorkerUrl(raw: string): string {
  const trimmed = (raw || "").trim().replace(/\/+$/, "");
  if (!trimmed) return DEFAULT_LOCAL_WORKER_URL;
  return sanitizeHttpUrl(trimmed, false) ?? DEFAULT_LOCAL_WORKER_URL;
}

export function initWorkerFromUrlQuery(): void {
  if (typeof window === "undefined" || queryInitialized) return;
  queryInitialized = true;
  try {
    const params = new URLSearchParams(window.location.search);
    const paramUrl = params.get("worker");
    const paramToken = params.get("token");
    let mutated = false;
    if (paramUrl && paramUrl.trim()) {
      window.localStorage.setItem(STORAGE_URL_KEY, normalizeWorkerUrl(paramUrl));
      params.delete("worker");
      mutated = true;
    }
    if (paramToken && paramToken.trim()) {
      window.localStorage.setItem(STORAGE_TOKEN_KEY, paramToken.trim());
      params.delete("token");
      mutated = true;
    }
    if (mutated) {
      const qs = params.toString();
      const cleanUrl = `${window.location.pathname}${qs ? `?${qs}` : ""}${window.location.hash}`;
      window.history.replaceState({}, "", cleanUrl);
    }
  } catch {
    // ignore storage/history restrictions
  }
}

export function getWorkerBaseUrl(): string {
  const envDefault = (process.env.NEXT_PUBLIC_API_URL || "").trim().replace(/\/+$/, "");
  if (typeof window === "undefined") {
    return envDefault || DEFAULT_LOCAL_WORKER_URL;
  }
  initWorkerFromUrlQuery();
  try {
    const stored = (window.localStorage.getItem(STORAGE_URL_KEY) || "").trim().replace(/\/+$/, "");
    if (stored) return normalizeWorkerUrl(stored);
  } catch {
    // ignore storage errors
  }
  if (envDefault) return envDefault;
  if (window.location.port === "8000" && /^https?:$/i.test(window.location.protocol)) {
    return window.location.origin;
  }
  return DEFAULT_LOCAL_WORKER_URL;
}

export function getWorkerToken(): string {
  if (typeof window === "undefined") return "";
  initWorkerFromUrlQuery();
  try {
    return (window.localStorage.getItem(STORAGE_TOKEN_KEY) || "").trim();
  } catch {
    return "";
  }
}

export function setWorkerConfig(url: string, token?: string): string {
  const normalized = normalizeWorkerUrl(url);
  if (typeof window !== "undefined") {
    try {
      window.localStorage.setItem(STORAGE_URL_KEY, normalized);
      if (token !== undefined) {
        const cleanTok = token.trim();
        if (cleanTok) {
          window.localStorage.setItem(STORAGE_TOKEN_KEY, cleanTok);
        } else {
          window.localStorage.removeItem(STORAGE_TOKEN_KEY);
        }
      }
      window.dispatchEvent(new CustomEvent(WORKER_CHANGED_EVENT, { detail: { url: normalized } }));
    } catch {
      // ignore storage errors
    }
  }
  return normalized;
}

export function resetWorkerToLocal(): string {
  if (typeof window !== "undefined") {
    try {
      window.localStorage.removeItem(STORAGE_URL_KEY);
      window.localStorage.removeItem(STORAGE_TOKEN_KEY);
      window.dispatchEvent(
        new CustomEvent(WORKER_CHANGED_EVENT, { detail: { url: DEFAULT_LOCAL_WORKER_URL } })
      );
    } catch {
      // ignore storage errors
    }
  }
  return DEFAULT_LOCAL_WORKER_URL;
}

export function isLocalWorkerUrl(url?: string): boolean {
  const target = (url || getWorkerBaseUrl()).toLowerCase();
  return target.includes("127.0.0.1") || target.includes("localhost");
}
