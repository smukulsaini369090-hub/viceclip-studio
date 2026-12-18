import { getWorkerBaseUrl, getWorkerToken, normalizeWorkerUrl } from "@/lib/workerConfig";
import type {
  BatchJob,
  CachedVideo,
  ClipCandidate,
  ContentPreset,
  CropOverride,
  GeminiTestResult,
  LocalCapabilities,
  LocalMediaMetadata,
  LocalSelection,
  RenderSettings,
  RetentionVaultEntry,
  SettingsResponse,
  SystemStatus,
  TrimAdjustment,
  UploadKit,
} from "@/types";

export function getApiBaseUrl(): string {
  return getWorkerBaseUrl();
}

function appendTokenQuery(url: string): string {
  const tok = getWorkerToken();
  if (!tok || !url) return url;
  const sep = url.includes("?") ? "&" : "?";
  return `${url}${sep}token=${encodeURIComponent(tok)}`;
}

export function resolveMediaUrl(pathOrUrl?: string | null): string {
  if (!pathOrUrl) return "";
  const trimmed = pathOrUrl.trim();
  if (!trimmed || trimmed.startsWith("//")) return "";
  if (trimmed.startsWith("http://") || trimmed.startsWith("https://")) {
    try {
      const parsed = new URL(trimmed);
      if ((parsed.protocol === "http:" || parsed.protocol === "https:") && !parsed.username && !parsed.password) {
        return parsed.toString();
      }
    } catch {
      return "";
    }
    return "";
  }
  if (/^[a-z][a-z0-9+.-]*:/i.test(trimmed)) {
    return "";
  }
  const normalized = trimmed.startsWith("/") ? trimmed : `/${trimmed}`;
  return `${getWorkerBaseUrl()}${normalized}`;
}

export function resolveAuthMediaUrl(pathOrUrl?: string | null): string {
  const resolved = resolveMediaUrl(pathOrUrl);
  if (!resolved) return "";
  const base = getWorkerBaseUrl();
  if (resolved.startsWith(base)) {
    return appendTokenQuery(resolved);
  }
  return resolved;
}

export interface ClipMediaUrls {
  previewAUrl: string;
  previewBUrl: string;
  downloadAUrl: string;
  downloadBUrl: string;
  coverUrl: string;
  coverDownloadUrl: string;
}

export function getClipMediaUrls(
  clip: Pick<
    ClipCandidate,
    | "clip_id"
    | "video_id"
    | "output_path_a"
    | "output_path_b"
    | "cover_path"
    | "variant_a_url"
    | "variant_b_url"
    | "variant_a_download_url"
    | "variant_b_download_url"
    | "cover_image_url"
  >,
  fallbackVideoId?: string | null
): ClipMediaUrls {
  const vid = clip.video_id || fallbackVideoId || "";
  const isCompleted = Boolean(clip.variant_a_url || clip.output_path_a);
  const canDerive = Boolean(vid && clip.clip_id && isCompleted);

  const rawPreviewA =
    clip.variant_a_url || (canDerive ? `/output/clips/${vid}/${clip.clip_id}_variant_A.mp4` : "");
  const rawPreviewB =
    clip.variant_b_url ||
    (vid && clip.clip_id && clip.output_path_b ? `/output/clips/${vid}/${clip.clip_id}_variant_B.mp4` : "");
  const rawDownloadA =
    clip.variant_a_download_url ||
    (canDerive ? `/api/render/download/${vid}/${clip.clip_id}_variant_A.mp4` : "");
  const rawDownloadB =
    clip.variant_b_download_url ||
    (vid && clip.clip_id && (clip.output_path_b || clip.variant_b_url)
      ? `/api/render/download/${vid}/${clip.clip_id}_variant_B.mp4`
      : "");
  const rawCover =
    clip.cover_image_url ||
    (vid && clip.clip_id && clip.cover_path ? `/output/clips/${vid}/${clip.clip_id}_cover.png` : "");
  const rawCoverDownload =
    vid && clip.clip_id && (clip.cover_image_url || clip.cover_path)
      ? `/api/render/download/${vid}/${clip.clip_id}_cover.png`
      : "";

  return {
    previewAUrl: resolveAuthMediaUrl(rawPreviewA),
    previewBUrl: resolveAuthMediaUrl(rawPreviewB),
    downloadAUrl: resolveAuthMediaUrl(rawDownloadA),
    downloadBUrl: resolveAuthMediaUrl(rawDownloadB),
    coverUrl: resolveAuthMediaUrl(rawCover),
    coverDownloadUrl: resolveAuthMediaUrl(rawCoverDownload),
  };
}

