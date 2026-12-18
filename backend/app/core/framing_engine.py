"""
VICECLIP STUDIO — Smart Dynamic Reframing & Saliency Tracking Engine  (Pass 4 Stage B)
======================================================================================
Upgrades 16:9 -> 9:16 (1080x1920) vertical composition with autonomous tracking:
  1. Persistent Facecam Detection (MediaPipe / OpenCV Haar):
     - Split 35/65 (Top 35% stationary Facecam + Bottom 65% smoothly tracked gameplay)
  2. Dynamic Subject / Saliency Auto-Tracker (`compute_dynamic_camera_track_sync`):
     - Samples clip frames, blends face location + OpenCV optical/motion & spatial
       edge saliency, applies EMA + deadband hysteresis (zero camera jitter), and
       compiles a compact FFmpeg smooth piecewise pan expression `x='...'`.
  3. Layout Modes:
     - `auto`: Split 35/65 if persistent facecam found, else Dynamic Tracked 9:16.
     - `split` / `pure_916` / `blurred`: Preserves explicit user modes while adding
       dynamic horizontal action tracking where applicable.
  4. Manual Override Support:
     - Directly honors `CropOverride` {x, y, w, h} from Frontend 9:16 Playground.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np

from app.core.vram_manager import GPUStage, flush_gpu_memory, get_vram_manager
from app.db.models import CropOverride

logger = logging.getLogger("viceclip.framing")


@dataclass
class BoundingBox:
    """Normalized bounding box [0.0 - 1.0]."""
    x: float
    y: float
    w: float
    h: float


@dataclass
class DynamicTrackPoint:
    """Smoothed normalized pan center at timestamp t (relative to clip start)."""
    t: float
    cx: float
    cy: float


@dataclass
class FramingLayout:
    """Computed 9:16 framing configuration."""
    is_split_screen: bool
    facecam_box: Optional[BoundingBox]
    gameplay_box: BoundingBox
    use_blurred_backdrop: bool
    ffmpeg_filter: str
    track_points: Optional[list[DynamicTrackPoint]] = None
    safe_min_x: float = 0.0
    safe_max_x: float = 1.0


def _select_persistent_facecam_cluster(
    per_frame_boxes: list[list[BoundingBox]],
    sample_count: int,
    max_shift: float = 0.08,
) -> Optional[BoundingBox]:
    """
    Identify a true persistent corner webcam overlay across sampled frames by selecting
    the largest spatially invariant cluster (`|dx|, |dy| <= max_shift`).
    Rejects non-webcam videos (e.g. trailers/movies) where character faces move around.
    """
    all_boxes = [b for fb in per_frame_boxes for b in fb]
    if not all_boxes:
        return None

    best_cluster: list[BoundingBox] = []
    for anchor in all_boxes:
        cluster: list[BoundingBox] = []
        for frame_boxes in per_frame_boxes:
            matches = [
                b for b in frame_boxes
                if abs(b.x - anchor.x) <= max_shift and abs(b.y - anchor.y) <= max_shift
            ]
            if matches:
                # Pick closest box in that frame
                matches.sort(key=lambda b: abs(b.x - anchor.x) + abs(b.y - anchor.y))
                cluster.append(matches[0])
        if len(cluster) > len(best_cluster):
            best_cluster = cluster

    min_frames = max(3, int(round(sample_count * 0.4)))
    if len(best_cluster) < min_frames:
        return None

    avg_w = max(0.20, min(0.50, float(np.median([b.w for b in best_cluster]))))
    avg_h = max(0.25, min(0.55, float(np.median([b.h for b in best_cluster]))))
    avg_x = max(0.0, min(1.0 - avg_w, float(np.median([b.x for b in best_cluster]))))
    avg_y = max(0.0, min(1.0 - avg_h, float(np.median([b.y for b in best_cluster]))))

    logger.info(
        "Persistent facecam detected: x=%.2f, y=%.2f, w=%.2f, h=%.2f (%d/%d clustered frames)",
        avg_x, avg_y, avg_w, avg_h, len(best_cluster), len(per_frame_boxes),
    )
    return BoundingBox(x=avg_x, y=avg_y, w=avg_w, h=avg_h)


def detect_facecam_sync(
    video_path: str,
    sample_count: int = 8,
    min_detection_confidence: float = 0.55,
) -> Optional[BoundingBox]:
    """
    Samples frames from the video and uses MediaPipe (with OpenCV Haar fallback)
    to locate persistent facecam boxes.
    """
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        logger.warning("Could not open video for facecam detection: %s", video_path)
        return None

    try:
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if total_frames <= 0:
            return None

        sample_indices = np.linspace(0, total_frames - 1, sample_count, dtype=int)
        per_frame_boxes: list[list[BoundingBox]] = []

        try:
            import mediapipe as mp

            if hasattr(mp, "solutions") and hasattr(mp.solutions, "face_detection"):
                mp_face = mp.solutions.face_detection
                with mp_face.FaceDetection(
                    model_selection=1,
                    min_detection_confidence=min_detection_confidence,
                ) as detector:
                    for idx in sample_indices:
                        cap.set(cv2.CAP_PROP_POS_FRAMES, int(idx))
                        ret, frame = cap.read()
                        if not ret or frame is None:
                            continue

                        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                        results = detector.process(rgb)
                        frame_hits: list[BoundingBox] = []
                        if results.detections:
                            for detection in results.detections:
                                box = detection.location_data.relative_bounding_box
                                pad_x = box.width * 0.4
                                pad_y = box.height * 0.4
                                x = max(0.0, box.xmin - pad_x)
                                y = max(0.0, box.ymin - pad_y)
                                w = min(1.0 - x, box.width + pad_x * 2)
                                h = min(1.0 - y, box.height + pad_y * 2)
                                frame_hits.append(BoundingBox(x=x, y=y, w=w, h=h))
                        per_frame_boxes.append(frame_hits)
            else:
                raise AttributeError("mediapipe has no solutions")
        except Exception:
            per_frame_boxes = []
            try:
                cc = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
                for idx in sample_indices:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, int(idx))
                    ret, frame = cap.read()
                    if not ret or frame is None:
                        continue

                    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                    faces = cc.detectMultiScale(gray, scaleFactor=1.2, minNeighbors=5, minSize=(60, 60))
                    ih, iw = frame.shape[:2]
                    frame_hits = []
                    for (fx, fy, fw, fh) in faces:
                        pad_x = fw * 0.4
                        pad_y = fh * 0.4
                        x = max(0.0, (fx - pad_x) / iw)
                        y = max(0.0, (fy - pad_y) / ih)
                        w = min(1.0 - x, (fw + pad_x * 2) / iw)
                        h = min(1.0 - y, (fh + pad_y * 2) / ih)
                        frame_hits.append(BoundingBox(x=x, y=y, w=w, h=h))
                    per_frame_boxes.append(frame_hits)
            except Exception as exc:
                logger.warning("Face detection fallback error: %s", exc)
    finally:
        cap.release()

    cluster_box = _select_persistent_facecam_cluster(per_frame_boxes, sample_count=sample_count)
    if cluster_box is not None:
        return cluster_box

    logger.info("No persistent corner facecam detected — classified as Full-Frame Gameplay / Cinematic")
    return None


def _compute_safe_gameplay_bounds(
    facecam_box: Optional[BoundingBox],
) -> tuple[BoundingBox, float, float]:
    """
    Derive bottom 65% gameplay box and normalized crop-center pan limits clamped strictly
    outside corner webcams so facecam pixels never duplicate inside the bottom panel.
    """
    if facecam_box is None:
        return BoundingBox(x=0.3418, y=0.0, w=0.3164, h=1.0), 0.16, 0.84

    # Aspect ratio of bottom 1080x1248 panel inside 16:9 1920x1080 -> w_norm ~ 0.43 for h_norm = 0.88
    w_norm = 0.44
    h_norm = 0.86
    y_norm = 0.07

    fc_right = facecam_box.x + facecam_box.w
    fc_left = facecam_box.x
    fc_mid = fc_left + facecam_box.w * 0.5

    safe_min_x = 0.0
    safe_max_x = 1.0

    # Clamp strictly outside any corner webcam overlapping the gameplay vertical slice
    overlaps_vertically = (facecam_box.y + facecam_box.h) > y_norm and facecam_box.y < (y_norm + h_norm)
    if overlaps_vertically and fc_mid < 0.45 and fc_right < 0.52:
        safe_min_x = min(0.52, fc_right + 0.015)
    elif overlaps_vertically and fc_mid > 0.55 and fc_left > 0.48:
        safe_max_x = max(0.48, fc_left - 0.015)

    # Ensure span [safe_min_x, safe_max_x] can physically hold gameplay crop width
    if safe_max_x - safe_min_x < w_norm + 0.04:
        w_norm = max(0.32, safe_max_x - safe_min_x - 0.02)

    default_cx = float(np.clip(0.5, safe_min_x + w_norm * 0.5, safe_max_x - w_norm * 0.5))
    box = BoundingBox(
        x=round(max(safe_min_x, default_cx - w_norm * 0.5), 4),
        y=y_norm,
        w=round(w_norm, 4),
        h=h_norm,
    )
    return box, safe_min_x, safe_max_x


def compute_dynamic_camera_track_sync(
    video_path: str,
    clip_offset_sec: float = 0.0,
    clip_duration_sec: float = 30.0,
    sample_count: int = 12,
    exclude_box: Optional[BoundingBox] = None,
    keep_intervals: Optional[list] = None,
    crossfade_sec: float = 0.020,
    safe_min_x: float = 0.0,
    safe_max_x: float = 1.0,
    crop_w_norm: float = 0.3164,
) -> list[DynamicTrackPoint]:
    """
    Analyze sampled frames inside kept video spans using face presence + optical/Sobel
    motion saliency with scene-cut EMA resets (`absdiff > 32.0`), corner-webcam exclusion,
    and deadband smoothing for jitter-free virtual camera panning.
    """
    cap = cv2.VideoCapture(video_path)
    dur = max(1.0, clip_duration_sec)
    min_cx = max(crop_w_norm * 0.5 + 0.01, safe_min_x + crop_w_norm * 0.5)
    max_cx = min(1.0 - crop_w_norm * 0.5 - 0.01, safe_max_x - crop_w_norm * 0.5)
    if max_cx < min_cx:
        min_cx = max_cx = 0.5

    if not cap.isOpened():
        c_mid = (min_cx + max_cx) * 0.5
        return [DynamicTrackPoint(t=0.0, cx=c_mid, cy=0.5), DynamicTrackPoint(t=dur, cx=c_mid, cy=0.5)]

    fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    if total_frames <= 0:
        cap.release()
        c_mid = (min_cx + max_cx) * 0.5
        return [DynamicTrackPoint(t=0.0, cx=c_mid, cy=0.5), DynamicTrackPoint(t=dur, cx=c_mid, cy=0.5)]

    # Build (source_frame_idx, output_t_rel) sample list honoring keep_intervals when dead-air trimmed
    sample_pairs: list[tuple[int, float]] = []
    if keep_intervals and len(keep_intervals) > 0:
        target_times = np.linspace(0.0, dur, max(4, sample_count))
        for t_out in target_times:
            # Map output time -> source timestamp across kept intervals
            cursor = 0.0
            src_t = keep_intervals[-1].end
            for idx_k, k in enumerate(keep_intervals):
                seg_dur = k.end - k.start
                eff_adv = max(0.0, seg_dur - (crossfade_sec if idx_k < len(keep_intervals) - 1 else 0.0))
                if t_out <= cursor + eff_adv + 1e-3 or idx_k == len(keep_intervals) - 1:
                    src_t = min(k.end, k.start + max(0.0, t_out - cursor))
                    break
                cursor += eff_adv
            f_idx = max(0, min(total_frames - 1, int(src_t * fps)))
            sample_pairs.append((f_idx, float(t_out)))
    else:
        start_f = max(0, min(total_frames - 2, int(clip_offset_sec * fps)))
        end_f = max(start_f + 1, min(total_frames - 1, int((clip_offset_sec + dur) * fps)))
        for f_idx in np.linspace(start_f, end_f, max(4, sample_count), dtype=int):
            t_rel = max(0.0, min(dur, (float(f_idx) / max(1.0, fps)) - clip_offset_sec))
            sample_pairs.append((int(f_idx), t_rel))

    cc = None
    try:
        cc = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    except Exception:
        cc = None

    prev_gray: Optional[np.ndarray] = None
    raw_targets: list[tuple[float, float, float, bool]] = []

    for f_idx, t_rel in sample_pairs:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(f_idx))
        ret, frame = cap.read()
        if not ret or frame is None:
            continue

        small = cv2.resize(frame, (320, 180))
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)

        is_scene_cut = False
        if prev_gray is not None:
            frame_delta = float(np.mean(cv2.absdiff(gray, prev_gray)))
            if frame_delta > 32.0:
                is_scene_cut = True

        cx = (min_cx + max_cx) * 0.5
        cy = 0.5
        used_face = False

        if cc is not None:
            faces = cc.detectMultiScale(gray, scaleFactor=1.2, minNeighbors=4, minSize=(24, 24))
            best_area = 0
            for (fx, fy, fw, fh) in faces:
                fcx = (fx + fw * 0.5) / 320.0
                fcy = (fy + fh * 0.5) / 180.0
                if exclude_box is not None:
                    ex0, ey0 = exclude_box.x, exclude_box.y
                    ex1, ey1 = ex0 + exclude_box.w, ey0 + exclude_box.h
                    if ex0 <= fcx <= ex1 and ey0 <= fcy <= ey1:
                        continue
                if fcx < safe_min_x or fcx > safe_max_x:
                    continue
                if fw * fh > best_area:
                    best_area = fw * fh
                    cx = fcx
                    cy = fcy
                    used_face = True

        if not used_face:
            gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
            gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
            sal = cv2.magnitude(gx, gy)
            if prev_gray is not None and not is_scene_cut:
                motion = cv2.absdiff(gray, prev_gray).astype(np.float32)
                sal = 0.35 * sal + 2.2 * motion

            sal[:18, :] *= 0.2
            sal[-24:, :] *= 0.2
            if safe_min_x > 0.0:
                sal[:, : max(0, int(safe_min_x * 320))] = 0.0
            if safe_max_x < 1.0:
                sal[:, min(320, int(safe_max_x * 320)) :] = 0.0
            if exclude_box is not None:
                x0 = max(0, int(exclude_box.x * 320))
                x1 = min(320, int((exclude_box.x + exclude_box.w) * 320))
                y0 = max(0, int(exclude_box.y * 180))
                y1 = min(180, int((exclude_box.y + exclude_box.h) * 180))
                sal[y0:y1, x0:x1] = 0.0

            col_energy = np.sum(sal, axis=0)
            row_energy = np.sum(sal, axis=1)
            total_e = float(np.sum(col_energy))
            if total_e > 1e-3:
                xs = np.linspace(0.0, 1.0, 320, dtype=np.float32)
                ys = np.linspace(0.0, 1.0, 180, dtype=np.float32)
                raw_cx = float(np.sum(col_energy * xs) / total_e)
                raw_cy = float(np.sum(row_energy * ys) / total_e)
                mid_safe = (min_cx + max_cx) * 0.5
                cx = 0.35 * mid_safe + 0.65 * raw_cx
                cy = 0.45 * 0.5 + 0.55 * raw_cy

        prev_gray = gray
        raw_targets.append((t_rel, float(np.clip(cx, min_cx, max_cx)), float(np.clip(cy, 0.25, 0.75)), is_scene_cut))

    cap.release()

    if not raw_targets:
        c_mid = (min_cx + max_cx) * 0.5
        return [DynamicTrackPoint(t=0.0, cx=c_mid, cy=0.5), DynamicTrackPoint(t=dur, cx=c_mid, cy=0.5)]

    # Exponential Moving Average with hard scene-cut EMA resets & deadband hysteresis
    ema_cx, ema_cy = raw_targets[0][1], raw_targets[0][2]
    smoothed: list[DynamicTrackPoint] = []
    alpha = 0.30
    deadband = 0.025

    for t_rel, rcx, rcy, scene_cut in raw_targets:
        if scene_cut:
            ema_cx = rcx
            ema_cy = rcy
        else:
            if abs(rcx - ema_cx) > deadband:
                ema_cx = alpha * rcx + (1.0 - alpha) * ema_cx
            if abs(rcy - ema_cy) > deadband:
                ema_cy = alpha * rcy + (1.0 - alpha) * ema_cy
        smoothed.append(DynamicTrackPoint(t=round(t_rel, 3), cx=round(ema_cx, 4), cy=round(ema_cy, 4)))

    return smoothed


def compile_pan_expression(
    points: list[DynamicTrackPoint],
    axis: str = "x",
    fallback: float = 0.5,
) -> str:
    """
    Build a compact FFmpeg expression evaluating smoothed normalized center [0..1]
    from piecewise linear interpolation over sampled `DynamicTrackPoint` anchors.
    Evaluated inside single quotes `'...'`.
    """
    if not points:
        return f"{fallback:.4f}"
    if len(points) == 1:
        val = points[0].cx if axis == "x" else points[0].cy
        return f"{val:.4f}"

    vals = [p.cx if axis == "x" else p.cy for p in points]
    if max(vals) - min(vals) < 0.02:
        return f"{float(np.median(vals)):.4f}"

    expr = f"{vals[-1]:.4f}"
    for i in range(len(points) - 2, -1, -1):
        t0, t1 = points[i].t, points[i + 1].t
        v0, v1 = vals[i], vals[i + 1]
        dt = max(0.05, t1 - t0)
        lerp = f"{v0:.4f}+({v1 - v0:+.4f})*min(1,max(0,(t-{t0:.3f})/{dt:.3f}))"
        expr = f"if(lt(t,{t1:.3f}),{lerp},{expr})"
    return expr


async def analyze_framing(
    video_path: str,
    custom_crop: Optional[CropOverride] = None,
    allow_split_screen: bool = True,
    use_blurred_backdrop: bool = False,
    enable_auto_tracking: bool = True,
    clip_offset_sec: float = 0.0,
    clip_duration_sec: float = 30.0,
    keep_intervals: Optional[list] = None,
    input_label: str = "0:v",
    add_split_divider: bool = True,
) -> FramingLayout:
    """
    Asynchronously determines optimal 9:16 layout with corner-webcam exclusion & dynamic pan.
    """
    facecam_box: Optional[BoundingBox] = None
    track_points: Optional[list[DynamicTrackPoint]] = None
    safe_min_x, safe_max_x = 0.0, 1.0

    if custom_crop is not None:
        gameplay_box = BoundingBox(
            x=custom_crop.x,
            y=custom_crop.y,
            w=custom_crop.w,
            h=custom_crop.h,
        )
        is_split = False
        logger.info("Using custom crop box override from user: %s", gameplay_box)
    else:
        loop = asyncio.get_running_loop()
        if allow_split_screen:
            mgr = get_vram_manager()
            async with mgr.acquire_gpu(GPUStage.MEDIAPIPE):
                facecam_box = await loop.run_in_executor(
                    None,
                    detect_facecam_sync,
                    video_path,
                )
                flush_gpu_memory()

        is_split = facecam_box is not None
        gameplay_box, safe_min_x, safe_max_x = _compute_safe_gameplay_bounds(facecam_box)

        if enable_auto_tracking and not use_blurred_backdrop:
            try:
                track_points = await loop.run_in_executor(
                    None,
                    compute_dynamic_camera_track_sync,
                    video_path,
                    clip_offset_sec,
                    clip_duration_sec,
                    12,
                    facecam_box,
                    keep_intervals,
                    0.020,
                    safe_min_x,
                    safe_max_x,
                    gameplay_box.w,
                )
                logger.info(
                    "Computed dynamic subject track (%d anchors, safe_x=[%.2f..%.2f])",
                    len(track_points), safe_min_x, safe_max_x,
                )
            except Exception as exc:
                logger.warning("Dynamic camera track failed (%s) — using centered crop", exc)
                track_points = None

    filter_str = compile_framing_filter(
        is_split_screen=is_split,
        facecam_box=facecam_box,
        gameplay_box=gameplay_box,
        use_blurred_backdrop=use_blurred_backdrop,
        track_points=track_points,
        input_label=input_label,
        safe_min_x=safe_min_x,
        safe_max_x=safe_max_x,
        add_split_divider=add_split_divider,
    )

    return FramingLayout(
        is_split_screen=is_split,
        facecam_box=facecam_box,
        gameplay_box=gameplay_box,
        use_blurred_backdrop=use_blurred_backdrop,
        ffmpeg_filter=filter_str,
        track_points=track_points,
        safe_min_x=safe_min_x,
        safe_max_x=safe_max_x,
    )


def compile_framing_filter(
    is_split_screen: bool,
    facecam_box: Optional[BoundingBox],
    gameplay_box: BoundingBox,
    use_blurred_backdrop: bool = False,
    output_width: int = 1080,
    output_height: int = 1920,
    track_points: Optional[list[DynamicTrackPoint]] = None,
    input_label: str = "0:v",
    safe_min_x: float = 0.0,
    safe_max_x: float = 1.0,
    add_split_divider: bool = True,
) -> str:
    """
    Compiles FFmpeg `filter_complex` to composite 1080x1920 vertical canvas with
    canonical `setsar=1`, corner-webcam-excluded dynamic pan, and 2px amber divider.
    """
    in_pad = f"[{input_label}]"

    if is_split_screen and facecam_box is not None:
        face_h = int(output_height * 0.35)  # 672
        game_h = output_height - face_h    # 1248

        if track_points:
            cx_expr = compile_pan_expression(track_points, axis="x", fallback=0.5)
            min_orig = f"iw*{safe_min_x:.4f}"
            max_orig = f"iw*{max(safe_min_x, safe_max_x - gameplay_box.w):.4f}"
            game_x_expr = f"max({min_orig},min({max_orig},(iw*({cx_expr}))-(iw*{gameplay_box.w * 0.5:.4f})))"
        else:
            game_x_expr = f"iw*{gameplay_box.x:.4f}"

        divider_stage = (
            "[facecam_s]drawbox=x=0:y=ih-2:w=iw:h=2:color=#F59E0B@0.92:t=fill[facecam];"
            if add_split_divider
            else "[facecam_s]null[facecam];"
        )

        return (
            f"{in_pad}split=2[v_face_in][v_game_in];"
            f"[v_face_in]crop=w=iw*{facecam_box.w:.4f}:h=ih*{facecam_box.h:.4f}:"
            f"x=iw*{facecam_box.x:.4f}:y=ih*{facecam_box.y:.4f},"
            f"scale={output_width}:{face_h}:force_original_aspect_ratio=increase,"
            f"crop={output_width}:{face_h},setsar=1[facecam_s];"
            f"{divider_stage}"
            f"[v_game_in]crop=w=iw*{gameplay_box.w:.4f}:h=ih*{gameplay_box.h:.4f}:"
            f"x='{game_x_expr}':y=ih*{gameplay_box.y:.4f},"
            f"scale={output_width}:{game_h}:force_original_aspect_ratio=increase,"
            f"crop={output_width}:{game_h},setsar=1[gameplay];"
            f"[facecam][gameplay]vstack=inputs=2[framed_v]"
        )

    elif use_blurred_backdrop:
        return (
            f"{in_pad}split=2[v_bg_in][v_fg_in];"
            f"[v_bg_in]scale={output_width}:{output_height}:force_original_aspect_ratio=increase,"
            f"crop={output_width}:{output_height},boxblur=25:5,setsar=1[bg];"
            f"[v_fg_in]scale={output_width}:-2,setsar=1[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[framed_v]"
        )

    else:
        if track_points:
            cx_expr = compile_pan_expression(track_points, axis="x", fallback=0.5)
            min_orig = f"iw*{safe_min_x:.4f}"
            max_orig = f"iw*{max(safe_min_x, safe_max_x - gameplay_box.w):.4f}"
            crop_x_expr = f"max({min_orig},min({max_orig},(iw*({cx_expr}))-(iw*{gameplay_box.w * 0.5:.4f})))"
        else:
            crop_x_expr = f"iw*{gameplay_box.x:.4f}"

        return (
            f"{in_pad}crop=w=iw*{gameplay_box.w:.4f}:h=ih*{gameplay_box.h:.4f}:"
            f"x='{crop_x_expr}':y=ih*{gameplay_box.y:.4f},"
            f"scale={output_width}:{output_height}:force_original_aspect_ratio=increase,"
            f"crop={output_width}:{output_height},setsar=1[framed_v]"
        )
