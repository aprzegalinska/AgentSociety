#!/usr/bin/env python3
"""
Auto-edit a talk video against a slide deck.

Pipeline:
  1. Detect, frame-by-frame, whether the speaker is looking at the camera
     or off to the side (MediaPipe Face Mesh + iris landmarks + head yaw).
  2. Merge gaze samples into segments with a minimum duration (no flicker).
  3. Assign slides to "looking away" segments by even time split.
  4. Build an ffmpeg filter graph that overlays the chosen slide full-screen
     during each "away" segment and wraps the whole thing in a forest-green
     border. Audio passes through untouched.

Usage:
  python edit.py talk.mp4 slides/ out.mp4
  python edit.py talk.mp4 slides/ out.mp4 --dry-run
  python edit.py talk.mp4 slides/ out.mp4 --threshold 0.22 --border-px 50
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np

# ---- Tunables (also exposed as CLI flags) ----------------------------------
FRAME_COLOR_HEX = "0x2D5016"   # forest green
BORDER_PX = 40                  # frame thickness, each side
GAZE_SAMPLE_FPS = 5             # how often to sample gaze per second of video
MIN_SEGMENT_S = 1.5             # collapse segments shorter than this
GAZE_THRESHOLD = 0.18           # iris-offset magnitude → "looking away"
YAW_THRESHOLD = 0.08            # face-yaw magnitude → "looking away"

# Face Mesh landmark indices
LEFT_IRIS = [474, 475, 476, 477]
RIGHT_IRIS = [469, 470, 471, 472]
LEFT_EYE_CORNERS = (33, 133)
RIGHT_EYE_CORNERS = (362, 263)
NOSE_TIP = 1
LEFT_CHEEK = 234
RIGHT_CHEEK = 454


def ffprobe_duration(path: Path) -> float:
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(path),
    ])
    return float(out.strip())


def looking_at_camera(landmarks, gaze_thresh: float, yaw_thresh: float) -> bool:
    def iris_offset(iris_idx, corners):
        iris_x = float(np.mean([landmarks[i].x for i in iris_idx]))
        c1_x = landmarks[corners[0]].x
        c2_x = landmarks[corners[1]].x
        eye_w = abs(c2_x - c1_x)
        if eye_w == 0:
            return 0.0
        return (iris_x - (c1_x + c2_x) / 2) / eye_w

    iris = (abs(iris_offset(LEFT_IRIS, LEFT_EYE_CORNERS)) +
            abs(iris_offset(RIGHT_IRIS, RIGHT_EYE_CORNERS))) / 2

    # Head yaw: nose horizontal offset from cheek midpoint, normalized by face width
    nose_x = landmarks[NOSE_TIP].x
    lc_x = landmarks[LEFT_CHEEK].x
    rc_x = landmarks[RIGHT_CHEEK].x
    face_w = abs(rc_x - lc_x)
    yaw = abs(nose_x - (lc_x + rc_x) / 2) / face_w if face_w else 0.0

    return iris < gaze_thresh and yaw < yaw_thresh


def detect_gaze_segments(video_path: Path, gaze_thresh: float, yaw_thresh: float,
                         min_seg: float):
    cap = cv2.VideoCapture(str(video_path))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    duration = total / fps
    step = max(1, int(round(fps / GAZE_SAMPLE_FPS)))

    fm = mp.solutions.face_mesh.FaceMesh(
        refine_landmarks=True, max_num_faces=1,
        min_detection_confidence=0.5, min_tracking_confidence=0.5,
    )

    samples: list[tuple[float, bool]] = []
    frame_idx = 0
    last_pct = -1
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if frame_idx % step == 0:
            t = frame_idx / fps
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            res = fm.process(rgb)
            is_cam = True  # default if no face: show speaker
            if res.multi_face_landmarks:
                is_cam = looking_at_camera(
                    res.multi_face_landmarks[0].landmark, gaze_thresh, yaw_thresh,
                )
            samples.append((t, is_cam))
            pct = int(100 * frame_idx / max(1, total))
            if pct != last_pct and pct % 5 == 0:
                print(f"  gaze scan {pct:3d}%", end="\r", flush=True)
                last_pct = pct
        frame_idx += 1
    cap.release()
    fm.close()
    print("  gaze scan 100%")

    return samples_to_segments(samples, duration, min_seg)


def samples_to_segments(samples, duration: float, min_seg: float):
    if not samples:
        return [(0.0, duration, "camera")]
    segs: list[list] = []
    cur_label = "camera" if samples[0][1] else "away"
    cur_start = 0.0
    for t, is_cam in samples[1:]:
        label = "camera" if is_cam else "away"
        if label != cur_label:
            segs.append([cur_start, t, cur_label])
            cur_start = t
            cur_label = label
    segs.append([cur_start, duration, cur_label])

    # Merge short segments into the previous one
    merged: list[list] = []
    for s in segs:
        dur = s[1] - s[0]
        if merged and dur < min_seg:
            merged[-1][1] = s[1]
        else:
            merged.append(list(s))
    # Second pass: merge consecutive same-label segments after collapse
    out: list[list] = []
    for s in merged:
        if out and out[-1][2] == s[2]:
            out[-1][1] = s[1]
        else:
            out.append(s)
    return [tuple(s) for s in out]


def assign_slides(segments, slides, duration):
    n = len(slides)
    if n == 0:
        return {}
    mapping = {}
    for i, (start, end, label) in enumerate(segments):
        if label == "away":
            mid = (start + end) / 2
            idx = min(n - 1, int(mid / duration * n))
            mapping[i] = slides[idx]
    return mapping


def build_ffmpeg(video, segments, slide_map, output, w, h, border_px, color):
    cw, ch = w + 2 * border_px, h + 2 * border_px
    cmd = ["ffmpeg", "-y", "-i", str(video)]
    used = list(slide_map.items())
    for _, slide in used:
        cmd += ["-loop", "1", "-i", str(slide)]

    parts = [f"[0:v]scale={w}:{h},setsar=1[base]"]
    last = "base"
    for n, (seg_idx, slide) in enumerate(used):
        s, e, _ = segments[seg_idx]
        in_label = f"{n+1}:v"
        scaled = f"sl{n}"
        ov = f"ov{n}"
        parts.append(
            f"[{in_label}]scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1[{scaled}]"
        )
        parts.append(
            f"[{last}][{scaled}]overlay=enable='between(t,{s:.3f},{e:.3f})'[{ov}]"
        )
        last = ov
    parts.append(f"[{last}]pad={cw}:{ch}:{border_px}:{border_px}:color={color}[outv]")

    cmd += [
        "-filter_complex", ";".join(parts),
        "-map", "[outv]", "-map", "0:a?",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-preset", "medium", "-crf", "20",
        "-c:a", "aac", "-b:a", "192k",
        "-shortest",
        str(output),
    ]
    return cmd


def main():
    p = argparse.ArgumentParser(description="Auto-edit talk video against slides.")
    p.add_argument("video")
    p.add_argument("slides_dir", help="Directory of slide images (PNG/JPG), sorted by filename")
    p.add_argument("output")
    p.add_argument("--threshold", type=float, default=GAZE_THRESHOLD,
                   help=f"Iris-offset threshold for 'looking away' (default {GAZE_THRESHOLD})")
    p.add_argument("--yaw-threshold", type=float, default=YAW_THRESHOLD,
                   help=f"Head-yaw threshold for 'looking away' (default {YAW_THRESHOLD})")
    p.add_argument("--min-seg", type=float, default=MIN_SEGMENT_S,
                   help=f"Minimum segment length in seconds (default {MIN_SEGMENT_S})")
    p.add_argument("--border-px", type=int, default=BORDER_PX,
                   help=f"Green border thickness per side (default {BORDER_PX})")
    p.add_argument("--color", default=FRAME_COLOR_HEX,
                   help=f"Border color, ffmpeg syntax (default {FRAME_COLOR_HEX} = forest green)")
    p.add_argument("--dry-run", action="store_true",
                   help="Print edit plan + ffmpeg command, don't render")
    args = p.parse_args()

    video = Path(args.video)
    slides_dir = Path(args.slides_dir)
    output = Path(args.output)
    if not video.exists():
        sys.exit(f"video not found: {video}")
    if not slides_dir.is_dir():
        sys.exit(f"slides dir not found: {slides_dir}")

    slides = sorted(p for p in slides_dir.iterdir()
                    if p.suffix.lower() in (".png", ".jpg", ".jpeg"))
    if not slides:
        sys.exit("no slide images found in slides_dir")

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        sys.exit("ffmpeg / ffprobe required on PATH (brew install ffmpeg / apt install ffmpeg)")

    print(f"Slides:    {len(slides)} loaded")
    duration = ffprobe_duration(video)
    cap = cv2.VideoCapture(str(video))
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()
    print(f"Video:     {w}x{h}, {duration:.1f}s")

    print("Detecting gaze...")
    segments = detect_gaze_segments(video, args.threshold, args.yaw_threshold, args.min_seg)
    cam_s = sum(e - s for s, e, l in segments if l == "camera")
    away_s = sum(e - s for s, e, l in segments if l == "away")
    print(f"  speaker: {cam_s:.1f}s   slides: {away_s:.1f}s   segments: {len(segments)}")

    slide_map = assign_slides(segments, slides, duration)
    print("Edit plan:")
    for i, (s, e, l) in enumerate(segments):
        tag = f"slide → {slide_map[i].name}" if i in slide_map else "speaker"
        print(f"  {s:7.2f} – {e:7.2f}   {tag}")

    cmd = build_ffmpeg(video, segments, slide_map, output, w, h,
                       args.border_px, args.color)
    if args.dry_run:
        print("\nDry run. ffmpeg command:")
        print(" ".join(cmd))
        return

    print(f"\nRendering → {output}")
    subprocess.run(cmd, check=True)
    print(f"Done: {output}")


if __name__ == "__main__":
    main()
