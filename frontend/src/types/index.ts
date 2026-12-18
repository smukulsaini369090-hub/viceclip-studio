export interface ViralityScorecard {
  three_second_visual_hook: number;
  replay_loop_factor: number;
  debate_comment_bait_potential: number;
  payoff_speed: number;
}

export interface UploadKit {
  titles: string[];
  hashtags: string[];
  pinned_comment: string;
  best_cover_timestamp_sec: number;
}

export interface ClipCandidate {
  id?: number;
  video_id?: string;
  clip_id: string;
  rank?: number;
  title_hook: string;
  start_sec: number;
  end_sec: number;
  duration_sec?: number;
  virality_score?: number;
  score_visual_hook?: number;
  score_replay_loop?: number;
  score_debate_bait?: number;
  score_payoff_speed?: number;
  virality?: ViralityScorecard;
  top_banner_text_a?: string;
  top_banner_text_b?: string;
  banner_text_a?: string;
  banner_text_b?: string;
  needs_easter_egg_zoom: boolean;
  easter_egg_description: string;
  upload_kit: UploadKit;
  upload_kit_json?: string;
  status?: string;
  output_path_a?: string;
  output_path_b?: string;
  cover_path?: string;
  variant_a_url?: string | null;
  variant_b_url?: string | null;
  variant_a_download_url?: string | null;
  variant_b_download_url?: string | null;
  cover_image_url?: string | null;
}

export interface RenderSettings {
  autopilot_pro_edit?: boolean;
  enable_demucs: boolean;
  enable_commentary: boolean;
  enable_easter_egg_zoom: boolean;
  enable_dead_air_cut: boolean;
  enable_dual_hook: boolean;
  enable_auto_tracking?: boolean;
  enable_micro_zooms?: boolean;
  enable_audio_mastering?: boolean;
  enable_retention_bar?: boolean;
  enable_loop_bridge?: boolean;
  enable_music_bed?: boolean;
  enable_scene_detect?: boolean;
  enable_kokoro_tts?: boolean;
  enable_whisperx?: boolean;
  caption_theme: "vice_city_neon" | "rockstar_bold" | "clean_minimal";
  caption_language?: "hinglish" | "english";
  caption_density?: "slam_1" | "opus_3";
  layout_mode?: "auto" | "split" | "pure_916" | "blurred";
  manual_gemini_mode: boolean;
  commentary_voice: string;
  custom_crop?: CropOverride | null;
}