function formatApiError(status: number, body: unknown): string {
  if (body && typeof body === "object") {
    const rec = body as Record<string, unknown>;
    if (typeof rec.message === "string" && rec.message.trim()) {
      const hint = typeof rec.recovery_action === "string" && rec.recovery_action.trim()
        ? ` ${rec.recovery_action.trim()}`
        : "";
      return `${rec.message.trim()}${hint}`;
    }
    const detail = rec.detail;
    if (typeof detail === "string" && detail.trim()) {
      return detail.trim();
    }
    if (Array.isArray(detail)) {
      const joined = detail
        .map((item) => {
          if (item && typeof item === "object" && "msg" in item) {
            return String((item as Record<string, unknown>).msg);
          }
          return String(item);
        })
        .filter(Boolean)
        .join("; ");
      if (joined) return joined;
    }
  }
  return `Request failed (${status})`;
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const url = `${getWorkerBaseUrl()}${path}`;
  const tok = getWorkerToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(tok ? { "X-Worker-Token": tok } : {}),
    ...((options.headers as Record<string, string>) || {}),
  };

  let res: Response;
  try {
    res = await fetch(url, { ...options, headers });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new Error(
      `Could not reach the editing backend at ${getWorkerBaseUrl()}. Confirm the backend server is running and CORS allows this origin.`
    );
  }
  if (!res.ok) {
    let errMsg = `Request failed (${res.status})`;
    try {
      const errJson: unknown = await res.json();
      errMsg = formatApiError(res.status, errJson);
    } catch {
      // non-JSON fallback
    }
    throw new Error(errMsg);
  }
  return res.json();
}

// ── Analysis & Cache ────────────────────────────────────────────────────────

export async function analyzeVideo(
  url: string,
  settings?: RenderSettings
): Promise<{
  success: boolean;
  cached: boolean;
  video_id: string;
  title: string;
  channel: string;
  duration_sec: number;
  thumbnail_url: string;
  download_path: string;
  audio_path: string;
  clips: ClipCandidate[];
  manual_prompt?: string | null;
}> {
  return request("/api/analyze", {
    method: "POST",
    body: JSON.stringify({ url, settings }),
  });
}

// ── Local Video Ingest ──────────────────────────────────────────────────────

export async function getCapabilities(): Promise<LocalCapabilities> {
  return request("/api/capabilities");
}

export async function pickLocalVideoNative(): Promise<
  | { success: true; cancelled: true }
  | ({ success: true; cancelled: false } & LocalSelection)
> {
  return request("/api/ingest/local/pick", {
    method: "POST",
  });
}

export async function initLocalUpload(
  filename: string,
  fileSizeBytes: number,
  contentType?: string,
  signal?: AbortSignal
): Promise<{
  success: boolean;
  upload_id: string;
  video_id: string;
  filename: string;
  expected_size_bytes: number;
  chunk_size_bytes: number;
}> {
  return request("/api/ingest/local/upload/init", {
    method: "POST",
    body: JSON.stringify({
      filename,
      file_size_bytes: fileSizeBytes,
      content_type: contentType || undefined,
    }),
    signal,
  });
}