export interface CropOverride {
  clip_id: string;
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface TrimAdjustment {
  clip_id: string;
  start_sec: number;
  end_sec: number;
}

export interface HeatmapPoint {
  start_sec: number;
  end_sec: number;
  intensity: number;
}

export interface AudioSpike {
  timestamp_sec: number;
  db_level: number;
  spike_type: string;
}

export interface VisualSpike {
  timestamp_sec: number;
  velocity_score: number;
  description: string;
}

export type ContentPreset = "auto" | "gaming" | "podcast" | "vlog" | "tutorial";

export interface LocalAudioTrack {
  index: number;
  stream_index: number;
  codec: string;
  channels: number;
  language: string;
  title: string;
}

export interface LocalMediaMetadata {
  duration_sec: number;
  width: number;
  height: number;
  fps: number;
  r_frame_rate: string;
  avg_frame_rate: string;
  video_codec: string;
  file_size_bytes: number;
  rotation: number;
  is_vfr: boolean;
  audio_tracks: LocalAudioTrack[];
}

export type PerformanceMode = "auto" | "quality" | "balanced" | "eco";

export interface HardwareProfile {
  os_name: "windows" | "macos" | "linux" | string;
  platform_raw?: string;
  arch: string;
  cpu_model: string;
  physical_cores: number;
  logical_cores: number;
  ram_total_gb: number;
  ram_available_gb: number;
  gpu_vendor: "nvidia" | "apple" | "intel" | "amd" | "cpu" | string;
  gpu_name: string;
  gpu_adapters?: string[];
  vram_total_mb: number;
  vram_free_mb: number;
  cuda_available: boolean;
  mps_available: boolean;
  mlx_whisper_available: boolean;
  apple_silicon: boolean;
  vaapi_device?: string | null;
  verified_encoders: string[];
  primary_encoder: string;
  base_tier: string;
  tier: string;
  performance_mode: PerformanceMode;
  whisper_backend: string;
  whisper_model_size: string;
  whisper_device: string;
  whisper_compute_type: string;
  whisper_cpu_threads: number;
  whisper_beam_size: number;
  audio_shield_mode: string;
  demucs_device: string;
  max_fps: number;
  smart_30fps_cap: boolean;
  safe_cpu_threads: number;
  low_priority_workers: boolean;
  badge_label: string;
  tier_reason: string;
  picker_label: string;
}

export interface LocalCapabilities {
  local_picker_available: boolean;
  worker_mode: string;
  max_upload_mb: number;
  supported_extensions: string[];
  os_name?: string;
  picker_label?: string;
  primary_encoder?: string;
  verified_encoders?: string[];
  performance_mode?: PerformanceMode;
  performance_tier?: string;
  hardware_profile?: HardwareProfile;
}

export interface LocalSelection {
  selection_token: string;
  video_id: string;
  filename: string;
  storage_mode: "reference" | "uploaded";
  size_bytes: number;
  media_metadata: LocalMediaMetadata;
  preview_url?: string | null;
}

export interface CachedVideo {
  video_id: string;
  url: string;
  title: string;
  channel: string;
  duration_sec: number;
  thumbnail_url: string;
  source_type?: "youtube" | "local_file";
  local_storage_mode?: "reference" | "uploaded" | null;
  file_size_bytes?: number | null;
  content_preset?: ContentPreset | null;
  created_at: string;
  updated_at: string;
}

export interface PipelineTelemetry {
  job_id?: number;
  video_id?: string;
  stage: string;
  stage_label: string;
  progress_pct: number;
  eta_seconds?: number;
  vram_used_mb: number;
  vram_total_mb: number;
  vram_pct: number;
  log_message?: string;
  is_complete?: boolean;
  error?: string | null;
}

export interface SystemStatus {
  ffmpeg_available: boolean;
  nvenc_available: boolean;
  cuda_available: boolean;
  cuda_device?: string | null;
  vram_total_mb: number;
  encoder: string;
  verified_encoders?: string[];
  python_version: string;
  workspace_dir: string;
  worker_mode?: string;
  auth_required?: boolean;
  local_picker_available?: boolean;
  os_name?: string;
  picker_label?: string;
  performance_mode?: PerformanceMode;
  performance_tier?: string;
  hardware_profile?: HardwareProfile;
}

export interface GeminiTestResult {
  success: boolean;
  model_name?: string;
  available_models?: string[];
  error?: string | null;
  response_preview?: string;
}

export interface SettingsResponse {
  gemini_api_key_set: boolean;
  gemini_fast_model: string;
  gemini_deep_model: string;
  whisper_model_size: string;
  nvenc_preset: string;
  target_fps: number;
  caption_theme: string;
  performance_mode?: PerformanceMode;
  output_dir: string;
  youtube_cookies_set?: boolean;
  youtube_cookies_browser?: string;
}

export interface RetentionVaultEntry {
  id?: number;
  clip_id: string;
  video_id: string;
  title_hook: string;
  views_48h: number;
  avd_pct: number;
  viewed_pct: number;
  swiped_pct: number;
  hook_formula: string;
  clip_pattern: string;
  banner_text: string;
  notes?: string;
  logged_at?: string;
}

export interface BatchJob {
  id: number;
  video_url: string;
  video_id: string;
  status: "queued" | "processing" | "completed" | "failed";
  priority: number;
  settings_json: string;
  progress_pct: number;
  current_stage: string;
  error_message?: string;
  created_at: string;
  started_at?: string;
  completed_at?: string;
}