export async function uploadLocalChunk(
  uploadId: string,
  chunk: Blob,
  offset: number,
  signal?: AbortSignal
): Promise<{
  success: boolean;
  upload_id: string;
  received_bytes: number;
  expected_size_bytes: number;
}> {
  const url = `${getWorkerBaseUrl()}/api/ingest/local/upload/${encodeURIComponent(uploadId)}/chunk?offset=${offset}`;
  const tok = getWorkerToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/octet-stream",
    ...(tok ? { "X-Worker-Token": tok } : {}),
  };

  let res: Response;
  try {
    res = await fetch(url, {
      method: "PUT",
      headers,
      body: chunk,
      signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new Error(
      `Video chunk upload failed to reach ${getWorkerBaseUrl()}. Verify the backend server is running and allows cross-origin PUT uploads, then try again.`
    );
  }
  if (!res.ok) {
    let errMsg = `Chunk upload failed (${res.status})`;
    try {
      const errJson: unknown = await res.json();
      errMsg = formatApiError(res.status, errJson);
    } catch {
      // ignore non-json error body
    }
    throw new Error(errMsg);
  }
  return res.json();
}

export async function completeLocalUpload(
  uploadId: string,
  signal?: AbortSignal
): Promise<{ success: boolean } & LocalSelection> {
  return request(`/api/ingest/local/upload/${encodeURIComponent(uploadId)}/complete`, {
    method: "POST",
    signal,
  });
}

export async function cancelLocalUpload(uploadId: string): Promise<{
  success: boolean;
  cancelled: boolean;
  upload_id: string;
}> {
  return request(`/api/ingest/local/upload/${encodeURIComponent(uploadId)}`, {
    method: "DELETE",
  });
}

export async function uploadLocalFileChunked(
  file: File,
  options: {
    onProgress?: (uploadedBytes: number, totalBytes: number) => void;
    signal?: AbortSignal;
    onSessionReady?: (uploadId: string) => void;
  } = {}
): Promise<LocalSelection> {
  const init = await initLocalUpload(file.name, file.size, file.type || undefined, options.signal);
  const uploadId = init.upload_id;
  options.onSessionReady?.(uploadId);

  const chunkSize = init.chunk_size_bytes > 0 ? init.chunk_size_bytes : 8 * 1024 * 1024;
  let offset = 0;

  try {
    options.onProgress?.(0, file.size);
    while (offset < file.size) {
      if (options.signal?.aborted) {
        throw new DOMException("Upload cancelled by user", "AbortError");
      }
      const end = Math.min(offset + chunkSize, file.size);
      const slice = file.slice(offset, end);

      let chunkRes: { received_bytes: number } | null = null;
      for (let attempt = 0; attempt < 2; attempt += 1) {
        try {
          chunkRes = await uploadLocalChunk(uploadId, slice, offset, options.signal);
          break;
        } catch (chunkErr) {
          if (options.signal?.aborted || (chunkErr instanceof DOMException && chunkErr.name === "AbortError")) {
            throw chunkErr;
          }
          if (attempt >= 1) throw chunkErr;
        }
      }
      if (!chunkRes || chunkRes.received_bytes <= offset) {
        throw new Error("Upload stalled: server did not advance byte offset.");
      }
      offset = chunkRes.received_bytes;
      options.onProgress?.(offset, file.size);
    }
    const completed = await completeLocalUpload(uploadId, options.signal);
    return {
      selection_token: completed.selection_token,
      video_id: completed.video_id,
      filename: completed.filename,
      storage_mode: completed.storage_mode,
      size_bytes: completed.size_bytes,
      media_metadata: completed.media_metadata,
      preview_url: completed.preview_url,
    };
  } catch (err) {
    try {
      await cancelLocalUpload(uploadId);
    } catch {
      // single-owner cleanup (may already be deleted on abort)
    }
    throw err;
  }
}

export async function analyzeLocalVideo(payload: {
  selection_token: string;
  audio_track_mode: string;
  content_preset: ContentPreset;
  user_context_hint?: string;
  settings?: RenderSettings;
}): Promise<{
  success: boolean;
  cached: boolean;
  video_id: string;
  source_type: "local_file";
  local_storage_mode: "reference" | "uploaded";
  title: string;
  channel: string;
  duration_sec: number;
  thumbnail_url: string;
  download_path: string;
  audio_path: string;
  stream_url: string;
  media_metadata: LocalMediaMetadata;
  clips: ClipCandidate[];
  manual_prompt?: string | null;
}> {
  return request("/api/ingest/local/analyze", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function parseManualGemini(
  videoId: string,
  jsonText: string
): Promise<{
  success: boolean;
  video_id: string;
  clips: ClipCandidate[];
  analysis_summary: string;
  video_type: string;
}> {
  return request(`/api/manual-gemini/parse?video_id=${encodeURIComponent(videoId)}`, {
    method: "POST",
    body: JSON.stringify({ json_text: jsonText }),
  });
}

export async function listCache(): Promise<{ success: boolean; count: number; videos: CachedVideo[] }> {
  return request("/api/cache");
}

export async function getCachedVideo(videoId: string): Promise<{
  success: boolean;
  video: Record<string, any>;
  clips: ClipCandidate[];
}> {
  return request(`/api/cache/${encodeURIComponent(videoId)}`);
}

export async function deleteCachedVideo(videoId: string): Promise<{ success: boolean; message: string }> {
  return request(`/api/cache/${encodeURIComponent(videoId)}`, { method: "DELETE" });
}

// ── Render ──────────────────────────────────────────────────────────────────

export async function renderClip(
  videoId: string,
  clipId: string,
  settings?: RenderSettings,
  trim?: TrimAdjustment,
  customCrop?: CropOverride
): Promise<{
  success: boolean;
  clip_id: string;
  status: string;
  variant_a_path: string;
  variant_b_path?: string | null;
  cover_image_path: string;
  duration_sec: number;
  encoder_used: string;
  variant_a_url?: string | null;
  variant_b_url?: string | null;
  variant_a_download_url?: string | null;
  variant_b_download_url?: string | null;
  cover_image_url?: string | null;
}> {
  return request("/api/render/clip", {
    method: "POST",
    body: JSON.stringify({
      video_id: videoId,
      clip_id: clipId,
      settings,
      trim,
      custom_crop: customCrop,
    }),
  });
}

export async function renderBatch(
  videoId: string,
  clipIds: string[],
  settings?: RenderSettings
): Promise<{
  success: boolean;
  rendered_count: number;
  results: any[];
  errors: any[];
}> {
  return request("/api/render/batch", {
    method: "POST",
    body: JSON.stringify({ video_id: videoId, clip_ids: clipIds, settings }),
  });
}

// ── Retention Vault ─────────────────────────────────────────────────────────

export async function listVaultEntries(): Promise<{ success: boolean; count: number; entries: RetentionVaultEntry[] }> {
  return request("/api/retention-vault");
}

export async function getVaultWinners(): Promise<{ success: boolean; count: number; winners: any[] }> {
  return request("/api/retention-vault/winners");
}

export async function logVaultEntry(entry: RetentionVaultEntry): Promise<{ success: boolean; id: number }> {
  return request("/api/retention-vault", {
    method: "POST",
    body: JSON.stringify(entry),
  });
}

export async function deleteVaultEntry(entryId: number): Promise<{ success: boolean; message: string }> {
  return request(`/api/retention-vault/${entryId}`, { method: "DELETE" });
}

// ── Batch Queue ─────────────────────────────────────────────────────────────

export async function listBatchJobs(): Promise<{ success: boolean; count: number; jobs: BatchJob[] }> {
  return request("/api/batch");
}

export async function enqueueBatch(
  urls: string[],
  settings?: RenderSettings
): Promise<{
  success: boolean;
  enqueued_count: number;
  job_ids: number[];
  message: string;
}> {
  return request("/api/batch", {
    method: "POST",
    body: JSON.stringify({ urls, settings }),
  });
}

export async function deleteBatchJob(jobId: number): Promise<{ success: boolean; message: string }> {
  return request(`/api/batch/${jobId}`, { method: "DELETE" });
}

// ── System & Explorer ───────────────────────────────────────────────────────

export async function getSystemStatus(): Promise<SystemStatus> {
  return request("/api/status");
}

export async function probeWorkerConnection(rawUrl: string, token?: string): Promise<SystemStatus> {
  const base = normalizeWorkerUrl(rawUrl);
  const res = await fetch(`${base}/api/status`, {
    method: "GET",
    signal: typeof AbortSignal !== "undefined" && "timeout" in AbortSignal ? AbortSignal.timeout(8000) : undefined,
  });
  if (!res.ok) {
    throw new Error(`Worker status check failed (${res.status})`);
  }
  const status: SystemStatus = await res.json();
  if (!status || typeof status.encoder !== "string") {
    throw new Error("Target URL did not respond with a valid ViceClip Studio status payload.");
  }
  if (status.auth_required) {
    const cleanTok = (token || "").trim();
    if (!cleanTok) {
      throw new Error("This Cloud Worker requires an access token. Enter Worker Access Token.");
    }
    const authRes = await fetch(`${base}/api/settings`, {
      method: "GET",
      headers: { "X-Worker-Token": cleanTok },
      signal: typeof AbortSignal !== "undefined" && "timeout" in AbortSignal ? AbortSignal.timeout(8000) : undefined,
    });
    if (!authRes.ok) {
      throw new Error("Worker access token rejected (401). Check your token.");
    }
  }
  return status;
}

export async function getSettings(): Promise<SettingsResponse> {
  return request("/api/settings");
}

export async function updateSettings(
  settings: Partial<SettingsResponse> & {
    gemini_api_key?: string;
    youtube_cookies_text?: string;
    ytdlp_cookies_browser?: string;
    clear_youtube_cookies?: boolean;
  }
): Promise<{ success: boolean; message: string }> {
  return request("/api/settings", {
    method: "POST",
    body: JSON.stringify(settings),
  });
}

export async function testGemini(): Promise<GeminiTestResult> {
  return request("/api/gemini/test");
}

export async function openOutputFolder(
  videoId?: string,
  clipId?: string
): Promise<{ success: boolean; hosted?: boolean; path: string; message?: string }> {
  return request("/api/open-output-folder", {
    method: "POST",
    body: JSON.stringify({ video_id: videoId, clip_id: clipId }),
  });
}

export async function getUploadKit(clipId: string): Promise<{
  success: boolean;
  clip_id: string;
  title_hook: string;
  upload_kit: UploadKit;
  cover_path: string;
  output_path_a: string;
  output_path_b?: string;
}> {
  return request(`/api/upload-kit/${encodeURIComponent(clipId)}`);
}

export async function listRenderedOutputs(videoId?: string): Promise<{
  success: boolean;
  count: number;
  outputs: Array<{
    video_id: string;
    clip_id: string;
    size_mb: number;
    has_variant_b: boolean;
    modified_at: string;
    variant_a_url?: string | null;
    variant_b_url?: string | null;
    variant_a_download_url?: string | null;
    variant_b_download_url?: string | null;
    cover_image_url?: string | null;
  }>;
}> {
  const qs = videoId ? `?video_id=${encodeURIComponent(videoId)}` : "";
  return request(`/api/render/outputs${qs}`);
}

export async function updateUploadKit(clipId: string, kit: UploadKit): Promise<{ success: boolean; message: string }> {
  return request(`/api/upload-kit/${encodeURIComponent(clipId)}`, {
    method: "PATCH",
    body: JSON.stringify(kit),
  });
}
